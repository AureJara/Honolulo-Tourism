"""Varios procesos de la web: el límite por IP, la caché de lugares y la renovación de sesión compartidos en Redis.

Cada «proceso» es una instancia distinta que comparte el mismo Redis (fakeredis, en memoria), como harían los workers de
gunicorn. Si algo de esto fallara, con varios procesos quien abusa tendría N veces el cupo, una edición se vería en unos
procesos y no en otros, y dos pestañas renovando a la vez dejarían a la persona sin sesión.
"""

import threading
import time

import fakeredis
import pytest
import redis
from redis.exceptions import ConnectionError as RedisConnectionError

from app import create_app, redis_stores, upstream
from app.public_cache import CachedResponse
from app.ratelimit import MemoryStore
from app.redis_stores import RedisCache, RedisRateLimitStore, RedisRefreshCoordinator
from app.shared_state import build_shared_state
from conftest import AUTH, CATALOG, login_cookies

SLUG = "cascada-san-miguel"
XHR = {"X-Requested-With": "XMLHttpRequest"}
REFRESH_CFG = {"AUTH_SERVICE_URL": AUTH, "UPSTREAM_TIMEOUT_S": 2, "UPSTREAM_CONNECT_TIMEOUT_S": 1,
               "REFRESH_REUSE_WINDOW_S": 30}


@pytest.fixture()
def server():
    return fakeredis.FakeServer()


def process(server):
    """Un cliente más del mismo Redis: lo que vería otro proceso de la web."""
    return fakeredis.FakeRedis(server=server)


class DownRedis:
    """Un Redis que no responde: cualquier operación falla como si se hubiera caído."""

    def __getattr__(self, name):
        def fail(*args, **kwargs):
            raise RedisConnectionError("Redis caído")
        return fail


def cfg(url="", workers=1):
    return {"SHARED_STORE_URL": url, "WEB_WORKERS": workers, "PUBLIC_CACHE_TTL_S": 5, "PUBLIC_CACHE_MAX_ENTRIES": 10}


def ok(body=b"{}", status=200):
    return CachedResponse(status, body, {"Content-Type": "application/json"})


# ------------------------------------------------------------------------------ elección del almacén
def test_without_a_shared_store_everything_stays_in_the_process():
    shared = build_shared_state(cfg())
    assert isinstance(shared.rate_limit, MemoryStore) and shared.refresh_coordinator is upstream.coordinator


def test_several_workers_without_a_shared_store_refuse_to_start():
    """Arrancar así parecería funcionar, pero cerraría sesiones al azar: mejor no arrancar y explicar por qué."""
    with pytest.raises(RuntimeError, match="SHARED_STORE_URL"):
        build_shared_state(cfg(workers=2))


def test_an_unknown_store_is_rejected_with_the_options():
    with pytest.raises(RuntimeError, match="memory, redis"):
        build_shared_state(cfg("memcached://cache:11211"))


def test_a_redis_url_shares_the_three_pieces_and_allows_several_workers(monkeypatch, server):
    monkeypatch.setattr(redis.Redis, "from_url", classmethod(lambda cls, url, **kw: process(server)))
    shared = build_shared_state(cfg("redis://redis:6379/0", workers=3))
    assert isinstance(shared.rate_limit, RedisRateLimitStore)
    assert isinstance(shared.public_cache, RedisCache)
    assert isinstance(shared.refresh_coordinator, RedisRefreshCoordinator)


# ------------------------------------------------------------------------------ límite por IP
def test_the_ip_limit_is_counted_across_processes(server):
    a, b = RedisRateLimitStore(process(server)), RedisRateLimitStore(process(server))
    assert [a.hit("login|1.2.3.4", 5, 300) for _ in range(3)] == [0.0] * 3
    assert [b.hit("login|1.2.3.4", 5, 300) for _ in range(2)] == [0.0] * 2
    assert a.hit("login|1.2.3.4", 5, 300) > 0                       # el sexto, aunque cada proceso solo vio 3 y 2
    assert b.hit("login|5.6.7.8", 5, 300) == 0.0                    # otra IP no se ve afectada


def test_the_window_slides_like_the_memory_store(server):
    now = [1000.0]
    store = RedisRateLimitStore(process(server), clock=lambda: now[0])
    assert store.hit("k", 2, 10) == 0.0
    now[0] += 1
    assert store.hit("k", 2, 10) == 0.0
    now[0] += 1
    assert store.hit("k", 2, 10) == pytest.approx(8.0)              # el primero sale de la ventana en 8 s
    now[0] += 8.5
    assert store.hit("k", 2, 10) == 0.0


