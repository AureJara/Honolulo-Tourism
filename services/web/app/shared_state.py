"""Dónde guarda la web lo que sus procesos deben compartir: el límite por IP, la caché de lugares y la renovación de sesión.

``SHARED_STORE_URL`` vacío (lo normal con un solo proceso): todo en la memoria del proceso.
``SHARED_STORE_URL=redis://redis:6379/0``: en Redis, para correr la web con varios procesos (``WEB_WORKERS``).

Principio abierto/cerrado: otro almacén es otra función con ``@shared_backend("esquema", shared=True)`` que devuelva las
tres piezas; ``create_app`` no cambia.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Mapping
from urllib.parse import urlsplit

from .public_cache import CacheStore, MemoryCache
from .ratelimit import MemoryStore, RateLimitStore
from .upstream import coordinator


@dataclass(frozen=True)
class SharedState:
    rate_limit: RateLimitStore
    public_cache: CacheStore
    refresh_coordinator: Any            # objeto con refresh(refresh_token, cfg, client_ip)


@dataclass(frozen=True)
class Backend:
    build: Callable[[str, Mapping], SharedState]
    shared: bool                        # ¿lo ven todos los procesos?


BACKENDS: dict[str, Backend] = {}


def shared_backend(scheme: str, *, shared: bool):
    def decorator(func):
        BACKENDS[scheme] = Backend(func, shared)
        return func
    return decorator


@shared_backend("memory", shared=False)
def _memory(url: str, cfg: Mapping) -> SharedState:
    return SharedState(MemoryStore(), MemoryCache(cfg["PUBLIC_CACHE_TTL_S"], cfg["PUBLIC_CACHE_MAX_ENTRIES"]), coordinator)


@shared_backend("redis", shared=True)
def _redis(url: str, cfg: Mapping) -> SharedState:
    import redis

    from .redis_stores import RedisCache, RedisRateLimitStore, RedisRefreshCoordinator

    client = redis.Redis.from_url(url, socket_connect_timeout=1, socket_timeout=1)
    return SharedState(RedisRateLimitStore(client), RedisCache(client, cfg["PUBLIC_CACHE_TTL_S"]),
                       RedisRefreshCoordinator(client))


def build_shared_state(cfg: Mapping) -> SharedState:
    url = cfg["SHARED_STORE_URL"] or "memory://"
    scheme = urlsplit(url).scheme
    if scheme not in BACKENDS:
        raise RuntimeError(f"SHARED_STORE_URL usa «{scheme}», que no se conoce. Opciones: {', '.join(sorted(BACKENDS))}.")
    backend = BACKENDS[scheme]
    if cfg["WEB_WORKERS"] > 1 and not backend.shared:
        raise RuntimeError(f"WEB_WORKERS={cfg['WEB_WORKERS']} necesita un almacén compartido (p. ej. "
                           "SHARED_STORE_URL=redis://redis:6379/0): en memoria, cada proceso tendría su propio límite por "
                           "IP y su caché, y dos renovaciones simultáneas en procesos distintos cerrarían la sesión.")
    return backend.build(url, cfg)
