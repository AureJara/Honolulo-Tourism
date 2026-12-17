"""Caché corta en memoria para las lecturas públicas del catálogo: la lista de lugares y su detalle.

Son iguales para todo el mundo (se piden sin sesión, y la API ya las declara ``public, max-age=30``) y son buena parte del
tráfico. Sin caché, cada visita es una llamada de la web al catálogo y de este a su base: con unos cientos de peticiones por
segundo el catálogo agota un núcleo de CPU (medido con la rampa de estrés) y todo se pone en cola.

Reglas:

* Solo se guardan respuestas 200 de lecturas sin sesión. Lo que depende de la persona nunca pasa por aquí; las opiniones
  tampoco (se sirven siempre frescas).
* Duran poco: ``PUBLIC_CACHE_TTL_S`` (5 s por defecto; 0 la desactiva).
* Cualquier escritura de la web en un servicio (POST, PUT, PATCH, DELETE) borra lo guardado de ese servicio: el administrador
  que edita un lugar lo ve cambiado en la siguiente lectura. Lo que se escribe sin pasar por la web (directo en el catálogo)
  se ve, como mucho, ``PUBLIC_CACHE_TTL_S`` después.
* Una lectura que empezó antes de una escritura no guarda su resultado: podría ser anterior al cambio.
* Si muchas peticiones piden a la vez lo mismo y no está guardado, solo una llama al servicio y las demás esperan su
  resultado (evita una avalancha de llamadas cada vez que vence una entrada).

Principio abierto/cerrado, como ``ratelimit.py``: el almacén es un ``CacheStore``; uno compartido entre procesos (p. ej. Redis)
sería otra clase con los mismos dos métodos.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable, Mapping, Protocol
from urllib.parse import urlencode

from flask import current_app
from requests.structures import CaseInsensitiveDict

from .upstream import anonymous

# Cabeceras de la respuesta del servicio que la web reenvía al navegador.
_KEPT_HEADERS = ("Content-Type", "Retry-After")


@dataclass(frozen=True)
class CachedResponse:
    """Lo que hace falta para reenviar una respuesta; mismos nombres que ``requests.Response``."""

    status_code: int
    content: bytes
    headers: Mapping[str, str]


class CacheStore(Protocol):
    def get_or_load(self, key: str, load: Callable[[], CachedResponse]) -> tuple[CachedResponse, bool]:
        """Devuelve la respuesta y si salió de la caché (True) o del servicio (False)."""

    def invalidate(self, prefix: str) -> None:
        """Olvida lo guardado cuyas claves empiezan por ``prefix``."""


class MemoryCache:
    """Entradas con vencimiento en la memoria del proceso (la web corre con un solo proceso; ver README)."""

    LOCK_STRIPES = 32          # cargas en curso: un candado por franja de claves, no uno por clave (no crece sin límite)

    def __init__(self, ttl_s: float, max_entries: int = 512, clock: Callable[[], float] = time.monotonic) -> None:
        self._ttl, self._max, self._clock = ttl_s, max_entries, clock
        self._lock = threading.Lock()
        self._entries: dict[str, tuple[float, CachedResponse]] = {}
        self._generation = 0                   # sube con cada escritura: invalida las cargas que estaban en curso
        self._loading = [threading.Lock() for _ in range(self.LOCK_STRIPES)]

    def get_or_load(self, key: str, load: Callable[[], CachedResponse]) -> tuple[CachedResponse, bool]:
        if self._ttl <= 0:
            return load(), False
        hit = self._fresh(key)
        if hit is not None:
            return hit, True
        with self._loading[hash(key) % self.LOCK_STRIPES]:
            hit = self._fresh(key)             # otra petición pudo cargarlo mientras esta esperaba
            if hit is not None:
                return hit, True
            with self._lock:
                generation = self._generation
            value = load()
            if value.status_code == 200:
                self._store(key, value, generation)
            return value, False

    def invalidate(self, prefix: str) -> None:
        with self._lock:
            self._generation += 1
            for key in [k for k in self._entries if k.startswith(prefix)]:
                del self._entries[key]

    def __len__(self) -> int:
        return len(self._entries)

    def _fresh(self, key: str) -> CachedResponse | None:
        with self._lock:
            entry = self._entries.get(key)
            return entry[1] if entry and entry[0] > self._clock() else None

    def _store(self, key: str, value: CachedResponse, generation: int) -> None:
        with self._lock:
            if generation != self._generation:
                return                         # hubo una escritura mientras se cargaba: el dato podría ser viejo
            if len(self._entries) >= self._max:
                self._make_room()
            self._entries[key] = (self._clock() + self._ttl, value)

    def _make_room(self) -> None:
        now = self._clock()
        for key in [k for k, (expires, _) in self._entries.items() if expires <= now]:
            del self._entries[key]
        while len(self._entries) >= self._max:
            del self._entries[next(iter(self._entries))]          # la más antigua


def public_get(service: str, path: str, params: dict | None = None) -> tuple[CachedResponse, bool]:
    """Lectura sin sesión que pasa por la caché de la aplicación. Devuelve la respuesta y si fue un acierto."""
    key = f"{service}:{path}?{urlencode(sorted((params or {}).items()))}"

    def load() -> CachedResponse:
        resp = anonymous(service, "GET", path, params=params)
        return CachedResponse(resp.status_code, resp.content,
                              CaseInsensitiveDict({h: resp.headers[h] for h in _KEPT_HEADERS if h in resp.headers}))

    return current_app.extensions["public_cache"].get_or_load(key, load)