def test_a_rejected_attempt_does_not_count(server):
    client = process(server)
    store = RedisRateLimitStore(client)
    store.hit("k", 1, 60)
    for _ in range(5):
        assert store.hit("k", 1, 60) > 0
    assert client.zcard("honolulo:web:rl:k") == 1


def test_if_redis_fails_the_limit_still_counts_in_the_process():
    store = RedisRateLimitStore(DownRedis())
    assert [store.hit("k", 2, 60) for _ in range(2)] == [0.0, 0.0]
    assert store.hit("k", 2, 60) > 0


# ------------------------------------------------------------------------------ caché de lugares
def test_a_read_cached_by_one_process_is_served_by_another(server):
    a, b, loads = RedisCache(process(server), 5), RedisCache(process(server), 5), []
    a.get_or_load("catalog:/api/v1/places?", lambda: loads.append(1) or ok(b'{"items": []}'))
    resp, hit = b.get_or_load("catalog:/api/v1/places?", lambda: loads.append(1) or ok())
    assert hit and resp.content == b'{"items": []}' and len(loads) == 1


def test_a_write_in_one_process_is_seen_by_the_others(server):
    a, b = RedisCache(process(server), 5), RedisCache(process(server), 5)
    b.get_or_load("catalog:/api/v1/places?", lambda: ok(b"antes"))
    a.invalidate("catalog:")
    resp, hit = b.get_or_load("catalog:/api/v1/places?", lambda: ok(b"despues"))
    assert not hit and resp.content == b"despues"


def test_a_write_only_forgets_the_service_that_was_written(server):
    a = RedisCache(process(server), 5)
    a.get_or_load("weather:/x?", ok)
    a.invalidate("catalog:")
    assert a.get_or_load("weather:/x?", ok)[1] is True


def test_a_read_that_overlapped_a_write_is_never_served(server):
    a, b = RedisCache(process(server), 5), RedisCache(process(server), 5)

    def load_while_another_process_writes():
        b.invalidate("catalog:")
        return ok(b"anterior al cambio")

    a.get_or_load("catalog:/api/v1/places?", load_while_another_process_writes)
    resp, hit = b.get_or_load("catalog:/api/v1/places?", lambda: ok(b"actual"))
    assert not hit and resp.content == b"actual"


def test_errors_are_not_kept_and_bodies_and_headers_survive_intact(server):
    a, b = RedisCache(process(server), 5), RedisCache(process(server), 5)
    a.get_or_load("catalog:/x?", lambda: ok(status=503))
    assert b.get_or_load("catalog:/x?", ok)[1] is False
    body = bytes(range(256))                                         # no es texto: debe volver idéntico
    a.get_or_load("catalog:/y?", lambda: CachedResponse(200, body, {"Content-Type": "image/webp"}))
    resp, hit = b.get_or_load("catalog:/y?", ok)
    assert hit and resp.content == body and resp.headers["Content-Type"] == "image/webp"


def test_entries_expire(server):
    cache, loads = RedisCache(process(server), 0.2), []
    cache.get_or_load("catalog:/x?", lambda: loads.append(1) or ok())
    time.sleep(0.3)
    cache.get_or_load("catalog:/x?", lambda: loads.append(1) or ok())
    assert len(loads) == 2


def test_if_redis_fails_the_page_still_loads_without_cache():
    cache, loads = RedisCache(DownRedis(), 5), []
    for _ in range(3):
        resp, hit = cache.get_or_load("catalog:/x?", lambda: loads.append(1) or ok(b"fresco"))
        assert resp.content == b"fresco" and not hit
    cache.invalidate("catalog:")                                     # tampoco revienta
    assert len(loads) == 3


# ------------------------------------------------------------------------------ renovación de sesión
@pytest.fixture()
def auth_calls(monkeypatch):
    calls = []

    def fake_auth(refresh_token, cfg, client_ip=""):
        calls.append(refresh_token)
        time.sleep(0.2)                                              # que las peticiones paralelas se crucen de verdad
        return {"access_token": "access-2", "refresh_token": "refresh-2"}

    monkeypatch.setattr(redis_stores, "ask_auth_to_refresh", fake_auth)
    monkeypatch.setattr(upstream, "ask_auth_to_refresh", fake_auth)
    return calls


