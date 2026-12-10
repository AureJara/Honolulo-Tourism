# Honolulo — Monitoreo meteorológico, lugares y cuentas de usuario

Implementación del [`spec.md`](spec.md): microservicios **Flask + PostgreSQL** que muestran el clima actual y el
pronóstico de Honolulo (Tingo María) con calendario según el diseño, **evaluación de la precisión de los pronósticos**,
catálogo de lugares editable por un administrador, **opiniones y puntuación (1 a 5 estrellas) de los visitantes con
moderación del administrador** (fijar o eliminar comentarios) y registro de usuarios con confirmación de correo.

## Arquitectura

El sistema implementa una arquitectura orientada a **microservicios desacoplados** desarrollada con **Flask** y **PostgreSQL 16**, siguiendo el patrón *Database-per-Service*. La superficie de ataque externa está estrictamente delimitada: únicamente el servicio `web` expone puertos al exterior actuando como servidor web y API Gateway, mientras que los microservicios de dominio operan en una red interna privada.

### Diagrama de arquitectura

```mermaid
flowchart TD
    subgraph CLIENT["Capa de Cliente"]
        USER["Navegador Web / Cliente\n(Visitantes, Usuarios autenticados, Admin)"]
    end

    subgraph GATEWAY["Capa Perimetral y Servidor Web"]
        WEB["web (Flask :8000)\nUI, API Gateway /api/v1, Proxy de Medios\nOpiniones y moderación, políticas\nGestor de sesión y cookies HttpOnly"]
    end

    subgraph BACKEND["Capa de Microservicios (Red Interna)"]
        AUTH["auth-service (:5001)\nRegistro, Verificación OTP por email\nLogin, Emisión y Rotación JWT"]
        WEATHER["weather-service (:5002)\nClima actual, Historial observado\nSerie horaria de observaciones"]
        FORECAST["forecast-service (:5003)\nPronósticos diarios y horarios\nCalendario y Evaluación de precisión"]
        CATALOG["catalog-service (:5004)\nCatálogo de lugares y rutas turísticas\nOpiniones, puntuación y moderación\nProcesamiento WebP y Auditoría"]
    end

    subgraph COMMON["Librería Compartida"]
        HONOLULO_COMMON["libs/honolulo_common\nRFC 7807, Validador JWT\nInterfaz WeatherProvider (+ Open-Meteo)\nCoordenadas, Condiciones y Utilidades"]
    end

    subgraph DATA["Capa de Persistencia y Almacenamiento (PostgreSQL 16)"]
        AUTH_DB[("auth_db\nCuentas, códigos OTP, tokens")]
        WEATHER_DB[("weather_db\nObservaciones y caché de clima")]
        FORECAST_DB[("forecast_db\nPronósticos y evaluaciones")]
        CATALOG_DB[("catalog_db\nLugares, rutas, fotos, opiniones y auditoría")]
        MEDIA_VOL[("media (Volumen Docker)\nImágenes WebP sin metadatos")]
    end

    subgraph EXTERNAL["Servicios e Integraciones Externas"]
        OPENMETEO["API Open-Meteo\n(Datos climáticos y pronósticos)"]
        SMTP["Servidor SMTP\n(Envío de códigos de 6 dígitos)"]
    end

    %% Flujos de Cliente a Web
    USER <-->|"HTTP / HTTPS\nCookies HttpOnly + CSRF"| WEB

    %% Flujos de Web Gateway a Microservicios
    WEB -->|"POST /auth/* (Registro, OTP, Login, Refresh)"| AUTH
    WEB -->|"GET, POST /api/v1/weather/* (Bearer JWT)"| WEATHER
    WEB -->|"GET, PUT /api/v1/weather/forecast/* (Bearer JWT)"| FORECAST
    WEB -->|"GET /api/v1/places y /reviews (público)\nPUT, DELETE /reviews/mine y /admin/* (Bearer JWT)"| CATALOG
    WEB -->|"GET /media/{clave} (Proxy a catálogo)"| CATALOG

    %% Comunicación inter-servicio
    FORECAST -->|"GET /internal/observations\n(Cabecera: INTERNAL_API_TOKEN)"| WEATHER

    %% Librería compartida
    HONOLULO_COMMON -.-> AUTH
    HONOLULO_COMMON -.-> WEATHER
    HONOLULO_COMMON -.-> FORECAST
    HONOLULO_COMMON -.-> CATALOG
    HONOLULO_COMMON -.-> WEB

    %% Microservicios a Bases de Datos
    AUTH -->|"psycopg / auth_svc"| AUTH_DB
    WEATHER -->|"psycopg / weather_svc"| WEATHER_DB
    FORECAST -->|"psycopg / forecast_svc"| FORECAST_DB
    CATALOG -->|"psycopg / catalog_svc"| CATALOG_DB
    CATALOG -->|"Lectura / Escritura"| MEDIA_VOL

    %% Microservicios a Servicios Externos
    AUTH -->|"SMTP / STARTTLS (Puerto 587)"| SMTP
    WEATHER -->|"HTTPS / REST (vía WeatherProvider)"| OPENMETEO
    FORECAST -->|"HTTPS / REST (vía WeatherProvider)"| OPENMETEO
```

### Componentes y responsabilidades

| Servicio | Puerto | Responsabilidad | Spec |
|---|---|---|---|
| `web` | 8000 | Pantallas (Jinja2 + Tailwind), pasarela de la API (`/api/v1`), sesión por cookies `HttpOnly`, renovación de tokens, panel de administración, opiniones, políticas de privacidad y de cookies | RF01–RF07 (UI), Esc. 6–8 (UI) |
| `auth-service` | 5001 | Registro (nombre y apellido reales, consentimiento), **código de 6 dígitos enviado por correo al usuario**, política de contraseñas, login, JWT + refresh rotatorio | RF01, Esc. 7 y 8 |
| `weather-service` | 5002 | Clima actual, historial, refresco, serie horaria observada y endpoint interno `/internal/observations` | RF02, RF03, RF06–RF08, RN04, RN08 |
| `forecast-service` | 5003 | Pronósticos (solo inserción), calendario, evaluación y puntuación parametrizable de precisión | RF04, RF05, RF09–RF11 |
| `catalog-service` | 5004 | Lugares (cascadas/rutas), fotos (validadas y re-codificadas a WebP sin metadatos), **opiniones y puntuación**, moderación (fijar/eliminar) y auditoría de cambios | Esc. 6 y opiniones |
| `libs/honolulo_common` | — | Errores RFC 7807 (`application/problem+json`), validación JWT, interfaz de proveedores meteorológicos (Open-Meteo incluido) y utilidades comunes | — |

### Principios y patrones arquitectónicos

