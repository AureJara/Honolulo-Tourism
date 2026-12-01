"""Caché corta de la lista y el detalle de lugares (public_cache.py).

Motivo (medido con la rampa de estrés): cada visita a esas páginas era una llamada al catálogo y a su base; con unos cientos de
peticiones por segundo el catálogo agotaba un núcleo de CPU y todo se ponía en cola. Estas pruebas fijan que la caché no sirva
datos viejos después de una escritura, que no guarde errores ni lo que depende de la persona y que las opiniones sigan frescas.
"""

import threading
import time

import pytest
import requests
import responses

from app import create_app
from app.public_cache import CachedResponse, MemoryCache
from conftest import CATALOG, login_cookies

PLACES = {"items": [{"slug": "cascada-san-miguel", "name": "Cascada San Miguel"}]}
SLUG = "cascada-san-miguel"
XHR = {"X-Requested-With": "XMLHttpRequest"}


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def ok(body: bytes = b"{}", status: int = 200) -> CachedResponse:
    return CachedResponse(status, body, {"Content-Type": "application/json"})


def calls_to(mocked, path: str) -> int:
    return sum(1 for c in mocked.calls if c.request.url.split("?")[0].endswith(path))


# ------------------------------------------------------------------------------ el almacén
def test_an_entry_is_reused_until_it_expires():
    clock, loads = Clock(), []
    cache = MemoryCache(ttl_s=5, clock=clock)

    def load():
        loads.append(1)
        return ok()

    assert cache.get_or_load("k", load)[1] is False
    clock.now += 4.9
    assert cache.get_or_load("k", load)[1] is True
    clock.now += 0.2
    assert cache.get_or_load("k", load)[1] is False
    assert len(loads) == 2


@pytest.mark.parametrize("status", [404, 429, 500, 503])
def test_errors_are_never_kept(status):
    cache, loads = MemoryCache(ttl_s=5), []
    for _ in range(3):
        cache.get_or_load("k", lambda: loads.append(1) or ok(status=status))
    assert len(loads) == 3 and len(cache) == 0


def test_a_write_forgets_only_the_entries_of_that_service():
    cache = MemoryCache(ttl_s=5)
    cache.get_or_load("catalog:/api/v1/places?", ok)
    cache.get_or_load("weather:/x?", ok)
    cache.invalidate("catalog:")
    assert cache.get_or_load("catalog:/api/v1/places?", ok)[1] is False
    assert cache.get_or_load("weather:/x?", ok)[1] is True


def test_a_read_that_overlapped_a_write_is_not_kept_because_it_may_predate_the_change():
    cache = MemoryCache(ttl_s=5)

    def load_while_someone_writes():
        cache.invalidate("catalog:")          # la escritura llega mientras esta lectura esperaba al catálogo
        return ok(b"antes del cambio")

    cache.get_or_load("catalog:/api/v1/places?", load_while_someone_writes)
    assert len(cache) == 0


def test_a_zero_ttl_turns_the_cache_off():
    cache, loads = MemoryCache(ttl_s=0), []
    for _ in range(3):
        assert cache.get_or_load("k", lambda: loads.append(1) or ok())[1] is False
    assert len(loads) == 3


def test_the_number_of_entries_is_bounded():
    """Las claves dependen de la dirección pedida: sin tope, alguien podría llenar la memoria pidiendo direcciones distintas."""
    cache = MemoryCache(ttl_s=5, max_entries=10)
    for i in range(50):
        cache.get_or_load(f"catalog:/api/v1/places/lugar-{i}?", ok)
    assert len(cache) <= 10
    assert cache.get_or_load("catalog:/api/v1/places/lugar-49?", ok)[1] is True       # se conservan las recientes