def test_simultaneous_refreshes_in_two_processes_reach_auth_only_once(server, auth_calls):
    """Dos pestañas, cada una atendida por un proceso distinto: auth debe ver el token UNA vez (dos = posible robo)."""
    processes = [RedisRefreshCoordinator(process(server)), RedisRefreshCoordinator(process(server))]
    results = []
    threads = [threading.Thread(target=lambda c=processes[i % 2]: results.append(c.refresh("refresh-1", REFRESH_CFG)))
               for i in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert auth_calls == ["refresh-1"]
    assert results == [{"access_token": "access-2", "refresh_token": "refresh-2"}] * 10


def test_the_token_itself_is_never_stored_only_its_hash(server, auth_calls):
    client = process(server)
    RedisRefreshCoordinator(client).refresh("refresh-1", REFRESH_CFG)
    assert all(b"refresh-1" not in key for key in client.keys("*"))


def test_a_rejected_refresh_is_not_shared(server, monkeypatch):
    calls = []
    monkeypatch.setattr(redis_stores, "ask_auth_to_refresh", lambda token, cfg, ip="": calls.append(token))
    a, b = RedisRefreshCoordinator(process(server)), RedisRefreshCoordinator(process(server))
    assert a.refresh("vencido", REFRESH_CFG) is None and b.refresh("vencido", REFRESH_CFG) is None
    assert len(calls) == 2


def test_if_auth_does_not_answer_the_lock_is_released(server, monkeypatch):
    def auth_down(token, cfg, ip=""):
        raise upstream.UpstreamUnavailable("auth")

    monkeypatch.setattr(redis_stores, "ask_auth_to_refresh", auth_down)
    client = process(server)
    with pytest.raises(upstream.UpstreamUnavailable):
        RedisRefreshCoordinator(client).refresh("refresh-1", REFRESH_CFG)
    assert client.keys("honolulo:web:refresh:lock:*") == []            # el siguiente intento no espera 15 s


def test_if_redis_fails_before_the_exchange_the_process_coordinates_it_alone(auth_calls):
    upstream.coordinator._recent.clear()
    coordinator = RedisRefreshCoordinator(DownRedis())
    assert coordinator.refresh("refresh-1", REFRESH_CFG)["access_token"] == "access-2"
    assert auth_calls == ["refresh-1"]


def test_if_redis_fails_after_the_exchange_the_token_is_not_exchanged_twice(server, auth_calls):
    """Canjear dos veces el mismo token haría que auth cerrara la sesión: tras el canje no se reintenta nada."""
    class FailsToStoreTheResult(fakeredis.FakeRedis):
        def set(self, name, *args, **kwargs):
            if "refresh:result" in str(name):
                raise RedisConnectionError("Redis caído")
            return super().set(name, *args, **kwargs)

    coordinator = RedisRefreshCoordinator(FailsToStoreTheResult(server=server))
    assert coordinator.refresh("refresh-1", REFRESH_CFG)["refresh_token"] == "refresh-2"
    assert auth_calls == ["refresh-1"]


# ------------------------------------------------------------------------------ dos webs completas
@pytest.fixture()
def two_webs(monkeypatch, server):
    monkeypatch.setattr(redis.Redis, "from_url", classmethod(lambda cls, url, **kw: process(server)))
    settings = {"TESTING": True, "SECRET_KEY": "test-web-secret-test-web-secret-123", "AUTH_SERVICE_URL": AUTH,
                "CATALOG_SERVICE_URL": CATALOG, "UPSTREAM_TIMEOUT_S": 2, "SHARED_STORE_URL": "redis://redis:6379/0",
                "WEB_WORKERS": 2}
    return create_app(settings).test_client(), create_app(settings).test_client()


def test_two_web_processes_share_the_login_limit(two_webs):
    """10 intentos de ingreso cada 5 min por IP, aunque cada intento lo atienda un proceso distinto."""
    a, b = two_webs
    answers = [(a if i % 2 else b).post("/ingresar", data={"email": "x@example.com"}).status_code for i in range(11)]
    assert 429 not in answers[:10] and answers[10] == 429


def test_two_web_processes_share_the_places_cache_and_its_invalidation(two_webs, mocked):
    a, b = two_webs
    mocked.get(f"{CATALOG}/api/v1/places", json={"items": []})
    mocked.put(f"{CATALOG}/api/v1/places/{SLUG}/reviews/mine", status=201, json={"created": True})
    assert a.get("/api/v1/places").headers["X-Cache"] == "MISS"
    assert b.get("/api/v1/places").headers["X-Cache"] == "HIT"      # lo guardó el otro proceso
    login_cookies(a)
    assert a.put(f"/api/v1/places/{SLUG}/reviews/mine", json={"rating": 5}, headers=XHR).status_code == 201
    assert b.get("/api/v1/places").headers["X-Cache"] == "MISS"     # la escritura en A se nota en B
