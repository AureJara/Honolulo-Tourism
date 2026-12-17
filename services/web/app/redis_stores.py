"""Las tres piezas que los procesos de la web deben compartir, guardadas en Redis (ver shared_state.py).

Con un solo proceso viven en memoria. Con varios workers de gunicorn eso falla:

* **Límite por IP:** cada proceso contaría por su lado y quien abusa tendría N veces el cupo.
* **Caché de lugares:** una edición la borraría solo en el proceso que la atendió; los demás mostrarían el dato viejo.
* **Renovación de sesión:** auth cierra la sesión entera si un refresh token se usa dos veces (posible robo). Dos pestañas
  que renuevan a la vez en procesos distintos dejarían a la persona fuera.

Si Redis falla, cada pieza sigue funcionando de forma segura en vez de romper la página: el límite cuenta en memoria del
proceso, la caché va directo al servicio y la renovación se coordina solo dentro del proceso. Queda en el registro.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import threading
import time
import uuid
from typing import Callable

from redis.exceptions import RedisError

from .public_cache import CachedResponse
from .ratelimit import MemoryStore
from .upstream import UpstreamUnavailable, _RefreshCoordinator, ask_auth_to_refresh

log = logging.getLogger(__name__)
PREFIX = "honolulo:web:"


class RedisRateLimitStore:
    """Ventana deslizante como MemoryStore: un conjunto ordenado por clave con la hora de cada intento permitido."""

    def __init__(self, client, clock: Callable[[], float] = time.time, fallback: MemoryStore | None = None) -> None:
        self._r, self._clock = client, clock
        self._fallback = fallback or MemoryStore()

    def hit(self, key: str, limit: int, window_s: float) -> float:
        now = self._clock()
        k, member = f"{PREFIX}rl:{key}", f"{now}:{uuid.uuid4().hex}"
        try:
            pipe = self._r.pipeline(transaction=True)
            pipe.zremrangebyscore(k, 0, now - window_s)
            pipe.zadd(k, {member: now})
            pipe.zcard(k)
            pipe.zrange(k, 0, 0, withscores=True)
            pipe.pexpire(k, int(window_s * 1000) + 1000)
            _, _, count, oldest, _ = pipe.execute()
            if count <= limit:
                return 0.0
            self._r.zrem(k, member)                    # un intento rechazado no cuenta (igual que MemoryStore)
            return max(oldest[0][1] + window_s - now, 0.001)
        except RedisError:
            log.warning("Redis no responde: el límite por IP cuenta solo en este proceso")
            return self._fallback.hit(key, limit, window_s)


class RedisCache:
    """Caché compartida de lecturas públicas. Las claves son «servicio:ruta?parámetros».

    Cada servicio tiene una generación; ``invalidate("servicio:")`` la incrementa y lo guardado antes deja de leerse (vence
    solo). Como la generación se lee ANTES de cargar, lo que se cargó mientras alguien escribía queda bajo la generación
    vieja: nunca se sirve.
    """

    LOCK_STRIPES = 32

    def __init__(self, client, ttl_s: float) -> None:
        self._r, self._ttl = client, ttl_s
        self._loading = [threading.Lock() for _ in range(self.LOCK_STRIPES)]

    def get_or_load(self, key: str, load: Callable[[], CachedResponse]) -> tuple[CachedResponse, bool]:
        if self._ttl <= 0:
            return load(), False
        service = key.split(":", 1)[0]
        try:
            hit, _ = self._lookup(service, key)
        except RedisError:
            log.warning("Redis no responde: la caché de lugares se omite")
            return load(), False
        if hit is not None:
            return hit, True
        with self._loading[hash(key) % self.LOCK_STRIPES]:          # en este proceso, una sola carga por clave
            try:
                hit, entry = self._lookup(service, key)             # otra petición pudo cargarlo mientras esta esperaba
            except RedisError:
                log.warning("Redis no responde: la caché de lugares se omite")
                return load(), False
            if hit is not None:
                return hit, True
            value = load()
            if value.status_code == 200:
                try:
                    self._r.set(entry, _encode(value), px=int(self._ttl * 1000))
                except RedisError:
                    log.warning("Redis no responde: no se guardó en la caché de lugares")
            return value, False

    def invalidate(self, prefix: str) -> None:
        try:
            self._r.incr(self._generation_key(prefix.rstrip(":")))
        except RedisError:
            log.warning("Redis no responde: no se pudo borrar la caché de %s (vence sola)", prefix)

    def _lookup(self, service: str, key: str) -> tuple[CachedResponse | None, str]:
        generation = int(self._r.get(self._generation_key(service)) or 0)
        entry = f"{PREFIX}cache:{service}:{generation}:{key}"
        raw = self._r.get(entry)
        return (_decode(raw) if raw else None), entry

    @staticmethod
    def _generation_key(service: str) -> str:
        return f"{PREFIX}cache-gen:{service}"


def _encode(value: CachedResponse) -> str:
    return json.dumps({"s": value.status_code, "c": base64.b64encode(value.content).decode("ascii"),
                       "h": dict(value.headers)})


def _decode(raw) -> CachedResponse:
    data = json.loads(raw)
    return CachedResponse(data["s"], base64.b64decode(data["c"]), data["h"])


class RedisRefreshCoordinator:
    """Como _RefreshCoordinator, pero entre procesos: un candado por refresh token y el resultado compartido un rato.

    Guarda los tokens nuevos en Redis durante ``REFRESH_REUSE_WINDOW_S`` (30 s): Redis debe estar solo en la red interna y
    sin guardar en disco (ver docker-compose.yml). La clave es el SHA-256 del token, nunca el token.
    """

    LOCK_TTL_MS = 15_000          # más que el tiempo máximo de una llamada a auth (3 s para conectar + 12 s de respuesta)
    WAIT_S = 16.0
    POLL_S = 0.05

    def __init__(self, client, fallback: _RefreshCoordinator | None = None) -> None:
        self._r = client
        self._fallback = fallback or _RefreshCoordinator()

    def refresh(self, refresh_token: str, cfg, client_ip: str = "") -> dict | None:
        digest = hashlib.sha256(refresh_token.encode()).hexdigest()
        result, lock = f"{PREFIX}refresh:result:{digest}", f"{PREFIX}refresh:lock:{digest}"
        try:
            deadline = time.monotonic() + self.WAIT_S
            while True:
                cached = self._r.get(result)
                if cached:
                    return json.loads(cached)
                if self._r.set(lock, "1", nx=True, px=self.LOCK_TTL_MS):
                    cached = self._r.get(result)          # otro proceso pudo terminar justo antes de tomar el candado
                    if cached:
                        self._release(lock)
                        return json.loads(cached)
                    return self._exchange(refresh_token, cfg, client_ip, result, lock)
                if time.monotonic() > deadline:
                    raise UpstreamUnavailable("auth")    # mejor un «inténtalo de nuevo» que cerrar la sesión
                time.sleep(self.POLL_S)
        except RedisError:
            # Solo se llega aquí ANTES de canjear el token: canjearlo dos veces cerraría la sesión (ver _exchange).
            log.warning("Redis no responde: la renovación de sesión se coordina solo en este proceso")
            return self._fallback.refresh(refresh_token, cfg, client_ip)

    def _exchange(self, refresh_token: str, cfg, client_ip: str, result: str, lock: str) -> dict | None:
        """Canjea el token teniendo el candado. Desde aquí, un fallo de Redis no debe provocar un segundo canje."""
        try:
            tokens = ask_auth_to_refresh(refresh_token, cfg, client_ip)
        except UpstreamUnavailable:
            self._release(lock)
            raise
        try:
            if tokens is not None:
                self._r.set(result, json.dumps(tokens), ex=int(cfg["REFRESH_REUSE_WINDOW_S"]))
        except RedisError:
            log.warning("Redis no responde: los tokens nuevos no se compartieron con los otros procesos")
        self._release(lock)
        return tokens

    def _release(self, lock: str) -> None:
        try:
            self._r.delete(lock)
        except RedisError:
            log.warning("Redis no responde: el candado de renovación vencerá solo")