def test_many_simultaneous_misses_call_the_service_only_once():
    """Cuando vence una entrada muy pedida, una sola petición va al catálogo; las demás esperan su resultado."""
    cache, loads = MemoryCache(ttl_s=5), []
    start = threading.Barrier(20)

    def load():
        loads.append(1)
        time.sleep(0.2)
        return ok()

    def worker():
        start.wait()
        cache.get_or_load("catalog:/api/v1/places?", load)

    threads = [threading.Thread(target=worker) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(loads) == 1


# ------------------------------------------------------------------------------ en la web
def test_the_places_list_is_served_from_memory_the_second_time(client, mocked):
    mocked.get(f"{CATALOG}/api/v1/places", json=PLACES)
    first, second = client.get("/api/v1/places"), client.get("/api/v1/places")
    assert first.get_json() == second.get_json() == PLACES
    assert (first.headers["X-Cache"], second.headers["X-Cache"]) == ("MISS", "HIT")
    assert first.headers["Cache-Control"] == second.headers["Cache-Control"] == "public, max-age=30"
    assert second.headers["Content-Type"].startswith("application/json")
    assert calls_to(mocked, "/api/v1/places") == 1


def test_each_place_detail_is_kept_separately(client, mocked):
    for slug in (SLUG, "catarata-velo-de-las-ninfas"):
        mocked.get(f"{CATALOG}/api/v1/places/{slug}", json={"slug": slug})
    for slug in (SLUG, "catarata-velo-de-las-ninfas", SLUG):
        assert client.get(f"/api/v1/places/{slug}").get_json() == {"slug": slug}
    assert len(mocked.calls) == 2


def test_an_error_from_the_catalog_is_asked_again_next_time(client, mocked):
    mocked.get(f"{CATALOG}/api/v1/places", status=503, json={"detail": "x"})
    assert client.get("/api/v1/places").status_code == 503
    mocked.replace(responses_get(f"{CATALOG}/api/v1/places", PLACES))
    resp = client.get("/api/v1/places")
    assert resp.status_code == 200 and resp.headers["X-Cache"] == "MISS"


def test_an_expired_entry_is_not_served_when_the_catalog_is_down(app, client, mocked):
    """La caché no oculta una caída: vencida la entrada, se informa que el catálogo no está disponible."""
    clock = Clock()
    app.extensions["public_cache"] = MemoryCache(ttl_s=5, clock=clock)
    mocked.get(f"{CATALOG}/api/v1/places", json=PLACES)
    assert client.get("/api/v1/places").status_code == 200
    clock.now += 6
    mocked.replace(responses_get(f"{CATALOG}/api/v1/places", requests.ConnectionError("caído")))
    assert client.get("/api/v1/places").status_code == 503


def test_a_write_through_the_web_shows_the_change_on_the_next_read(client, mocked):
    mocked.get(f"{CATALOG}/api/v1/places", json=PLACES)
    mocked.put(f"{CATALOG}/api/v1/places/{SLUG}/reviews/mine", status=201, json={"created": True})
    assert client.get("/api/v1/places").headers["X-Cache"] == "MISS"
    assert client.get("/api/v1/places").headers["X-Cache"] == "HIT"
    login_cookies(client)
    assert client.put(f"/api/v1/places/{SLUG}/reviews/mine", json={"rating": 5}, headers=XHR).status_code == 201
    assert client.get("/api/v1/places").headers["X-Cache"] == "MISS"        # la puntuación pudo cambiar: se vuelve a pedir
    assert calls_to(mocked, "/api/v1/places") == 2


def test_even_a_write_that_failed_forgets_what_was_kept_because_it_may_have_been_applied(client, mocked):
    mocked.get(f"{CATALOG}/api/v1/places", json=PLACES)
    mocked.put(f"{CATALOG}/api/v1/places/{SLUG}/reviews/mine", body=requests.ConnectionError("cortada"))
    client.get("/api/v1/places")
    login_cookies(client)
    assert client.put(f"/api/v1/places/{SLUG}/reviews/mine", json={"rating": 5}, headers=XHR).status_code == 503
    assert client.get("/api/v1/places").headers["X-Cache"] == "MISS"


def test_reviews_are_still_never_kept(client, mocked):
    """Decisión de diseño previa (test_reviews_list_is_public_and_never_cached): las opiniones se sirven siempre frescas."""
    mocked.get(f"{CATALOG}/api/v1/places/{SLUG}/reviews", json={"items": [], "total": 0})
    for _ in range(3):
        resp = client.get(f"/api/v1/places/{SLUG}/reviews")
        assert resp.headers["Cache-Control"] == "no-store" and "X-Cache" not in resp.headers
    assert calls_to(mocked, f"/api/v1/places/{SLUG}/reviews") == 3


def test_the_cache_can_be_turned_off_from_the_configuration(mocked):
    app = create_app({"TESTING": True, "SECRET_KEY": "test-web-secret-test-web-secret-123", "RATE_LIMIT_ENABLED": False,
                      "CATALOG_SERVICE_URL": CATALOG, "PUBLIC_CACHE_TTL_S": 0})
    client = app.test_client()
    mocked.get(f"{CATALOG}/api/v1/places", json=PLACES)
    for _ in range(3):
        assert client.get("/api/v1/places").headers["X-Cache"] == "MISS"
    assert calls_to(mocked, "/api/v1/places") == 3


def responses_get(url: str, body):
    """Respuesta de reemplazo para ``mocked.replace`` (JSON o una excepción de conexión)."""
    if isinstance(body, Exception):
        return responses.Response(responses.GET, url, body=body)
    return responses.Response(responses.GET, url, json=body)