1. **Patrón API Gateway y Perímetro Seguro (`web`)**:
   - Es el único punto de entrada público expuesto (`:8000`; en Docker Compose se publica solo en `127.0.0.1`, ver `WEB_BIND`, para que detrás de Caddy nadie pueda saltárselo). **En Docker Compose** los microservicios de backend no publican puertos al host; en desarrollo local (`scripts/dev.py`) escuchan solo en `127.0.0.1`.
   - El cliente se comunica exclusivamente mediante cookies de sesión `HttpOnly` y protección contra CSRF con token dedicado.
   - Aplica el principio de menor privilegio: `web` **no conoce** la clave secreta `JWT_SECRET_KEY`. Su rol es intermediar peticiones, inyectar el token Bearer recibido de `auth-service` hacia los microservicios protegidos y orquestar la rotación transparente de credenciales.

2. **Aislamiento de Persistencia (Database-per-Service)**:
   - Cada microservicio posee su propia base de datos física (`auth_db`, `weather_db`, `forecast_db`, `catalog_db`) con usuarios dedicados en Docker (`auth_svc`, `weather_svc`, etc.) y esquemas independientes (el PostgreSQL embebido de desarrollo usa un único usuario local).
   - No existen claves foráneas ni dependencias directas a nivel de base de datos entre servicios distintos: por ejemplo, las opiniones de `catalog-service` guardan el identificador de la cuenta como texto, sin clave foránea hacia `auth_db`.

3. **Comunicación Inter-Servicio y Seguridad**:
   - Peticiones autenticadas hacia servicios de dominio emplean tokens JWT firmados con algoritmo HS256.
   - La sincronización entre `forecast-service` y `weather-service` (para obtener observaciones reales contra las cuales evaluar la precisión) se realiza vía HTTP interno mediante el endpoint `/internal/observations`, autenticado por una clave precompartida (`INTERNAL_API_TOKEN`). Ninguna clave está escrita en el código: cada servicio las lee del entorno y **no arranca sin secretos fuertes**.

4. **Gestión de Medios y Multimedia**:
   - La carga, validación binaria profunda (inspección de cabeceras mágicas, rechazo de formatos no válidos o metadatos EXIF/GPS) y re-codificación a formato WebP son gestionadas por `catalog-service`.
   - Los archivos se almacenan en un volumen Docker persistente (`media`), y son servidos eficientemente hacia los clientes a través del endpoint de proxy `/media/{clave}` en `web` con cabeceras de caché inmutable y soporte de ETag.

