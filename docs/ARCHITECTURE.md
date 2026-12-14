# Honolulo Tourism — Arquitectura del Proyecto

> Microservicios **Flask + PostgreSQL 16** para monitoreo meteorológico, catálogo de lugares turísticos, boletería, opiniones y cuentas de usuario en Honolulo (Tingo María, Perú).

---

## Vista General

```mermaid
flowchart TD
    subgraph CLIENT["Capa de Cliente"]
        BROWSER["Navegador Web<br/>(Visitantes · Usuarios · Admin)"]
    end

    subgraph GATEWAY["Capa Perimetral"]
        CADDY["Caddy (solo AWS)<br/>HTTPS automático · :80/:443"]
        WEB["web · Flask :8000<br/>UI Jinja2+Tailwind · API Gateway /api/v1<br/>Sesión HttpOnly · CSRF · Rate Limit"]
    end

    subgraph BACKEND["Microservicios — Red Interna Docker"]
        AUTH["auth :5001<br/>Registro · OTP email<br/>Login · JWT+Refresh"]
        WEATHER["weather :5002<br/>Clima actual · Historial<br/>Serie horaria observada"]
        FORECAST["forecast :5003<br/>Pronósticos · Calendario<br/>Evaluación de precisión"]
        CATALOG["catalog :5004<br/>Lugares · Fotos WebP<br/>Opiniones · Boletería · Visitas"]
    end

    subgraph LIB["Librería Compartida"]
        COMMON["honolulo_common<br/>RFC 7807 · JWT · WeatherProvider<br/>HTTP pool · Utilidades"]
    end

    subgraph DATA["Persistencia — PostgreSQL 16"]
        AUTH_DB[("auth_db")]
        WEATHER_DB[("weather_db")]
        FORECAST_DB[("forecast_db")]
        CATALOG_DB[("catalog_db")]
        MEDIA[("media<br/>Volumen Docker")]
    end

    subgraph EXTERNAL["Servicios Externos"]
        OPENMETEO["Open-Meteo API"]
        SMTP["Servidor SMTP"]
    end

    BROWSER <-->|"HTTP/HTTPS<br/>Cookies HttpOnly + CSRF"| CADDY
    CADDY -->|"reverse_proxy"| WEB

    WEB -->|"POST /auth/*"| AUTH
    WEB -->|"GET /api/v1/weather/*"| WEATHER
    WEB -->|"GET /api/v1/weather/forecast/*"| FORECAST
    WEB -->|"GET /api/v1/places · /reviews · /tickets"| CATALOG
    WEB -->|"GET /media/{clave}"| CATALOG

    FORECAST -->|"GET /internal/observations<br/>INTERNAL_API_TOKEN"| WEATHER

    COMMON -.-> AUTH
    COMMON -.-> WEATHER
    COMMON -.-> FORECAST
    COMMON -.-> CATALOG
    COMMON -.-> WEB

    AUTH --> AUTH_DB
    WEATHER --> WEATHER_DB
    FORECAST --> FORECAST_DB
    CATALOG --> CATALOG_DB
    CATALOG --> MEDIA

    AUTH -->|"SMTP/STARTTLS :587"| SMTP
    WEATHER -->|"HTTPS REST"| OPENMETEO
    FORECAST -->|"HTTPS REST"| OPENMETEO
```

---

## Estructura de Directorios

