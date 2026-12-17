import os


class Config:
    APP_ENV = os.getenv("APP_ENV", "development")
    SECRET_KEY = os.getenv("WEB_SECRET_KEY", "")

    AUTH_SERVICE_URL = os.getenv("AUTH_SERVICE_URL", "http://127.0.0.1:5001")
    WEATHER_SERVICE_URL = os.getenv("WEATHER_SERVICE_URL", "http://127.0.0.1:5002")
    FORECAST_SERVICE_URL = os.getenv("FORECAST_SERVICE_URL", "http://127.0.0.1:5003")
    CATALOG_SERVICE_URL = os.getenv("CATALOG_SERVICE_URL", "http://127.0.0.1:5004")
    UPSTREAM_TIMEOUT_S = float(os.getenv("UPSTREAM_TIMEOUT_S", "12"))
    # Un servicio caído debe fallar en segundos, no retener el hilo los 12 s completos de espera por la respuesta.
    UPSTREAM_CONNECT_TIMEOUT_S = float(os.getenv("UPSTREAM_CONNECT_TIMEOUT_S", "3"))

    # Cookies de sesión: HttpOnly siempre; Secure en producción (HTTPS).
    COOKIE_SECURE = os.getenv("COOKIE_SECURE", "1" if APP_ENV == "production" else "0") == "1"
    ACCESS_COOKIE = "hn_access"
    REFRESH_COOKIE = "hn_refresh"
    CSRF_COOKIE = "hn_csrf"
    REFRESH_COOKIE_MAX_AGE = int(os.getenv("REFRESH_TOKEN_DAYS", "7")) * 86400
    ACCESS_TOKEN_MINUTES = int(os.getenv("ACCESS_TOKEN_MINUTES", "15"))     # solo para informarlo en la política de cookies
    # Un refresh token ya rotado se reutiliza este tiempo para peticiones paralelas del mismo navegador.
    REFRESH_REUSE_WINDOW_S = int(os.getenv("REFRESH_REUSE_WINDOW_S", "30"))
    # Política de privacidad vigente (debe coincidir con la de auth-service, que registra la aceptación).
    PRIVACY_POLICY_VERSION = os.getenv("PRIVACY_POLICY_VERSION", "2026-10-04")
    CONTACT_EMAIL = os.getenv("CONTACT_EMAIL", "contacto@honolulo-tingomaria.pe")

    # Sesión firmada de Flask: solo guarda el correo pendiente de confirmar y mensajes (flash).
    SESSION_COOKIE_NAME = "hn_session"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("COOKIE_SECURE", "1" if APP_ENV == "production" else "0") == "1"

    # Límite de peticiones por IP (ver ratelimit.py). Solo se desactiva para la QA automática, que hace cientos de
    # registros desde una misma IP (`dev.py up --no-rate-limit`).
    RATE_LIMIT_ENABLED = os.getenv("RATE_LIMIT_ENABLED", "1") == "1"
    # Cuántos proxies de confianza hay delante (p. ej. 1 con un Nginx). Con 0 se ignora X-Forwarded-For, porque
    # cualquiera podría falsificarlo para saltarse el límite.
    TRUSTED_PROXY_HOPS = int(os.getenv("TRUSTED_PROXY_HOPS", "0"))

    # Caché corta de la lista y el detalle de lugares (ver public_cache.py). 0 la desactiva.
    PUBLIC_CACHE_TTL_S = float(os.getenv("PUBLIC_CACHE_TTL_S", "5"))
    PUBLIC_CACHE_MAX_ENTRIES = int(os.getenv("PUBLIC_CACHE_MAX_ENTRIES", "512"))

    # Varios procesos de la web (gunicorn -w): necesitan un almacén compartido para el límite por IP, la caché y la
    # renovación de sesión (ver shared_state.py). Vacío = en la memoria del proceso.
    SHARED_STORE_URL = os.getenv("SHARED_STORE_URL", "")
    WEB_WORKERS = int(os.getenv("WEB_WORKERS", "1"))

    # Las peticiones normales son diminutas; solo la subida de fotos del administrador es grande.
    SMALL_REQUEST_LIMIT = 32 * 1024
    MAX_CONTENT_LENGTH = 6 * 1024 * 1024
    MAX_PHOTO_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(5 * 1024 * 1024)))