5. **Extensibilidad (SOLID, en especial abierto/cerrado)**:
   - Las variantes se añaden **escribiendo código nuevo, sin editar el que ya funciona**: formas de enviar correo, reglas de contraseña y de comentarios, comandos de desarrollo y proveedores del clima se registran con un decorador y se eligen por configuración.
   - Los puntos de extensión están en la sección [Cómo extender el sistema](#cómo-extender-el-sistema-solid-en-especial-abiertocerrado).

## Cómo ejecutarlo

### Sin Docker (lo probado)

```bash
python -m venv .venv
.venv\Scripts\activate                 # Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
python scripts/dev.py up               # PostgreSQL embebido + migraciones + 5 servicios
```

Abre <http://127.0.0.1:8000> y crea una cuenta en `/registro`. Sin Internet no hay datos de clima: el sistema no
inventa datos (RN03) y mostrará el aviso de servicio no disponible.

> `dev.py` se niega a arrancar si un puerto está ocupado (evita servidores antiguos sirviendo código desactualizado)
> y al cerrar termina todo el árbol de procesos. **Los secretos no están en el código:** la primera vez genera claves
> aleatorias en `.env.local` (ignorado por git).
>
> `dev.py`, `run_tests.py` y `stress.py` usan siempre el Python del proyecto (`.venv`): si los lanzas con el Python del
> sistema se relanzan solos con el del proyecto (`HONOLULO_SIN_VENV=1` lo desactiva), así no falta ninguna librería.

**Servidor de los servicios.** Por defecto `dev.py up` usa el servidor de desarrollo de Flask. Con
`python scripts/dev.py up --server waitress` usa **waitress**, un servidor de producción que funciona en Windows: reutiliza
las conexiones y aguanta cientos de personas a la vez sin dejar al equipo sin puertos (ver «Resistencia a abusos y pruebas de
estrés»). Es el que conviene para medir carga. En Docker se usa gunicorn.

**Correo con el código de confirmación (envío real).** Mientras no configures un correo, `dev.py up` trabaja en *modo
archivo*: el mensaje queda en `.mail/` y **no se envía**. Lo dice al arrancar y también la pantalla del código
(«Modo de desarrollo: el código NO se envió a tu correo…»): `auth` informa en `delivery` si el correo sale a Internet y la
web solo afirma «te enviamos un código» cuando es verdad. En producción el envío es siempre externo y no se revela nada de la
configuración. Para que el código llegue al correo con el que se registra cada persona:

```bash
python scripts/dev.py setup-mail                 # tu Gmail y su contraseña de APLICACIÓN (16 letras, no la normal; no se muestra)
python scripts/dev.py test-mail tu_correo@gmail.com   # comprueba el envío antes de usarlo
python scripts/dev.py up                         # ahora los códigos salen por correo
```

`setup-mail` solo acepta una contraseña de aplicación de Google (16 letras) y nunca repite lo que escribes; si lo guardado
no tiene esa forma, `dev.py up` lo avisa al arrancar (Gmail rechazaría cada envío con el error 535).

La contraseña de aplicación se crea en <https://myaccount.google.com/apppasswords> (requiere verificación en dos pasos) y
se guarda solo en `.env.local`. La automatización de QA necesita leer los códigos de `.mail/`, así que se ejecuta con
`python scripts/dev.py up --mail file --no-rate-limit` (sin límite por IP: la QA hace cientos de registros desde una misma IP).

**Administrador** (modera opiniones y edita descripciones y fotos de los lugares en `/admin/lugares`):

```bash
python scripts/dev.py create-admin               # crea uno nuevo (pide nombre, apellido y contraseña sin mostrarla)
python scripts/dev.py set-role <correo> admin    # o promueve una cuenta existente (con `user` la degrada)
python scripts/dev.py set-password <correo>      # restablece la contraseña de una cuenta (la escribes sin que se vea)
```

`set-password` aplica la misma política que el registro, desbloquea la cuenta, cierra todas sus sesiones abiertas y deja el
cambio en la auditoría. En el servidor de AWS: `docker compose exec auth flask --app app:create_app set-password`.

### Con Docker Compose

```bash
cp .env.example .env                   # completar secretos, contraseñas y el SMTP (ver abajo)
docker compose up --build              # http://localhost:8000
```

> Las imágenes se construyeron y los 7 contenedores quedaron sanos en Docker Desktop (diciembre de 2026), y se midió la
> capacidad con k6 (ver «Varios procesos de la web» más abajo). Para medir, el `.env` debe llevar `RATE_LIMIT_ENABLED=0`;
> **nunca en producción**.

La web arranca con **2 procesos** (`WEB_WORKERS`) y un contenedor **Redis** interno, sin puertos ni disco, donde comparten el
límite por IP, la caché de lugares y la renovación de sesión (`SHARED_STORE_URL`). Con `WEB_WORKERS=1` y
`SHARED_STORE_URL=` vacío vuelve a un solo proceso en memoria.

**Correo real (código de confirmación).** En producción `MAIL_BACKEND=smtp`. Con Gmail: `SMTP_HOST=smtp.gmail.com`,
`SMTP_PORT=587`, `SMTP_USER=tu_cuenta@gmail.com` y `SMTP_PASSWORD` = una **contraseña de aplicación** de Google
(requiere verificación en dos pasos; no la contraseña normal).

### Mostrarlo en internet desde tu PC (túnel de Cloudflare)

Para una demo o una exposición, sin servidor y sin abrir puertos del router: `cloudflared` abre una conexión de salida hacia
Cloudflare y da una dirección `https://…trycloudflare.com`. Solo se publica la web (`127.0.0.1:8000`); los demás servicios,
PostgreSQL y Redis quedan adentro. Probado en diciembre de 2026: visitantes de afuera abrieron la portada, los lugares y las
fotos sin errores, y la web registró la IP real de cada uno.

Antes, en el `.env`: `RATE_LIMIT_ENABLED=1` (en internet siempre encendido), `COOKIE_SECURE=1` (el túnel usa HTTPS) y
`TRUSTED_PROXY_HOPS=1` (si no, todos los visitantes llegan con la IP del túnel y el límite por IP los bloquea juntos).

```powershell
winget install --id Cloudflare.cloudflared         # o el .exe de github.com/cloudflare/cloudflared/releases
docker compose up -d
cloudflared tunnel --url http://localhost:8000     # muestra la dirección pública; Ctrl+C la cierra
docker compose logs -f --since 5m web              # visitas en vivo: IP, hora (UTC), página y navegador
```

- La PC tiene que quedar prendida con Docker; si cierras el túnel, la dirección cambia.
- Cualquiera con el enlace entra. El túnel rápido admite **200 peticiones a la vez** (luego `429`) y no tiene garantía: es
  para pruebas. Para algo estable, un túnel con nombre (cuenta de Cloudflare y dominio propio).
- **No apuntes k6 a esa dirección:** las pruebas de carga son solo en local.
- Sin SMTP configurado nadie puede registrarse: el código de confirmación no sale. Configura el correo (arriba) o muestra la
  parte pública.
- Netlify no sirve para esto: solo publica páginas estáticas y funciones en JavaScript, TypeScript o Go.

### Despliegue en AWS

Guía paso a paso en [`docs/despliegue-aws.md`](docs/despliegue-aws.md): un servidor EC2 con Docker Compose y **Caddy**
delante (HTTPS automático, corte de conexiones lentas y de cuerpos gigantes). Los archivos están en `deploy/aws/`:
`Caddyfile`, `docker-compose.aws.yml` (solo Caddy queda abierto, puertos 80 y 443) y `generar-env.sh` (crea el `.env`
con secretos aleatorios sin sobrescribir uno existente). **No se han construido ni ejecutado**: se verificaron con pruebas
estáticas y ejecutando el script, y la guía dice dónde mirar si algo falla.

## Pruebas

```bash
python scripts/run_tests.py            # revisión de secretos + 989 pruebas: común 192 · auth 157 · weather 30 · forecast 88 · catalog 235 · web 287
python scripts/dev.py up --mail file --no-rate-limit   # (otra terminal) el sistema para la QA de extremo a extremo
cd qa && python -m pytest -q           # 191 pruebas de QA de extremo a extremo contra el sistema corriendo
```

La integración continua (`.github/workflows/tests.yml`, GitHub Actions con Python 3.12) ejecuta en cada `push` a `main` y
en cada *pull request*: `scripts/run_tests.py` (secretos y suites), la **QA de extremo a extremo** de `qa/` (contra el sistema
completo, levantado en el propio runner; las pruebas de rendimiento corren aparte y no bloquean) y `pip-audit`. Como la base
del runner empieza vacía, la CI espera el primer pronóstico del proveedor del clima y corre primero las pruebas de
aceptación, que registran cuentas. El trabajo
`listo-para-produccion` resume los tres: se exige en la protección de la rama `main`, y el servidor se actualiza solo cuando
está en verde.

Las suites usan **PostgreSQL real** (no SQLite): `TEST_DATABASE_URL` si existe, o uno embebido con `pgserver`. Las
unitarias simulan el proveedor externo; las de `qa/` no usan mocks. Ver el **[informe de QA](qa/QA-REPORT.md)**
(estrategia, trazabilidad con el spec, 8 defectos corregidos y lo que queda por probar).

## Lo que implementa cada escenario nuevo

- **Esc. 6 — administrador:** `/admin/lugares` (solo rol `admin`) edita nombre, descripción, datos de la ruta y estado, y
  sube/elimina fotos y elige la portada. Las fotos se validan por contenido (no por extensión), se re-codifican a WebP
  sin metadatos (EXIF/GPS), con límites de tamaño y de píxeles; cada cambio queda en el historial con autor. El
  visitante ve los lugares en la pantalla principal.
- **Esc. 9 — visitante sin cuenta:** la pantalla principal (`/`) es pública. Sin sesión se ven las cascadas, sus fotos y las
  opiniones; el clima, el pronóstico y el historial (RF01) no se muestran ni se piden a la API, y en la ventana de opiniones
  aparece «Inicia sesión para opinar» en lugar del formulario. Puntuar y comentar exigen sesión (lo comprueba el catálogo).
- **Esc. 7 — correo con código y consentimiento:** el registro crea la cuenta sin sesión; se envía un código de 6 dígitos
  (vence en 10 min, 5 intentos, reenvío cada 60 s y máx. 5 por hora) y solo al confirmarlo se inicia la sesión. Es
  obligatorio aceptar la política de privacidad (`/politica-de-privacidad`); se guarda la fecha y la versión. Las
  direcciones de Gmail se normalizan (puntos y `+etiqueta`) para no duplicar cuentas. **No** hay «Iniciar sesión con
  Google» (OAuth): «cuentas de Gmail» se interpretó como correos confirmados por código.
- **Esc. 8 — datos reales:** nombre y apellido obligatorios y validados (se rechazan «Test», «aaaa», dígitos, etc.).
  No se puede verificar que un nombre sea real; la titularidad del correo sí se comprueba con el código.

## Afluencia de visitantes (historial y predicción)

Sección «Afluencia de visitantes» (enlace «Afluencia» del menú, para usuarios con sesión): visitas por **día, mes y año** por lugar o para todo Honolulo, con KPIs, historial y pronóstico con intervalo de confianza del 95 %.

- **Modelo** (`services/catalog/app/visit_model.py`, solo biblioteca estándar): Holt-Winters multiplicativo con tendencia amortiguada; si hay menos de 24 meses de datos usa la estacionalidad regional del BCRP. El pronóstico diario combina perfil semanal, estacionalidad mensual, feriados peruanos y, opcionalmente, la probabilidad de lluvia del servicio de pronóstico (efecto **supuesto** de −30 % con lluvia segura). Se informa el error de validación (MAPE).
- **Datos**: tabla `place_visits` (migración `c8d2e5f1a4b6`). El administrador registra visitas desde la propia sección. Referencia regional: serie BCRP RD13362DM (arribos a hospedajes de Huánuco, 2015-2019); es contexto de estacionalidad, **no** un conteo de visitas a Honolulo.
- **Datos de demostración**: con `SEED_DEMO_VISITS=1` (`scripts/dev.py` lo activa) se generan 3 años de visitas ficticias, etiquetadas «Datos de demostración». Un registro real reemplaza al de demostración de ese día; «Quitar los datos de demostración» o `flask clear-demo-visits` los elimina. En un despliegue real déjalo en 0.

## Boletería (compra de boletos)

Sección «Compra tu boleto» de la página principal (enlace «Boletería» del menú). La entrada cuesta **S/ 5.00 por persona**; el visitante sin sesión ve el precio y una invitación a ingresar, y quien tiene sesión puede comprar.

- **Compra**: lugar, fecha de la visita (desde hoy hasta 90 días), personas (1 a 20) y medio de pago (Yape, Plin, tarjeta o efectivo en puerta). El total lo calcula siempre el servidor (`services/catalog/app/tickets.py`, `PRICE_CENTS`); el navegador no puede fijar el precio. Cada compra genera un código único `HN-XXXXXXXX`.
- **Mis boletos**: lista de las compras propias, con estado (válido, usado, anulado) y anulación mientras la fecha sea futura.
- **Puerta y ventas (administrador)**: validar el código el día de la visita (cada boleto se usa una sola vez) y ver ventas de hoy, últimos 30 días, próximos 7 días y por lugar.
- **Pago simulado**: no se cobra dinero ni se piden datos de tarjeta; se rotula «Pago simulado». Para cobrar de verdad hay que contratar una pasarela (p. ej. Niubiz o Izipay) e implementar `_charge` en `tickets.py`.
- **API** (BFF `services/web/app/tickets_api.py`): `GET /api/v1/tickets/config` (público), `POST /api/v1/tickets`, `GET /api/v1/tickets/mine`, `POST /api/v1/tickets/cancel`, `POST /api/v1/admin/tickets/validate` y `GET /api/v1/admin/tickets/summary` (administrador). Tabla `ticket_orders` (migración `e5a7b3c9d1f2`).

## Opiniones, moderación, políticas y seguridad

- **Opiniones y puntuación.** En cada cascada, el botón «Opiniones y puntuación» abre una ventana con el promedio,
  la distribución por estrellas, el formulario (1–5 estrellas + comentario opcional de hasta 1000 caracteres) y la lista.
  **Una opinión por persona y lugar** (se edita o se elimina, no se acumula); pública solo con «Nombre I.» (nunca el
  correo ni el apellido completo). No se permiten enlaces; se limpian caracteres de control y de dirección invisibles; el
  texto siempre se muestra escapado. *Se aplica a todas las cascadas del catálogo; «Marulla» no existe en él: el
  administrador puede crearla desde `/admin/lugares/nuevo`.*
- **Rol de administrador** (ya existía; ahora también modera): **fija** hasta 3 opiniones por lugar (aparecen primero) o
  las **elimina**, desde la propia ventana pública o desde `/admin/lugares/<lugar>` (sección «Opiniones»). Cada acción
  queda en el historial con quién la hizo, **sin conservar el texto eliminado**. Si el autor edita el texto de una
  opinión fijada, deja de estar fijada. Además sigue cambiando fotos y descripciones.
- **Políticas.** `/politica-de-privacidad` (reescrita: opiniones, correo, seguridad, moderación, retención y derechos
  ARCO) y `/politica-de-cookies` (tabla de las 4 cookies reales, todas esenciales; sin analítica ni publicidad), más un
  aviso informativo y descartable. La versión vigente es **2026-10-04** y se guarda con cada consentimiento. Siguen
  siendo textos base: **requieren revisión legal**; y `CONTACT_EMAIL` debe cambiarse por un correo real.
- **Seguridad.** Ninguna contraseña ni clave en el código (`scripts/check_secrets.py` lo vigila y corre con las pruebas);
  los servicios **no arrancan sin secretos fuertes**; la contraseña del usuario solo existe como hash con sal (nunca en
  código, registros ni correos); mínimo 10 caracteres, sin contraseñas comunes ni que contengan el nombre o el correo;
  el administrador se crea con una contraseña oculta que cumple la misma política; cabeceras `Content-Security-Policy`
  (marcos, `<base>`, formularios), `Permissions-Policy`, `COOP` y HSTS en HTTPS; `COOKIE_SECURE` activo por defecto en
  producción.
- **Límite de peticiones por IP** (en la web, que es la única puerta de entrada): 10 intentos de ingreso cada 5 min, 10
  registros cada 30 min, 15 intentos con el código cada 10 min, 5 reenvíos de código cada 10 min, 20 cambios de opiniones
  cada 10 min y 300 peticiones por minuto en total (los archivos estáticos y las fotos no cuentan). Responde `429` con
  `Retry-After` (página en español para el navegador y `problem+json` para la API). `X-Forwarded-For` **se ignora** salvo que
  se declare un proxy de confianza (`TRUSTED_PROXY_HOPS=1`), porque cualquiera podría falsificarlo. Es en memoria (la web
  usa un solo worker): con varios procesos haría falta un almacén compartido (la clase se cambia sin tocar las reglas).
- **Auditoría de seguridad** (`auth`): cada registro, confirmación de correo, ingreso correcto o fallido, bloqueo de cuenta,
  cierre de sesión, token de sesión reutilizado (posible robo) y cambio de rol queda con fecha, IP y solo una pista del
  correo (`a***@gmail.com`) más una huella con clave; nunca contraseñas ni códigos. Los administradores la ven en
  `/admin/seguridad` (filtro por tipo de evento) y en la terminal con `flask audit-list`; se conserva 180 días
  (`flask purge-audit`).
- **Dependencias:** `requirements-lock.txt` fija las versiones probadas (los Dockerfile instalan con `-c`), no hay paquetes
  declarados que no se usen (lo vigila una prueba), `.dockerignore` deja fuera secretos y datos locales de las imágenes y
  Dependabot propone las actualizaciones cada semana. `pip-audit` no encuentra vulnerabilidades conocidas.

## Mejoras de rendimiento y confiabilidad (noviembre–diciembre 2026)

Medido en el mismo equipo (Windows, i5-10300H de 4 núcleos), con la misma rampa y sin modificar ninguna prueba existente.
El detalle está en «Resistencia a abusos y pruebas de estrés» y en `test-process.md`.

| Aspecto | Antes | Ahora |
|---|---|---|
| Respuestas por segundo (lecturas) | ≈ 224 | **≈ 750** medido con k6 (× 3,3) |
| 200 conexiones a la vez | 1 650 errores | **0 errores**, p95 282 ms |
| 400 conexiones a la vez | 6 713 errores; la persona normal, 0 de 12 respuestas | **0 errores**; p95 entre 842 y 1 249 ms |
| Puertos ocupados en espera | 16 530 (el tope de Windows: todo fallaba) | **637** |
| Más de 512 conexiones en Windows | la web **se caía** (lo destapó k6) | deja de aceptar y las demás esperan: **no se cae** |
| CPU por cada 100 respuestas/s | web 0,74 núcleos · catalog 0,58 | web **0,25** · catalog **0,31**; con la caché, catalog solo atiende opiniones |
| Varios procesos de la web | imposible: todo vivía en la memoria de un proceso | en Docker, **2 procesos** con Redis compartido: **≈ 800 respuestas/s** |
| 800 conexiones a la vez (Docker, Linux) | — (en Windows, tope de ~500) | **0 errores**, p95 1 222 ms; con 600, p95 878 ms |
| Máximo de usuarios a la vez (Docker, 2 procesos) | errores desde 200 | p95 < 1 s hasta **~650–700**; **0 errores hasta 1 000**; con 2 000 **no se cae** |
| Integración continua | `qa` y `dependencias` en rojo desde el 27/10 | **4 de 4 en verde** |
| Vulnerabilidades conocidas | 44 avisos en `certifi` y Pillow | **0** (`pip-audit`) |
| Pruebas automáticas | 1 125 | **1 180** |

Qué lo hizo posible: `dev.py up --server waitress` (reutiliza conexiones), el tope de conexiones según `select()` en
Windows, la caché corta de lugares (`public_cache.py`), el estado compartido en Redis (`shared_state.py`), la CI que espera
el primer pronóstico y crea cuentas antes de revisarlas, y las dependencias actualizadas. Guía paso a paso para medirlo tú:
[`docs/Guia-pruebas-k6.docx`](docs/Guia-pruebas-k6.docx).

## Resistencia a abusos y pruebas de estrés

`scripts/stress.py` mide el sistema **local** (solo acepta `127.0.0.1`: no sirve para atacar servidores ajenos). Cada escenario
mide también a una persona normal que entra desde otra IP, porque lo importante no es solo si el sistema aguanta, sino si
**una persona abusadora perjudica a las demás**.

```bash
python scripts/dev.py up --no-rate-limit --server waitress   # capacidad real (sin el límite por IP)
python scripts/stress.py baseline                 # latencia en calma
python scripts/stress.py read-flood --concurrency 100 --duration 15
python scripts/stress.py ramp                     # sube de 10 a 400 conexiones para ver dónde se degrada
python scripts/stress.py login-flood              # intentos de ingreso en masa (cada uno calcula un hash scrypt)
python scripts/stress.py slow-connections         # cientos de conexiones lentas abiertas
python scripts/stress.py oversize                 # cuerpos, direcciones y cabeceras gigantes
python scripts/stress.py recovery                 # ¿vuelve a la normalidad?
# el límite por IP en acción (otra IP para la persona normal):  TRUSTED_PROXY_HOPS=1 python scripts/dev.py up
```

**Con k6** (`scripts/k6/rampa.js`): la misma rampa, con la misma persona normal, pero medida con
[k6](https://github.com/grafana/k6/releases), que no se instala con pip. `stress.py` es Python y, desde unas 100 conexiones,
gasta más CPU que la propia web; k6 gasta ~30 % de un núcleo y mide mejor el techo real. Solo acepta el sistema local.

```bash
k6 run scripts/k6/rampa.js                                   # tabla final con el mismo formato que stress.py
K6_WEB_DASHBOARD=true k6 run scripts/k6/rampa.js             # además, gráficos en vivo en http://127.0.0.1:5665
k6 run -e NIVELES=400,500,600,800 -e TIMEOUT=8s scripts/k6/rampa.js   # otros escalones; sin respuesta en 8 s = error
```

Mide con el equipo libre: con un juego u otro programa pesado abierto, la web se queda sin CPU y las cifras no valen.

**Capacidad: rampa de 10 a 400 conexiones** (Windows, i5-10300H de 4 núcleos, noviembre de 2026; la herramienta de carga corre
en el mismo equipo; cifras de referencia):

| Conexiones | Servidor de Flask | waitress | waitress + caché (`stress.py`) | waitress + caché (k6) |
|---|---|---|---|---|
| 10 | 196/s · p95 98 ms | 268/s · p95 92 ms | 550/s · p95 32 ms | 723/s · p95 34 ms |
| 100 | 224/s · p95 602 ms | 265/s · p95 473 ms | 556/s · p95 323 ms | 752/s · p95 226 ms |
| 200 | **1 650 errores** | 265/s · p95 1 014 ms | 542/s · p95 687 ms | 761/s · p95 282 ms |
| 400 | **6 713 errores**; la persona normal, 0 de 12 | 276/s · p95 2 028 ms | 534/s · p95 1 484 ms | 771/s · **p95 842 ms** |

Con waitress no hubo ningún error en ningún escalón (tampoco con 500 conexiones) y la persona normal recibió todas sus
respuestas. Con k6 y 400 conexiones el p95 quedó en 842 ms (meta: menos de 1 s), pero en otra corrida con el panel en vivo
de k6 abierto en el mismo equipo dio 1 249 ms: **a 400 conexiones el sistema está justo en el límite de la meta**, y sin
errores en ambos casos. Las pruebas de abuso dan lo mismo que antes, salvo los mensajes gigantes: waitress contesta `413` al
instante y cierra la conexión sin leer el cuerpo, así que el cliente de la prueba suele ver «conexión cerrada» en lugar del
código. El cuello de botella ahora es la web: un solo proceso de Python usa ≈ 1 núcleo (PostgreSQL, menos del 21 %).

**Más de 500 conexiones en Windows** (k6 con `NIVELES=400,500,600,800` y `TIMEOUT=8s`): la web atiende siempre unas 540–740
respuestas correctas por segundo y no se cae, pero choca con dos topes del sistema operativo. waitress vigila como mucho unas
508 conexiones por proceso (`select()`), y Windows deja en espera como mucho **200** conexiones que aún no se aceptaron
(medido: la 201 ya no entra). Por eso, 400 conexiones que llegan **todas a la vez** producen rechazos instantáneos (en la
rampa gradual, 0 errores), y desde 600 la persona normal se queda sin servicio. Pasar de ~500 exige Linux (Docker) con varios
procesos de la web o un proxy delante que absorba las conexiones (Caddy).

**Qué se corrigió para llegar ahí:**

1. **Conexiones que no se reutilizaban.** El servidor de desarrollo de Flask responde `Connection: close`: cada petición, tanto
   hacia la web como de la web hacia `catalog`, abría una conexión nueva y dejaba un puerto ocupado un par de minutos. Con
   200 conexiones se sumaban ~16 400, el tope de Windows, y todo fallaba. `--server waitress` las reutiliza: el máximo de
   conexiones en espera pasó de 16 530 a 637.
2. **El tope de `select()` en Windows.** waitress vigila las conexiones con `select()`, que en Windows admite 512 sockets. Con
   más, el proceso **se caía** («too many file descriptors in select()»); lo destapó k6. Ahora acepta hasta 510 y las demás
   esperan en la cola del sistema operativo (`scripts/serve_waitress.py`). En Linux y macOS usa `poll()`, sin ese tope.
3. **Caché corta de lugares** (`services/web/app/public_cache.py`). La lista y el detalle de lugares son iguales para todo el
   mundo; cada visita costaba una llamada a `catalog` y a su base, y `catalog` agotaba un núcleo. Ahora la web los guarda 5 s.
   Duplicó la capacidad. Las opiniones siguen sin caché.

Medido antes en Windows con el servidor de desarrollo de Flask (cifras de referencia: varían con la carga del equipo):

| Prueba | Resultado |
|---|---|
| Una persona, 100 conexiones a la vez, **con** el límite por IP | De 5 641 peticiones se atendieron 300 (el límite por minuto) y 5 341 recibieron `429`. La persona normal no se vio afectada y ningún servicio se cayó. |
| Lecturas **sin** límite, 50 conexiones | ≈ 215 peticiones/s sin errores; la persona normal pasa de ~30 ms a ~240 ms. |
| Lecturas sin límite, 100 o más conexiones | Aparecen errores: el servidor de desarrollo cierra la conexión tras cada respuesta y el equipo se queda sin puertos locales. Ningún servicio se cae y todo responde de nuevo a los pocos segundos. |
| Ingreso masivo **sin** límite, 30 conexiones | ≈ 40 intentos/s (cada uno calcula un hash scrypt): la persona normal pasa de ~30 ms a ~500 ms. Con el límite: 10 intentos cada 5 min por IP. |
| 300 conexiones lentas abiertas | La persona normal no se ve afectada, pero el servidor de desarrollo las tolera indefinidamente (ver abajo). |
| Cuerpo de 1, 7 y 40 MB, dirección de 100 000 caracteres, 500 cabeceras | Rechazados al instante (`413`, `414`, `431`). |
| Después de toda la carga | Todos los servicios responden; memoria 378 → 391 MB (sin fugas). |

**Qué se corrigió.** La web llamaba a los demás servicios con `requests.request(...)`, que abre una conexión nueva en cada
llamada y deja un puerto local ocupado durante minutos: a unos cientos de llamadas por segundo esos puertos se agotan y la web
deja de hablar con el resto aunque ninguno esté caído. Ahora usa una sesión compartida con *pool* de conexiones
(`honolulo_common/http_client.py`): sin cookies (no se mezclan entre personas), repite una vez las lecturas si el servidor cerró
la conexión justo antes y nunca repite escrituras. Comparado de forma directa contra un servidor que reutiliza conexiones, cada
llamada interna pasa de ≈ 5–6 ms a ≈ 3 ms y se abren 1–7 conexiones en lugar de 800–1 200. Además, el tiempo para conectar con
un servicio es de 3 s (`UPSTREAM_CONNECT_TIMEOUT_S`), aparte de los 12 s para esperar la respuesta: un servicio caído libera el
hilo enseguida.

**Qué no se pudo comprobar aquí y conviene resolver al publicar** (gunicorn no funciona en Windows, y en Docker solo se midió
la carga):

- **Conexiones lentas («slowloris»).** Con `gunicorn -w 1 --threads 8`, unas pocas conexiones que envían la petición a
  cuentagotas podrían dejar a la web sin hilos libres. Se resuelve con un proxy delante (nginx, Caddy o el de la plataforma)
  que corte las conexiones lentas (`client_header_timeout`, `client_body_timeout`), limite conexiones por IP (`limit_conn`),
  peticiones por segundo (`limit_req`) y el tamaño del cuerpo (`client_max_body_size`). Es la recomendación habitual y
  **no está probada aquí**.
- **Hilos de la web.** Cada petición que pasa por la web retiene un hilo mientras espera al servicio interno: con 8 hilos, un
  servicio lento puede ocuparlos todos hasta 12 s. Conviene subir `--threads` (la web casi solo espera) y vigilar los tiempos.
- **El límite por IP no frena un ataque distribuido** (muchas IP a la vez). Para eso hace falta protección en el borde (CDN
  o WAF). Con varios procesos ya se comparte en Redis (ver abajo).
- **Varios procesos de la web (Docker).** Un proceso de Python llega a ~750 respuestas/s. En Docker la web corre con
  `WEB_WORKERS` procesos (2 por defecto) y comparte en **Redis** el límite por IP, la caché de lugares y la renovación de
  sesión (`services/web/app/shared_state.py` y `redis_stores.py`); con varios procesos y sin almacén compartido se niega a
  arrancar. Probado con dos «procesos» que comparten un Redis en memoria (`tests/test_shared_state.py`) y medido en Docker
  con k6 dentro de la red del contenedor `web` (diciembre de 2026, mismo equipo):

  | Conexiones | Docker, 1 proceso | Docker, 2 procesos + Redis |
  |---|---|---|
  | 400 (rampa) | 480/s · p95 782 ms · 0 errores | 754/s · p95 662 ms · 0 errores |
  | 500 (todas a la vez) | 490/s · 349 errores (más de 8 s) | 790/s · p95 712 ms · 0 errores |
  | 600 (todas a la vez) | 562/s · 328 errores | 809/s · p95 878 ms · 0 errores |
  | 800 (todas a la vez) | 541/s · 335 errores; la persona normal, 0 de 1 | 818/s · p95 1 222 ms · 0 errores; la persona normal, 9 de 9 |

  El segundo proceso duplica la capacidad, y en Linux no existen los topes de Windows. Con 2 procesos la web usa ~2,3
  núcleos, `catalog` ~1 (el siguiente límite: las opiniones no tienen caché), PostgreSQL ~0,2 y Redis ~0,06. Cómo
  repetirlo: `docs/Guia-pruebas-k6.docx`.

  **Máximo actual** (Docker, 2 procesos + Redis, `TIMEOUT=8s`, escalones de `NIVELES=600,650,700,750,800` y
  `NIVELES=1000,1250,1500,1750,2000`; diciembre de 2026, mismo equipo):

  | Usuarios a la vez | Respuestas/s | p95 | Más de 8 s (errores) | Persona normal |
  |---|---|---|---|---|
  | 600 | 768 | 1 082 ms | 0 | 12 de 12 |
  | 650 | 840 | **927 ms** | 0 | 11 de 11 |
  | 700 | 841 | **999 ms** | 0 | 10 de 10 |
  | 750 | 787 | 1 468 ms | 0 | 9 de 9 |
  | 1 000 | 802 | 2 095 ms | **0** | 11 de 11 |
  | 1 250 | 865 | 6 038 ms | 266 (~3 %) | 11 de 11 |
  | 1 500 | 868 | 5 208 ms | 131 (~1,5 %) | 7 de 7 |
  | 2 000 | 775 | 4 064 ms | 42 (~0,5 %) | 4 de 4 |

  El techo es de **≈ 800–880 respuestas/s**, por CPU: la web usa ~2,2 núcleos (sus 2 procesos llenos), `catalog` ~1,
  PostgreSQL ~0,3, Redis ~0,1 y k6 hasta 1 núcleo en el mismo equipo. Con buena experiencia (p95 < 1 s) aguanta **~650–700
  usuarios a la vez**; sin errores, hasta **1 000** (p95 ~2 s). Desde 1 250 entre el 0,5 y el 3 % de las peticiones tardan
  más de 8 s (sobre todo al entrar cada tanda nueva), pero el sistema no se cae y la persona normal siempre recibió
  respuesta. Estos usuarios piden sin pausa; una persona real hace clic cada varios segundos, así que con pausas de 5–10 s el
  mismo techo alcanzaría para unas 4 000–8 000 personas navegando (estimación, no medida). Entre corridas el p95 varía:
  600 dio 878 ms en la anterior y 1 082 ms en esta.

## API

La web expone el contrato del spec en `/api/v1/…`; todo el módulo meteorológico exige sesión (RF01 → `401`).

| Método y ruta | Servicio | Spec |
|---|---|---|
| `GET /api/v1/weather/current` · `POST …/refresh` · `GET …/history` · `…/location` · `…/status` | weather (+forecast en `refresh`) | RF02–RF08 |
| `GET /api/v1/weather/forecast?date=` · `…/calendar?month=` | forecast | RF04, RF05, RF09 |
| `GET /api/v1/weather/evaluation/{forecast_id}` · `…/evaluation?date=` | forecast | RF10, RF11, RN06, RN07 |
| `GET·PUT /api/v1/weather/scoring-parameters` | forecast | RF11 (PUT solo `admin`) |
| `GET /api/v1/places[/{slug}]` · `GET /media/{clave}` | catalog (público; incluye `rating`; la web guarda los lugares 5 s) | Esc. 6 |
| `GET /api/v1/places/{slug}/reviews?limit=&offset=` | catalog (público, sin caché) | Opiniones |
| `GET·PUT·DELETE /api/v1/places/{slug}/reviews/mine` | catalog (sesión) | Mi opinión |
| `PUT /api/v1/reviews/{id}/pin` · `DELETE /api/v1/reviews/{id}` | catalog (solo `admin`) | Moderación |
| `POST /auth/register · verify-email · resend-code · login · refresh · logout`, `GET /auth/me` | auth (directo) | Esc. 7 y 8 |

Los contratos de `current`, `forecast` y `evaluation` conservan los campos del spec y solo añaden campos.
Errores en `application/problem+json`.

## Comportamiento que conviene conocer

- **Ubicación única** (RN01/RN02): Honolulo, con coordenadas configurables (`LOCATION_LAT/LON`). El valor por defecto
  es el de Tingo María (9°17′44″S 75°59′51″O): **debe reemplazarse por el del predio**.
- **Proveedor**: Open-Meteo (sin API key) tras `honolulo_common/openmeteo.py`. **Verifique sus términos comerciales**
  (el plan gratuito es para uso no comercial). Durante las pruebas devolvió un HTTP 503 real y el sistema respondió
  como exige el spec (RN08: último dato guardado marcado como anterior + mensaje estándar).
- **Calendario**: solo días con pronóstico guardado (el proveedor llega a ~16 días); el resto queda con «—» (RN03).
- **Evaluación** (RN06): se compara con la **serie horaria** del proveedor para esa hora, usando el último pronóstico
  emitido al menos 24 h antes (o el último previo a la hora); sin observación → «Pronóstico pendiente de evaluación.»
  Fórmula por defecto (parámetro del sistema, versionada): `score = 100·Σ(wᵢ·sᵢ)/Σ(wᵢ)` con pesos temperatura 0,25 ·
  lluvia 0,25 · humedad 0,15 · condición 0,15 · precipitación 0,10 · viento 0,10. Etiquetas: ≥ 90 «Muy buena precisión»
  · ≥ 75 «Buena» · ≥ 60 «Aceptable» · menor «Baja».
- **Caché de lugares.** La web guarda 5 s la lista y el detalle de lugares (`PUBLIC_CACHE_TTL_S`; con `0` se desactiva).
  Solo respuestas correctas y sin sesión; cualquier cambio hecho a través de la web (editar un lugar, publicar una opinión) la
  borra al instante, y lo que se cambie directamente en `catalog` se ve como mucho 5 s después. Además, el navegador puede
  mostrar el texto anterior hasta 30 s (`Cache-Control: public, max-age=30`). Las respuestas llevan `X-Cache: HIT` o `MISS`.
  Las opiniones nunca se guardan.

## Cómo extender el sistema (SOLID, en especial abierto/cerrado)

El código se organiza para **añadir variantes escribiendo código nuevo, no editando el que ya funciona**. Los puntos de
extensión (cada uno tiene pruebas que lo demuestran, `test_extensibility.py` y similares):

| Quiero añadir… | Cómo | Dónde |
|---|---|---|
| Otra forma de enviar correo (API de un proveedor, una cola…) | función con `@register_backend("nombre", external=...)` y `MAIL_BACKEND=nombre` | `services/auth/app/mailer.py` |
| Otra forma de conectar por SMTP | función con `@register_smtp_security("nombre")` | `services/auth/app/mailer.py` |
| Otro texto de correo | nueva función constructora | `services/auth/app/mail_templates.py` |
| Una regla de contraseña (p. ej. lista de claves filtradas) | función con `@password_rule` | `services/auth/app/passwords.py` |
| Una norma para los comentarios (p. ej. filtro de insultos) o un saneador | función con `@comment_rule` / `@comment_sanitizer` | `services/catalog/app/review_schemas.py` |
| Un comando de desarrollo | función con `@command("nombre", ...)` | `scripts/dev.py` |
| Otro servidor para `dev.py up` | función con `@web_server("nombre", module="paquete")` que devuelva la orden de arranque | `scripts/dev.py` |
| Otro almacén de la caché de lugares (p. ej. Redis, con varios procesos) | clase con `get_or_load(clave, cargar)` e `invalidate(prefijo)` | `services/web/app/public_cache.py` |
| Una acción en la ventana de opiniones | entrada en la tabla `ACTIONS` + botón con `data-action` | `services/web/app/static/js/reviews.js` |
| Una regla de límite de peticiones | `Rule` en `default_rules()` (o `limiter.add(Rule(...))`) | `services/web/app/ratelimit.py` |
| Otro almacén del límite (p. ej. Redis, con varios procesos) | clase con el método `hit(clave, límite, ventana)` | `services/web/app/ratelimit.py` |
| Otro almacén compartido entre procesos de la web (límite, caché y renovación de sesión) | función con `@shared_backend("esquema", shared=True)` y `SHARED_STORE_URL=esquema://…` | `services/web/app/shared_state.py` |
| Un tipo de evento de seguridad | miembro nuevo de `Event` y una llamada `audit.record(...)` | `services/auth/app/audit.py` |
| Un escenario de prueba de estrés | función con `@scenario("nombre", "ayuda")` | `scripts/stress.py` |
| Un patrón de secreto a vigilar | entrada en `RULES` | `scripts/check_secrets.py` |
| Otro proveedor del clima | clase que cumpla `WeatherProvider` + `@register_provider("nombre")`, y `WEATHER_PROVIDER=nombre` (con `WEATHER_PROVIDER_MODULES=mi.modulo` si no está incluido); `weather` y `forecast` no cambian | `libs/honolulo_common/honolulo_common/weather_provider.py` (interfaz y registro), `openmeteo.py` (ejemplo) |

Responsabilidad única: cada módulo tiene un motivo para cambiar (p. ej. en el catálogo, `service.py` = lugares y fotos,
`reviews.py` = opiniones sin depender de HTTP, `reviews_api.py` = rutas, `review_schemas.py` = validación del texto;
en la web, `reviews_api.py` y `admin_reviews.py` separados de la pasarela del clima y de la edición de lugares).

## Limitaciones conocidas y decisiones

- **«Observación real» = análisis horario del proveedor**, no una estación en el sitio.
- **JWT HS256 con secreto compartido** entre `auth`, `weather`, `forecast` y `catalog` (la web no lo conoce); el paso
  natural es RS256 + JWKS. Un access token dura 15 min (no se revoca al cerrar sesión; el refresh sí).
- **Scheduler en proceso**: `weather` y `forecast` corren con **un solo worker** para no duplicar consultas al proveedor.
- **Web con varios procesos solo con Redis:** el límite por IP, la caché de lugares y la renovación de tokens rotatorios se
  comparten en Redis (`SHARED_STORE_URL`); sin él la web corre en un proceso y los guarda en memoria (`dev.py`). Redis
  guarda 30 s los tokens recién renovados (con el SHA-256 del token como clave): debe quedar en la red interna y sin disco,
  como en `docker-compose.yml`. Si Redis se cae, la web sigue funcionando: el límite cuenta por proceso, la caché se omite y
  la renovación se coordina dentro de cada proceso.
- **Fotos en disco** (volumen `media`); la interfaz `storage.py` permite pasar a S3.
- **Tailwind por CDN** y fuentes de Google, como en el diseño; para producción conviene compilar y autoalojar.
- **Política de privacidad**: texto base que requiere revisión legal.
- **Límite por IP:** protege a la web de una persona abusadora (ver «Resistencia a abusos»), pero no de un ataque
  distribuido. En Docker se comparte entre los procesos de la web (Redis). El bloqueo de cuenta tras 5 fallos sigue activo.
- **Límite por IP y auditoría:** la IP que ve `auth` es la que le reenvía la web (`X-Client-IP`); si se publica detrás de un
  proxy hay que declararlo (`TRUSTED_PROXY_HOPS`) o todas las personas parecerán la misma IP. Los eventos de seguridad
  guardan la IP (dato personal): la política de privacidad lo dice y fija 180 días.
- **Dependencias:** el lock se generó con Python 3.11 y se comprobó que cada versión fijada tiene rueda para Python 3.12 en
  Linux (la imagen de Docker), pero las imágenes no se construyeron aquí. Para actualizar: `python scripts/freeze_lock.py`
  y correr las pruebas.
- **El envío real de correo se probó contra un servidor SMTP local de pruebas**, no contra Gmail (sin credenciales en el
  entorno de desarrollo): ejecuta `dev.py test-mail` con tu cuenta antes de depender de él. El envío es síncrono.
- Las personas que ya tenían cuenta aceptaron una versión anterior de la política; el sistema aún no les pide
  aceptar la nueva (la versión queda registrada por cuenta, por si se quiere exigir).
- Los comentarios se moderan **después** de publicarse (no hay cola previa) y no hay filtro de insultos: solo bloqueo
  de enlaces y la moderación del administrador. La cancelación de cuentas se atiende por correo (no hay botón).
- Fuera de alcance: reservas y contacto por WhatsApp del diseño, pagos, «Iniciar sesión con Google».

## Estructura

```
libs/honolulo_common/        errores, JWT, openmeteo, conditions, timeutil, testing
services/{auth,weather,forecast,catalog,web}/   app/ · migrations/ · tests/ · Dockerfile
qa/                          pruebas de QA de extremo a extremo + QA-REPORT.md
infra/postgres/init/         crea una base y un rol por servicio (Docker)
deploy/aws/                  Caddyfile, docker-compose.aws.yml y generar-env.sh (despliegue en un servidor EC2)
docs/despliegue-aws.md       guía paso a paso para desplegar en AWS
scripts/dev.py               entorno local sin Docker (+ setup-mail, test-mail, create-admin, set-role, set-password)
scripts/devenv.py            lee y genera .env.local (secretos aleatorios; fuera de git)
scripts/check_secrets.py     falla si hay contraseñas o claves escritas en el código
scripts/freeze_lock.py       regenera requirements-lock.txt (versiones exactas probadas)
scripts/stress.py            pruebas de estrés del sistema local (solo 127.0.0.1)
scripts/k6/rampa.js          la misma rampa de carga con k6 (más liviano; solo el sistema local)
scripts/serve_waitress.py    arranca un servicio con waitress (`dev.py up --server waitress`)
scripts/run_tests.py         revisión de secretos + todas las suites
```