```
Honolulo-Tourism/
├── services/
│   ├── web/            ← UI + API Gateway (único punto de entrada público)
│   │   ├── app/
│   │   │   ├── pages.py         # Páginas HTML (Jinja2)
│   │   │   ├── api.py           # BFF gateway: clima, pronóstico, lugares, media
│   │   │   ├── reviews_api.py   # Proxy opiniones
│   │   │   ├── tickets_api.py   # Proxy boletería
│   │   │   ├── visits_api.py    # Proxy afluencia
│   │   │   ├── admin.py         # Panel admin: lugares y fotos
│   │   │   ├── admin_reviews.py # Moderación de opiniones
│   │   │   ├── admin_security.py# Auditoría de seguridad
│   │   │   ├── upstream.py      # Llamadas a microservicios (Bearer JWT)
│   │   │   ├── relay.py         # Reenvío de respuestas al navegador
│   │   │   ├── ratelimit.py     # Rate limiting por IP (en memoria)
│   │   │   ├── security.py      # CSP, HSTS, headers de seguridad
│   │   │   ├── templates/       # Jinja2 HTML
│   │   │   └── static/          # CSS + JS (reviews, tickets, visits)
│   │   ├── tests/
│   │   └── Dockerfile
│   ├── auth/           ← Cuentas y autenticación
│   │   ├── app/
│   │   │   ├── api.py           # Rutas: register, verify, login, refresh, logout
│   │   │   ├── models.py        # User, EmailVerification, RefreshToken, AuditEvent
│   │   │   ├── mailer.py        # Backends de correo (@register_backend)
│   │   │   ├── passwords.py     # Política de contraseñas (@password_rule)
│   │   │   ├── verification.py  # OTP de 6 dígitos (HMAC, nunca en texto plano)
│   │   │   ├── tokens.py        # JWT HS256 + refresh rotatorio
│   │   │   ├── audit.py         # Registro de eventos de seguridad
│   │   │   └── names.py         # Validación de nombres reales
│   │   ├── migrations/
│   │   └── Dockerfile
│   ├── weather/        ← Clima actual e historial
│   │   ├── app/
│   │   │   ├── api.py           # current, refresh, history, location, status
│   │   │   ├── models.py        # Observaciones y caché
│   │   │   └── /internal/observations (endpoint interno)
│   │   ├── migrations/
│   │   └── Dockerfile
│   ├── forecast/       ← Pronósticos y evaluación
│   │   ├── app/
│   │   │   ├── api.py           # forecast, calendar, evaluation, scoring-parameters
│   │   │   ├── models.py        # WeatherForecast, ScoringParameters, ForecastEvaluation
│   │   │   ├── domain/
│   │   │   │   ├── scoring.py   # Fórmula de precisión parametrizable
│   │   │   │   └── daily.py     # Agregación diaria
│   │   │   └── jobs.py          # Tareas periódicas
│   │   ├── migrations/
│   │   └── Dockerfile
│   └── catalog/        ← Lugares, opiniones, boletería, visitas
│       ├── app/
│       │   ├── api.py           # Rutas CRUD lugares + fotos
│       │   ├── models.py        # Place, PlacePhoto, PlaceReview, PlaceVisit, TicketOrder
│       │   ├── reviews.py       # Lógica de opiniones y moderación
│       │   ├── tickets.py       # Boletería (compra, validación, resumen)
│       │   ├── visits_api.py    # Afluencia de visitantes
│       │   ├── visit_model.py   # Holt-Winters multiplicativo
│       │   ├── service.py       # Lógica de lugares y fotos (WebP, EXIF stripping)
│       │   └── seed.py          # Datos iniciales (cascadas)
│       ├── migrations/
│       └── Dockerfile
├── libs/
│   └── honolulo_common/         ← Paquete compartido (instalado editable)
│       ├── errors.py            # ApiError RFC 7807
│       ├── security.py          # @auth_required (JWT HS256)
│       ├── weather_provider.py  # Interfaz abstracta + @register_provider
│       ├── openmeteo.py         # Implementación Open-Meteo
│       ├── http_client.py       # requests.Session con pool (sin cookies)
│       ├── location.py          # Coordenadas desde env vars
│       ├── conditions.py        # WMO → texto en español
│       ├── timeutil.py          # Helpers UTC y zonas horarias
│       ├── app_setup.py         # Logging, request-id, healthcheck, require_secrets
│       └── pagination.py        # limit/offset helpers
├── infra/postgres/init/         ← Crea 4 DBs + 4 roles (Docker)
├── deploy/aws/                  ← Caddy + docker-compose.aws.yml
├── qa/                          ← 176 pruebas E2E (sistema corriendo)
├── scripts/
│   ├── dev.py                   # Entorno local sin Docker
│   ├── run_tests.py             # 826 pruebas unitarias/integración
│   ├── stress.py                # Pruebas de estrés (solo 127.0.0.1)
│   ├── check_secrets.py         # Vigila que no haya claves en el código
│   └── freeze_lock.py           # Fija versiones de dependencias
├── .github/workflows/tests.yml  ← CI: Python 3.12, pruebas + pip-audit
├── docker-compose.yml
└── requirements-dev.txt
```

---

## Servicios y Responsabilidades

| Servicio | Puerto | Base de datos | Responsabilidad principal |
|----------|--------|---------------|--------------------------|
| **web** | 8000 | — (sin estado) | UI Jinja2+Tailwind, API Gateway `/api/v1`, sesión por cookies HttpOnly, CSRF, rate limiting, proxy de medios, panel admin |
| **auth** | 5001 | `auth_db` | Registro con nombre real, OTP por email (6 dígitos vía SMTP), login, JWT HS256 + refresh rotatorio, auditoría de seguridad |
| **weather** | 5002 | `weather_db` | Clima actual, historial, refresco, serie horaria, endpoint interno `/internal/observations` |
| **forecast** | 5003 | `forecast_db` | Pronósticos (insert-only), calendario, evaluación de precisión con fórmula parametrizable |
| **catalog** | 5004 | `catalog_db` + vol. `media` | Lugares/cascadas, fotos WebP, opiniones (1-5 ⭐), boletería (S/5.00), afluencia de visitantes |
| **honolulo_common** | — | — | RFC 7807, JWT, WeatherProvider, HTTP pool, coordenadas, utilidades |

---

## Comunicación entre Servicios

```mermaid
sequenceDiagram
    participant B as Navegador
    participant W as web :8000
    participant A as auth :5001
    participant WS as weather :5002
    participant F as forecast :5003
    participant C as catalog :5004

    Note over B,W: Sesión vía cookies HttpOnly<br/>(web NO conoce JWT_SECRET_KEY)

    B->>W: POST /registro (form + CSRF)
    W->>A: POST /api/v1/auth/register (anonymous)
    A-->>W: 201 verification_required
    W-->>B: Redirect /verificar

    B->>W: POST /verificar (código 6 dígitos)
    W->>A: POST /api/v1/auth/verify-email
    A-->>W: 200 {access_token, refresh_token}
    W-->>B: Set-Cookie HttpOnly → redirect /

    B->>W: GET /api/v1/weather/current (cookie)
    W->>WS: GET /api/v1/weather/current (Bearer JWT)
    WS-->>W: 200 JSON
    W-->>B: 200 JSON (relay)

    Note over W: Si 401 → auto-refresh con auth

    B->>W: POST /api/v1/weather/refresh
    par Paralelo (ThreadPool)
        W->>WS: POST /api/v1/weather/refresh
        W->>F: POST /api/v1/weather/forecast/refresh
    end
    WS-->>W: 200
    F-->>W: 200
    W-->>B: 200 (merge)

    F->>WS: GET /internal/observations<br/>(INTERNAL_API_TOKEN)
    WS-->>F: 200 observaciones

    B->>W: GET /api/v1/places (sin cookie)
    W->>C: GET /api/v1/places (anonymous)
    C-->>W: 200 JSON público
    W-->>B: 200 JSON
```

---

## Modelo de Datos (Database-per-Service)

```mermaid
erDiagram
    %% ─── auth_db ───
    users {
        UUID id PK
        string email UK
        string email_canonical UK
        string password_hash
        string first_name
        string last_name
        string role "user | admin"
        bool is_active
        int failed_attempts
        datetime locked_until
        datetime email_verified_at
        datetime privacy_accepted_at
    }
    email_verifications {
        UUID id PK
        UUID user_id FK
        string code_hash "HMAC, nunca texto plano"
        string purpose
        datetime expires_at
        int attempts
    }
    refresh_tokens {
        UUID id PK
        UUID user_id FK
        UUID family_id
        string token_hash "SHA-256"
        datetime expires_at
        datetime revoked_at
    }
    audit_events {
        bigint id PK
        datetime occurred_at
        string event
        UUID user_id FK
        string email_hint "enmascarado"
        string ip
        jsonb detail
    }
    users ||--o{ email_verifications : "tiene"
    users ||--o{ refresh_tokens : "tiene"
    users ||--o{ audit_events : "genera"

    %% ─── catalog_db ───
    places {
        UUID id PK
        string slug UK
        string name
        text description
        string difficulty "easy|moderate|hard"
        int hike_minutes
        string status "draft|published|archived"
    }
    place_photos {
        UUID id PK
        UUID place_id FK
        string alt_text
        bool is_cover
        int width
        int height
    }
    place_reviews {
        UUID id PK
        UUID place_id FK
        string user_id "texto, sin FK a auth"
        string author_name "Nombre I."
        int rating "1-5"
        text comment "3-1000 chars"
        bool pinned
    }
    place_visits {
        bigint id PK
        UUID place_id FK
        date visit_date
        int visitors "0-50000"
        string source "registro|demo"
    }
    ticket_orders {
        UUID id PK
        string code UK "HN-XXXXXXXX"
        UUID place_id FK
        string user_id
        date visit_date
        int quantity "1-20"
        int total_cents
        string payment_method "yape|plin|tarjeta|efectivo"
        string status "pagado|usado|anulado"
    }
    places ||--o{ place_photos : "tiene"
    places ||--o{ place_reviews : "recibe"
    places ||--o{ place_visits : "registra"
    places ||--o{ ticket_orders : "vende"

    %% ─── forecast_db ───
    weather_forecasts {
        bigint id PK
        string location_code
        datetime issued_at
        datetime target_at
        float temperature_c
        int humidity_pct
        float precipitation_mm
        string condition
    }
    scoring_parameters {
        int version PK
        jsonb weights
        jsonb tolerances
        bool is_active
    }
    forecast_evaluations {
        bigint id PK
        bigint forecast_id FK
        int params_version FK
        float accuracy_score "0-100"
        string accuracy_label
        jsonb variables
    }
    weather_forecasts ||--o{ forecast_evaluations : "se evalúa"
    scoring_parameters ||--o{ forecast_evaluations : "usa fórmula"
```

> [!NOTE]
> No existen **foreign keys entre bases de datos** de distintos servicios. Por ejemplo, `place_reviews.user_id` almacena el UUID del usuario como texto, sin referencia directa a `auth_db.users`.

---

## Seguridad

```mermaid
flowchart LR
    subgraph PERIMETER["Perímetro"]
        RL["Rate Limiter<br/>IP en memoria"]
        CSRF["Token CSRF"]
        CSP["Content-Security-Policy<br/>HSTS · COOP · X-Frame"]
    end

    subgraph SESSION["Sesión"]
        COOKIE["Cookies HttpOnly<br/>access + refresh"]
        ROTATE["Refresh rotatorio<br/>Detección de reuso"]
    end

    subgraph AUTH_SEC["Auth Service"]
        SCRYPT["Contraseña: scrypt + sal"]
        LOCKOUT["Bloqueo tras 5 fallos"]
        OTP["OTP 6 dígitos<br/>HMAC · 10 min · 5 intentos"]
        AUDIT["Auditoría: login, registro,<br/>bloqueo, token reuse..."]
    end

    subgraph SECRETS["Gestión de Secretos"]
        NOSRC["Cero secretos en código<br/>(check_secrets.py)"]
        NOSTART["Servicios NO arrancan<br/>sin secretos fuertes"]
        SEPARATION["web NO conoce JWT_SECRET_KEY"]
    end

    RL --> COOKIE
    CSRF --> COOKIE
    CSP --> COOKIE
    COOKIE --> ROTATE
    ROTATE --> SCRYPT
    SCRYPT --> LOCKOUT
    LOCKOUT --> OTP
    OTP --> AUDIT
```

| Mecanismo | Detalle |
|-----------|---------|
| **Contraseñas** | scrypt con sal, mínimo 10 caracteres, sin comunes ni nombre/email |
| **Sesión** | Cookies `HttpOnly` + `Secure` (producción). JWT nunca expuesto a JS |
| **Rate limiting** | 10 logins/5min, 10 registros/30min, 300 req/min total por IP |
| **OTP** | 6 dígitos, HMAC almacenado, 10 min TTL, 5 intentos, reenvío cada 60s |
| **Auditoría** | Cada evento de seguridad con IP y pista del correo, retención 180 días |
| **Cabeceras** | CSP, COOP, X-Frame-Options DENY, HSTS, Permissions-Policy |

---

## Infraestructura y Despliegue

```mermaid
flowchart TD
    subgraph LOCAL["Desarrollo Local (sin Docker)"]
        DEV["scripts/dev.py up"]
        PG_EMBED["PostgreSQL embebido<br/>(pgserver)"]
        FIVE["5 procesos Flask<br/>127.0.0.1:5001-5004 + :8000"]
    end

    subgraph DOCKER["Docker Compose"]
        DC["docker-compose.yml"]
        PG16["postgres:16<br/>4 DBs · 4 roles"]
        SVCS["4 microservicios<br/>(red interna)"]
        WEB_D["web :8000<br/>(127.0.0.1 por defecto)"]
        VOLS["Volúmenes:<br/>pgdata + media"]
    end

    subgraph AWS["AWS EC2"]
        DC_AWS["docker-compose.aws.yml"]
        CADDY_D["Caddy :80/:443<br/>HTTPS automático<br/>Slowloris protection"]
        WEB_AWS["web :8000<br/>(solo red interna)"]
    end

    subgraph CI["GitHub Actions"]
        TESTS["826 pruebas unitarias<br/>Python 3.12 + pgserver"]
        AUDIT_CI["pip-audit<br/>(vulnerabilidades)"]
        SECRETS["check_secrets.py"]
    end

    DEV --> PG_EMBED --> FIVE
    DC --> PG16 --> SVCS --> WEB_D
    DC --> VOLS
    DC_AWS --> CADDY_D --> WEB_AWS
    CI --> TESTS
    CI --> AUDIT_CI
    CI --> SECRETS
```

| Entorno | Cómo se levanta | Notas |
|---------|-----------------|-------|
| **Local** | `python scripts/dev.py up` | PostgreSQL embebido, genera secretos en `.env.local` |
| **Docker** | `docker compose up --build` | Un solo PostgreSQL, 4 DBs, `web` en `127.0.0.1:8000` |
| **AWS** | `docker-compose.aws.yml` + Caddy | HTTPS automático, solo Caddy expuesto al exterior |
| **CI** | GitHub Actions en cada push/PR | 826 tests + pip-audit + check_secrets |

---

## Extensibilidad (SOLID — Abierto/Cerrado)

Todo se extiende **escribiendo código nuevo**, sin editar el existente:

| Extensión | Mecanismo | Ubicación |
|-----------|-----------|-----------|
| Backend de correo | `@register_backend("nombre")` | `services/auth/app/mailer.py` |
| Seguridad SMTP | `@register_smtp_security("nombre")` | `services/auth/app/mailer.py` |
| Regla de contraseña | `@password_rule` | `services/auth/app/passwords.py` |
| Norma para comentarios | `@comment_rule` / `@comment_sanitizer` | `services/catalog/app/review_schemas.py` |
| Proveedor del clima | `@register_provider("nombre")` | `libs/honolulo_common/.../weather_provider.py` |
| Regla de rate limit | `Rule(...)` en `default_rules()` | `services/web/app/ratelimit.py` |
| Almacén de rate limit | Clase con `hit(key, limit, window)` | `services/web/app/ratelimit.py` |
| Comando de desarrollo | `@command("nombre")` | `scripts/dev.py` |
| Escenario de estrés | `@scenario("nombre")` | `scripts/stress.py` |

---

## Pruebas

| Suite | Cantidad | Descripción |
|-------|----------|-------------|
| `honolulo_common` | 178 | Librería compartida |
| `auth` | 149 | Registro, login, OTP, auditoría |
| `weather` | 30 | Clima actual e historial |
| `forecast` | 88 | Pronósticos y evaluación |
| `catalog` | 179 | Lugares, fotos, opiniones, boletería |
| `web` | 202 | Gateway, sesión, admin, rate limit |
| **Total unitarias** | **826** | PostgreSQL real vía `pgserver` |
| `qa/` (E2E) | 176 | Sistema completo corriendo, sin mocks |

---

## API Endpoints

| Método · Ruta | Servicio | Acceso |
|---------------|----------|--------|
| `GET /api/v1/weather/current` · `history` · `location` · `status` | weather | sesión |
| `POST /api/v1/weather/refresh` | weather+forecast | sesión |
| `GET /api/v1/weather/forecast?date=` · `calendar?month=` | forecast | sesión |
| `GET /api/v1/weather/evaluation/{id}` · `?date=` | forecast | sesión |
| `GET·PUT /api/v1/weather/scoring-parameters` | forecast | sesión (PUT: admin) |
| `GET /api/v1/places[/{slug}]` | catalog | público |
| `GET /api/v1/places/{slug}/reviews` | catalog | público |
| `GET·PUT·DELETE /api/v1/places/{slug}/reviews/mine` | catalog | sesión |
| `PUT /api/v1/reviews/{id}/pin` · `DELETE /api/v1/reviews/{id}` | catalog | admin |
| `POST /api/v1/tickets` · `GET .../mine` · `POST .../cancel` | catalog | sesión |
| `POST /api/v1/admin/tickets/validate` · `GET .../summary` | catalog | admin |
| `GET /media/{clave}` | catalog (proxy) | público |
| `POST /auth/register · verify-email · login · refresh · logout` | auth | público/sesión |
