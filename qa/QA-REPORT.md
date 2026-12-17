# Informe de QA — Honolulo (Escenarios 6, 7 y 8 + opiniones, moderación, políticas y seguridad reforzada)

| | |
|---|---|
| **Fecha** | 2026-09-30 (base) · 2026-10-03 (segunda ronda: opiniones, moderación, políticas, seguridad) · 2026-12-01 (sexta ronda: rendimiento, capacidad e integración continua) · 2026-12-06 (máximo de usuarios y prueba por internet) |
| **Versión probada** | Sistema completo: `web`, `auth`, `weather`, `forecast`, `catalog` + PostgreSQL 16 (embebido) |
| **Entorno** | Windows 11, Python 3.11, Chromium (panel del navegador integrado), proveedor meteorológico **real** (Open-Meteo), correo en modo `file` y **SMTP real contra un servidor local de pruebas** |
| **Resultado** | **1 180 pruebas automatizadas en verde** (989 unitarias/integración + 191 de QA de extremo a extremo) y 33 defectos encontrados y corregidos (ninguno crítico; 6 de ellos en la sexta ronda) |
| **Veredicto** | Apto para pruebas de aceptación con el cliente. Pendientes antes de producción: ver §6. Quinta ronda (2026-10-17): 13 hallazgos **abiertos** (D28–D40), el más importante D28 (sesión perdida si `auth` falla al renovar); ver §4. Sexta ronda (2026-12-01): 6 defectos de rendimiento, capacidad e integración continua **corregidos** (D41–D46): de ≈ 224 a ≈ 800 respuestas/s y 0 errores con 800 conexiones a la vez en Docker. |

## 1. Estrategia

Pruebas **basadas en riesgo**, de caja negra sobre el sistema real (sin mocks) y de caja blanca en cada servicio:

| Nivel | Qué cubre | Dónde |
|---|---|---|
| Unitarias y de integración | Reglas de negocio (franjas, puntuación, disponibilidad, opiniones), validación, permisos, PostgreSQL real (no SQLite), SMTP local | `libs/*/tests`, `services/*/tests` — 934 pruebas |
| Aceptación (Gherkin del spec) | Escenarios 1–8 contra el sistema corriendo, con correo real de desarrollo y proveedor real | `qa/test_e2e_acceptance.py` — 28 |
| Seguridad | JWT manipulado, escalada de privilegios, CSRF, XSS/SQLi, subidas maliciosas, enumeración, cabeceras y cookies | `qa/test_security.py` — 49 |
| Resiliencia | Proveedor caído (puerto cerrado), servicios muertos, degradación de la UI | `qa/test_resilience.py` — 7 |
| Sesión | Renovación transparente, concurrencia de refrescos, varios dispositivos | `qa/test_session.py` — 6 |
| Integridad de datos | Restricciones de PostgreSQL ante datos inválidos | `qa/test_db_integrity.py` — 16 |
| Rendimiento (humo) | Latencia p50/p95 secuencial y con 10 usuarios concurrentes | `qa/test_performance.py` — 12 |
| Opiniones y moderación (nuevo) | Publicar/editar/eliminar, validación y abuso, permisos, fijar (límite 3, concurrencia), eliminar con auditoría, HTML escapado | `qa/test_reviews_e2e.py` — 23 |
| Entrega del correo (nuevo) | Servicio de cuentas real enviando por SMTP: el código llega al correo registrado, confirma la cuenta, fallos del servidor de correo | `qa/test_email_delivery.py` — 6 |
| Límite por IP y auditoría (nuevo) | Fuerza bruta de contraseñas, registros masivos y escrituras de la API bloqueados con `429`; otras IP no afectadas; `X-Forwarded-For` no falsificable; la IP real llega al registro de auditoría; solo administradores lo leen | `qa/test_rate_limit_and_audit.py` — 10 |
| Privacidad y secretos (nuevo) | La contraseña «canario» no aparece en registros, base ni correo; solo hash del código; políticas publicadas; cookies declaradas; cabeceras; ningún secreto expuesto | `qa/test_privacy_secrets.py` — 18 |
| Exploratoria en navegador | Flujos reales, teclado, móvil (375 px), XSS en interfaz, **axe-core** (WCAG 2.1 AA) | manual, evidencia en §4 |

## 2. Resultados

| Suite | Pruebas | Resultado |
|---|---:|---|
| Revisión de secretos en el código (`scripts/check_secrets.py`) | — | ✅ |
| `honolulo_common` (higiene del repositorio, secretos obligatorios, comandos de `dev.py`, registro de proveedores del clima, espera de PostgreSQL tras un cierre brusco, higiene de dependencias, arranque del PostgreSQL de pruebas, cliente HTTP entre servicios, herramienta de estrés, configuración del correo, entorno de desarrollo, archivos del despliegue en AWS, servidores de `dev.py` y waitress) | 192 | ✅ |
| `auth-service` (incluye la auditoría de seguridad, el aviso de cómo sale el código y el restablecimiento de contraseña) | 157 | ✅ |
| `weather-service` | 30 | ✅ |
| `forecast-service` | 88 | ✅ |
| `catalog-service` (incluye afluencia de visitantes, boletería y fotos iniciales) | 235 | ✅ |
| `web` (incluye el límite por IP, la pantalla de seguridad, las llamadas internas, el aviso del código, la afluencia, la boletería, el «ojito» de la contraseña, la caché de lugares y el estado compartido entre procesos) | 287 | ✅ |
| QA: aceptación / seguridad / resiliencia / sesión / integridad / rendimiento | 29 / 49 / 7 / 6 / 16 / 12 | ✅ |
| QA nuevo: opiniones y moderación / entrega de correo / privacidad y secretos | 23 / 6 / 18 | ✅ |

**Rendimiento medido** (servidor de desarrollo de Flask, una instancia): p95 secuencial entre 63 y 91 ms en clima actual, calendario, pronóstico del día, historial y lugares; con 10 usuarios concurrentes p95 ≤ 150 ms y **0 errores**. Página principal p95 30 ms.

**Capacidad (sexta ronda, rampa con k6):** en la PC con waitress y la caché de lugares, ≈ 750 respuestas/s y 0 errores hasta 400 conexiones (antes: ≈ 224 y errores desde 200). En Docker con 2 procesos de la web y Redis, ≈ 800 respuestas/s y **0 errores hasta 800 conexiones a la vez** (p95 878 ms con 600 y 1 222 ms con 800). **Máximo actual** (2026-12-06): p95 < 1 s hasta ~650–700 usuarios a la vez, 0 errores hasta 1 000 y, con 2 000, el sistema no se cae (entre el 0,5 y el 3 % de las peticiones tardan más de 8 s); techo ≈ 800–880 respuestas/s por CPU.

**Accesibilidad (axe-core, WCAG 2.0/2.1 A y AA):** 0 violaciones en la pantalla principal, registro, administración (lista y edición, ahora con la sección de opiniones), la **ventana de opiniones** y las **políticas** tras las correcciones. En móvil (375 px) no hay desbordamiento horizontal y la ventana cabe en la pantalla.

## 3. Trazabilidad con el spec

| Requisito | Verificación |
|---|---|
| RF01 sesión activa | `test_rf01…` (todas las rutas del módulo dan 401), Escenario 6 web, `test_session.py` |
| RF02 ubicación · RN01/RN02 | `test_rf02_location…` (datos y coordenadas), `qa/test_e2e_acceptance.py` |
| RF03 · Escenario 1 · RN04 | `test_scenario1_*` (todos los campos, `updated_at` con hora de Lima) |
| RF04 · RF05 · Escenario 2 | `test_scenario2_calendar_and_day_forecast`, `test_rf04_calendar_days_come_only_from_stored_forecasts` (RN03: sin datos inventados, febrero 2028 = 29 días) |
| RF06 · RF07 | frescura «Actualizado hace…», botón «Actualizar clima» con intervalo mínimo |
| RF08 | `test_rf08_history_records_have_the_required_fields` |
| RF09 · RN05 · RF10 · RF11 · RN06 · Escenarios 3 y 4 | pronósticos solo-inserción, evaluación bajo demanda, puntuación parametrizable; **evaluación real verificada**: pronóstico de las 14:00 (31,2 °C / 47 %) vs. observado (31,3 °C / 45 %) → **94,2 % «Muy buena precisión»** |
| RN07 | `test_scenario4_*`: «Pronóstico pendiente de evaluación.» y sin puntaje |
| RN08 · Escenario 5 | `test_resilience.py` (proveedor caído real): dato anterior marcado `stale` + mensaje exacto; sin dato → 503. **Además ocurrió de verdad:** Open-Meteo devolvió HTTP 503 durante las pruebas y el sistema respondió conforme al spec |
| Escenario 6 (administrador: descripciones y fotos) | `test_photos.py`, `test_places.py`, `test_admin.py`, `test_scenario6_*` (edición desde la interfaz real + subida de foto + el visitante la ve), permisos por rol, auditoría de cambios |
| Escenario 7 (correo con código + consentimiento) | `test_registration.py`, `test_scenario7_*`: código de 6 dígitos por correo, sin sesión hasta confirmar, 5 intentos máximo, vencimiento, reenvío limitado, consentimiento obligatorio y registrado con versión, alias de Gmail |
| Escenario 9 (visitante sin cuenta) | `test_visitors.py` (web, 20 pruebas) y `test_scenario9_*` (extremo a extremo): `/` pública sin el módulo del clima, opiniones legibles sin sesión, «mi opinión» y el clima responden 401, y el JavaScript no manda al visitante a `/ingresar` |
| Escenario 8 (nombre y apellido reales) | `test_scenario8_*`: obligatorios y con validación de plausibilidad (se rechazan «Test», «aaaa», dígitos, HTML…) |
| Opiniones y puntuación (visitantes) | `test_reviews.py` (78), `test_reviews_web.py`, `qa/test_reviews_e2e.py`: una por persona y lugar, 1–5 estrellas enteras, comentario opcional ≤ 1000 sin enlaces, nombre público «Nombre I.», sin datos personales en la salida, promedio y distribución |
| Rol de administrador: fijar y eliminar comentarios (además de cambiar imágenes) | permisos 401/403, fijar con tope de 3 por lugar (también con 8 peticiones simultáneas), orden, eliminar con auditoría **sin conservar el texto**, moderación desde la ventana pública y desde `/admin/lugares/<lugar>` |
| Código de confirmación al correo del usuario | `test_hardening.py` + `qa/test_email_delivery.py`: el mensaje llega por SMTP **autenticado** a la dirección registrada, el código confirma la cuenta, un código distinto por persona, errores del servidor de correo → 503 claro, el código y la clave SMTP no salen en respuestas ni registros |
| Contraseñas que solo conoce el usuario | hash con sal, nunca en registros/base/correo (prueba «canario» en vivo), política (mín. 10, no comunes, sin nombre/correo), `create-admin` con contraseña oculta y la misma política, escáner de secretos en el código, servicios que no arrancan sin secretos fuertes |
| Políticas de privacidad y de cookies | contenido verificado (opiniones, correo, seguridad, moderación, ARCO), tabla de las 4 cookies reales (y prueba de que no se emite ninguna otra), aviso descartable, enlaces en el pie y versión 2026-10-03 registrada |

## 4. Defectos encontrados

| ID | Sev. | Hallazgo | Cómo se detectó | Estado |
|---|:-:|---|---|---|
| **D1** | Media | `GET /api/v1/weather/evaluation/<id>` con un `id` que no cabe en `bigint` (p. ej. 40 dígitos) devolvía **HTTP 500** con la traza en el log. | Prueba de fuzzing de la suite de seguridad | ✅ Corregido (404) + regresión `test_out_of_range_forecast_ids_are_404_not_500` |
| **D2** | Baja | Al faltar el consentimiento, el registro mostraba solo ese error y ocultaba los demás (p. ej. «nombre no real»): el usuario los descubría de uno en uno. | Exploración en navegador | ✅ Corregido: todos los errores juntos |
| **D3** | Baja | Los avisos (p. ej. «¡Correo confirmado!») quedaban fijos sobre el contenido indefinidamente y sin botón de cierre. | Exploración en navegador | ✅ Corregido: se cierran solos (6 s; 12 s los errores) y con botón accesible |
| **D4** | Baja | `srcset` declaraba `1600w` aunque la foto almacenada era menor, y la base guardaba el tamaño del **original** y no el de la imagen servida. | Inspección en navegador | ✅ Corregido: se guardan y declaran las dimensiones reales (+ pruebas) |
| **D5** | Media (a11y) | Contraste insuficiente (WCAG 1.4.3, mínimo 4,5:1): texto del pie (`text-outline` sobre fondo beige) y celdas de otros meses del calendario (4,49:1). | axe-core | ✅ Corregido: color terciario del diseño; 0 violaciones |
| **D6** | Baja | En móvil, `/admin/lugares` ensanchaba toda la página (550 px en un viewport de 375) por textos `sr-only` posicionados de forma absoluta fuera del contenedor con scroll. | Medición del desbordamiento en 375 px | ✅ Corregido (`relative` en el contenedor) + regresión |
| **D7** | Media (operación) | `scripts/dev.py` dejaba **procesos huérfanos** (en Windows el lanzador del venv crea un hijo que `terminate()` no alcanza) que seguían sirviendo código antiguo y compartían el puerto sin avisar. | Un `readyz` sin `catalog` tras reiniciar | ✅ Corregido: verificación previa de puertos y cierre del árbol de procesos |
| **D8** | Baja (herramientas) | El PostgreSQL temporal de las pruebas podía quedar corrupto (se borran carpetas de `%TEMP%`) y las suites fallaban en bloque. | Falla masiva de la suite | ✅ Corregido: se recrea solo |

### Segunda ronda (2026-10-03)

| ID | Sev. | Hallazgo | Cómo se detectó | Estado |
|---|:-:|---|---|---|
| **D9** | Media (seguridad) | El archivo nuevo de secretos locales (`.env.local`) **no estaba en `.gitignore`**: un `git add .` habría subido las claves. | Prueba de higiene `test_local_secret_and_data_files_are_ignored_by_git`, antes de crear el archivo | ✅ Corregido |
| **D10** | Media (seguridad) | El escáner de secretos **ignoraba** `os.getenv("JWT_SECRET_KEY", "dev-secret-change-me")` porque tomaba «change-me» como marcador de posición: no habría detectado justo lo que se quería eliminar. | Su propia prueba unitaria | ✅ Corregido (marcadores anclados) |
| **D11** | Media (seguridad) | `create-admin` **no aplicaba la política de contraseñas** (ni el método de hash configurado) y pedía una contraseña aunque solo se promoviera una cuenta existente (sin efecto: engañoso). | Revisión de código | ✅ Corregido + 3 pruebas |
| **D12** | Media (robustez) | Si fallaba la carga de opiniones, la pantalla de edición de un lugar devolvía 503 entera. | Fallaron pruebas existentes al añadir la sección | ✅ Corregido: la edición no depende de las opiniones |
| **D13** | Baja (UX) | Tras cerrar la ventana de opiniones la página quedaba sin poder desplazarse si el evento `close` se retrasaba (bloqueo mediante una clase puesta por JavaScript). | Exploración en navegador | ✅ Corregido: regla CSS `html:has(dialog[open])` + regresión |
| **D14** | Media (a11y) | La tabla de cookies (región con scroll) no se podía enfocar con el teclado (axe: `scrollable-region-focusable`). | axe-core | ✅ Corregido (`role="region"`, `tabindex="0"`) + regresión |
| **D15** | Media (operación) | Tras un cierre brusco (apagón, ventana cerrada) PostgreSQL tarda más de 10 s en recuperarse y `dev.py up` fallaba con `TimeoutExpired`; había que repetir el comando a mano. | Ocurrió varias veces durante las pruebas; reproducido matando PostgreSQL de golpe | ✅ Corregido: `dev.py` espera la recuperación (hasta 3 min), explica qué pasa y continúa solo + 3 pruebas |
| **D16** | Baja (pruebas) | La contraseña aleatoria de QA podía contener un fragmento del correo de prueba (1 de cada 256 ejecuciones) y la nueva política la rechazaba: una prueba fallaba al azar. | Falla intermitente de `test_scenario7_gmail_aliases…` | ✅ Corregido: contraseña independiente del esquema de correos |
| **D17** | Baja (herramientas) | Una corrida de `run_tests.py` dejó 137 errores en la suite de `auth` (`AssertionError` en `pgserver`): el PostgreSQL desechable de las pruebas no terminó de arrancar porque la suite anterior aún lo apagaba, y `pgserver` guarda la instancia fallida en su caché y la devuelve a medias en los intentos siguientes. | Falla intermitente en una corrida completa (no se repitió en 3 corridas posteriores) | ✅ Corregido: reintentos que descartan la instancia a medias + 2 pruebas |
| **D18** | Media (honestidad de la interfaz) | Tras registrarse, la web decía «Te enviamos un código de confirmación por correo» aunque en modo archivo (sin SMTP configurado) el código no salía: quedaba en `.mail/` y la persona nunca lo recibía. | Se notó registrando a mano en desarrollo, no en las pruebas (todas simulaban el envío) | ✅ Corregido: `auth` informa en `delivery` si el correo sale a Internet; la web dice dónde quedó el código y cómo configurar el envío; en producción solo se informa `external` y no se revela nada + 13 pruebas |
| **D19** | Media (herramientas) | `setup-mail` aceptaba cualquier cadena de 8 caracteres o más como «contraseña de aplicación»: se guardó un valor que no tenía la forma de una contraseña de aplicación de Google (16 letras), casi seguro la contraseña normal. Gmail la rechaza (error 535) y además quedaba en texto plano en `.env.local`. | Ningún correo con código podía salir y `dev.py up` no avisaba de nada; se descubrió investigando que «no llegó el correo» | ✅ Corregido: `setup-mail` solo acepta 16 letras y nunca repite lo escrito; `dev.py up` avisa al arrancar si lo guardado no tiene esa forma + 18 pruebas |
| **D20** | Media (herramientas) | `python scripts/dev.py test-mail` terminaba con `KeyError: '_SQLA_BASE'`: el comando nunca había podido funcionar (solo envía un correo pero pedía la dirección de una base de datos que no levanta). Al fallar el envío mostraba además un traceback de Python en lugar del motivo. | La prueba de envío que se recomienda antes de usar el correo no se podía ejecutar | ✅ Corregido: no exige la base de datos, sale con el motivo claro y código de error, sin traceback + 4 pruebas |
| **D21** | Media (herramientas) | Lanzado con el Python del sistema (no el del proyecto), `dev.py up` fallaba con `No module named 'PIL'` a mitad de las migraciones. | El sistema no arrancaba desde una terminal normal, solo desde el entorno virtual | ✅ Corregido: `dev.py`, `run_tests.py` y `stress.py` se relanzan solos con el Python de `.venv` (el padre espera sin cortar el Ctrl+C para que el hijo apague PostgreSQL ordenadamente) + 8 pruebas |

Defectos adicionales atrapados por las propias pruebas antes de llegar a QA: los dígitos Unicode de ancho completo pasaban la validación del código (regex `\d`); la bomba de píxeles se rechazaba con un mensaje engañoso.

### Revisión de diseño (SOLID)

Tras la segunda ronda se revisó el código nuevo contra SOLID y se corrigió lo que no cumplía el principio
abierto/cerrado o de responsabilidad única, **sin cambiar el comportamiento** (todas las pruebas de antes siguen en verde):

| Hallazgo | Corrección | Prueba que lo demuestra |
|---|---|---|
| El envío de correo elegía el backend con una cadena `if/elif` por nombre | registro `@register_backend` (con `external`) y `@register_smtp_security`; `send` no cambia al añadir otro | `test_extensibility.py` (auth) |
| Un `SMTP_SECURITY` mal escrito (p. ej. `startls`) se trataba como texto plano | ahora es un error explícito | `test_a_misspelled_smtp_security_never_degrades_to_plain_text` |
| Las reglas de contraseña eran una función con pasos fijos | lista de reglas `@password_rule` | `test_a_new_password_rule_is_enforced…` |
| La validación del comentario mezclaba limpieza y reglas en una función | saneadores y reglas registrables (`review_schemas.py`) | `test_review_extensibility.py` |
| `service.py` y `api.py` del catálogo mezclaban lugares, fotos y opiniones | módulos `reviews.py`, `reviews_api.py`, `review_schemas.py`, `permissions.py`, `responses.py`, `text.py` | suites existentes |
| La lógica de opiniones dependía de `flask.g` | recibe quién actúa (`claims`) como parámetro | `test_the_review_domain_works_without_an_http_request` |
| La web mezclaba clima, opiniones y administración en `api.py` y `admin.py` | `reviews_api.py`, `admin_reviews.py`, `admin_common.py`, `relay.py`, `validators.py` | suites existentes |
| `weather` y `forecast` creaban directamente el cliente de Open-Meteo y guardaban su nombre fijo: cambiar de proveedor obligaba a editar ambos servicios | interfaz `WeatherProvider` + registro `@register_provider`, elección con `WEATHER_PROVIDER`; el nombre del proveedor lo da el propio cliente | `test_weather_provider.py`, `test_provider_wiring.py` |
| `dev.py` despachaba comandos con `if/elif` | tabla `@command` | `test_a_new_dev_command_needs_no_change_to_main` |
| El servidor SMTP de pruebas y el JS de la ventana de opiniones despachaban con cadenas de `if` | métodos `do_<VERBO>` y tabla `ACTIONS` | `test_dialog_buttons_dispatch_through_an_action_table` |

### Revisión de seguridad (lista de 15 puntos)

Se revisó cada punto contra el código real (9 estaban resueltos, 6 parciales) y se cerraron los parciales de bajo riesgo:

| Hallazgo | Corrección | Prueba |
|---|---|---|
| **S1 · Sin límite de peticiones por IP**: se podían probar contraseñas en muchas cuentas, crear cuentas en masa o disparar correos a direcciones ajenas | Límite por IP en la web (reglas ampliables, `429` + `Retry-After`, `X-Forwarded-For` solo con proxy de confianza) | `test_ratelimit.py` (19), `qa/test_rate_limit_and_audit.py` |
| **S2 · Sin auditoría de acceso** (inicios de sesión, fallos, bloqueos, cambios de rol) | Registro de eventos en `auth` + pantalla `/admin/seguridad`, 180 días de retención, política de privacidad actualizada (v2026-10-04) | `test_audit.py` (25), `test_admin_security.py` |
| **S3 · Entorno distinto al declarado**: el entorno de pruebas tenía `marshmallow 4.3.1` pero los requisitos piden `<4` (Docker instalaría la 3.26.2) | Entorno alineado; las pruebas pasan con las versiones declaradas (se comprobó también en un entorno aparte) | `test_dependencies.py` |
| **S4 · Dependencias sin fijar ni acotar** (instalaciones no reproducibles) | `requirements-lock.txt` (28 paquetes, con rueda para Python 3.12/Linux), cotas superiores, Dependabot | `test_dependencies.py` |
| **S5 · Paquetes declarados sin uso** (`marshmallow` en weather y forecast; `PyJWT`/`requests`/`tzdata` repetidos) | Eliminados; cada servicio se instaló solo con lo suyo y arranca | `test_every_declared_package_is_used…` |
| **S6 · Sin `.dockerignore`** | Creado: sin `.git`, `.env`, datos locales ni pruebas en las imágenes | `test_dockerignore…` |
| **S7 · `setuptools 65.5` con 4 avisos conocidos** (herramienta de instalación del entorno) | Actualizado; `pip-audit`: sin vulnerabilidades conocidas | — |

Pendiente (decisión de producto, no se hizo): verificación en dos pasos para administradores, recuperación de contraseña,
cabecera `script-src` estricta (requiere compilar Tailwind y alojar las fuentes) y reducir la vida del token de acceso.

### Pruebas de estrés y resistencia a abusos

Herramienta propia: `scripts/stress.py` (solo apunta a `127.0.0.1`; 9 pruebas, incluida la que comprueba que rechaza servidores
ajenos). Mide a la vez a una persona normal desde otra IP para saber si un abusador perjudica a los demás. Resultados completos en
el README («Resistencia a abusos y pruebas de estrés»).

| Hallazgo | Corrección | Prueba |
|---|---|---|
| **E1 · Cada llamada interna de la web abría una conexión TCP nueva** (`requests.request`): a ≥ 100 conexiones simultáneas el equipo agotó los puertos locales, la web y el catálogo dejaron de responder unos segundos y la persona normal quedó sin servicio (se recuperó sola; ningún proceso murió) | Sesión compartida con pool, sin cookies, con una repetición segura de lecturas (`honolulo_common/http_client.py`). Cada llamada pasa de ≈ 5–6 ms a ≈ 3 ms y de 800–1 200 conexiones a 1–7 en la misma comparación | `test_http_client.py` (8), `test_upstream_pooling.py` (4) |
| **E2 · Un servicio caído retenía el hilo de la web** hasta los 12 s de espera | Tiempo de conexión aparte y corto (`UPSTREAM_CONNECT_TIMEOUT_S`, 3 s) | `test_upstream_pooling.py` |
| **E3 · Documentación obsoleta**: el README aún decía «sin limitación de intentos por IP» | Corregido | — |

Comprobado sin hallazgos: con el límite por IP, una sola persona con 100 conexiones solo consigue 300 respuestas por minuto y el resto
recibe `429` sin afectar a nadie más; cuerpos de hasta 40 MB, direcciones de 100 000 caracteres y 500 cabeceras se rechazan al instante;
no hay fuga de memoria tras la carga; todo se recupera.

Abierto (no es un defecto del código, sino de cómo se publique): conexiones lentas («slowloris») y número de hilos de gunicorn
necesitan un proxy delante y no se pudieron probar (gunicorn no corre en Windows; Docker sin construir). El ingreso masivo es la
petición anónima más cara (≈ 40 por segundo, un hash scrypt cada una): el límite por IP la contiene, pero un ataque desde muchas IP
necesitaría protección en el borde.

### Tercera ronda (2026-10-13) — diagnóstico externo

Un diagnóstico del repositorio (revisión de código y ejecución de las suites con Python 3.12 sobre Linux) encontró lo siguiente. Todo
está corregido, con pruebas nuevas (+30 unitarias y de integración, +1 de extremo a extremo).

| ID | Sev. | Hallazgo | Estado |
|---|:-:|---|---|
| **D22** | Alta (funcional) | **Escenario 9 sin cumplir en la interfaz.** `/` exigía sesión y era la única pantalla con los lugares, las fotos y las opiniones: un visitante sin cuenta no podía verlos (el spec dice que sí, solo no puntuar ni comentar). Las pruebas cubrían la API pública, no la experiencia del visitante. | ✅ `/` es pública; sin sesión no se muestran ni se piden el clima, el pronóstico ni el historial; la ventana de opiniones muestra «Inicia sesión para opinar» |
| **D23** | Media (herramientas) | `create_test_database` y `dev.py` cortaban la URL de PostgreSQL por la última `/` y perdían el `?host=/ruta` del socket Unix que `pgserver` usa en Linux y macOS: 143 de 149 pruebas de `auth` fallaban por conexión, y `dev.py up` no habría funcionado. En Windows (TCP) no se notaba. | ✅ `with_database()` conserva la consulta; también en `dev.py` y en `qa/` |
| **D24** | Media (seguridad) | El compose publicaba el puerto 8000 en todas las interfaces. Con `TRUSTED_PROXY_HOPS=1` (detrás de Caddy), quien llegara directo al 8000 podía falsificar `X-Forwarded-For` y saltarse el límite por IP. Solo lo impedía una regla del Security Group. | ✅ Se publica en `127.0.0.1` por defecto (`WEB_BIND`); Caddy llega por la red interna de Docker |
| **D25** | Media (calidad) | Sin integración continua: las pruebas dependían de que alguien las ejecutara a mano. | ✅ `.github/workflows/tests.yml` |

Lo que cambió en las pruebas existentes: la de «sin sesión redirige a `/ingresar`» ahora comprueba la página pública, y las de cierre de
sesión y de sesión revocada comprueban que se cae a esa página pública con las cookies borradas.

### Cuarta ronda (2026-10-15) — primer uso real en el servidor de AWS

| ID | Sev. | Hallazgo | Estado |
|---|:-:|---|---|
| **D26** | Media (operación) | **No había forma de restablecer una contraseña.** Una administradora que la olvidaba quedaba fuera: ni «olvidé mi contraseña» ni un comando (`create-admin` sobre una cuenta existente solo cambia el rol), y la contraseña no se puede recuperar porque solo se guarda su hash. Apareció al operar el servidor real. | ✅ `flask set-password` (y `dev.py set-password`): pide la clave sin mostrarla, aplica la política del registro, desbloquea la cuenta, cierra sus sesiones abiertas y deja el evento `password_changed` en la auditoría. 8 pruebas en `services/auth/tests/test_set_password.py` |
| **D27** | Baja (usabilidad) | Quien probó el sitio en el móvil no podía ver lo que escribía en los campos de contraseña (registro e ingreso), lo que favorece errores al repetirla. | ✅ «Ojito» para mostrar u ocultar la contraseña: botón accesible (`aria-pressed`, teclado), se oculta al salir de la página, nunca se escribe la clave en el HTML y se oculta el ojo propio de Edge. Se comprobó en el navegador (escritorio y 375 px) y con 16 pruebas (`services/web/tests/test_password_toggle.py`, 4 de ellas ejecutan el script con Node). **La QA de extremo a extremo detectó una regresión de la primera versión:** el script se cargaba desde la plantilla base, así que todas las pantallas (también la de auditoría) pasaron a contener la palabra «password» y falló `test_the_audit_page_never_shows_full_emails_or_secrets`. Ahora el script se carga solo en las pantallas con campos de contraseña, y una prueba revisa las plantillas para que nadie olvide cargarlo en una nueva |

Observación del mismo despliegue: con 1 GB de memoria (`t3.micro`) el servidor se congelaba al construir las imágenes. La guía exige
`t3.small` como mínimo y recomienda 4 GB (`c7i-flex.large` o `t3.medium`) si se construye en el propio servidor.

### Quinta ronda (2026-10-17) — revisión de QA de las suites de resiliencia, sesión, rendimiento y la herramienta de estrés

Alcance: `qa/test_resilience.py` (7), `qa/test_session.py` (6), `qa/test_performance.py` (12), `scripts/stress.py` y sus 9 pruebas
(`libs/honolulo_common/tests/test_stress_tool.py`). Se revisó el código de las pruebas, se ejecutaron contra el sistema en marcha
(`dev.py up --mail file --no-rate-limit`) y se hicieron sondeos adicionales para comprobar cada sospecha antes de anotarla.

**Resultado de la ejecución:** las 25 pruebas pasan (13 de resiliencia y sesión en 62 s; 12 de rendimiento en 14 s) y los conteos de la
tabla de `test-process.md` (7 y 6; 12 + herramienta propia) son exactos. Los hallazgos no son pruebas que fallen, sino **un defecto del
producto que las pruebas no detectan** y **debilidades de las propias pruebas** (cobertura, higiene y umbrales). Todo queda **abierto**.

| ID | Sev. | Hallazgo | Cómo se detectó | Estado |
|---|:-:|---|---|---|
| **D28** | Media (fiabilidad) | **Un fallo pasajero del servicio de cuentas cierra la sesión de todos.** Al renovar el token, `upstream.py:68-69` trata **cualquier** respuesta distinta de 200 como «token revocado»: la web borra `hn_access` y `hn_refresh` y responde 401. Con `auth` respondiendo 500, 502, 503 o 429 (reinicio del servicio, proxy que devuelve 502, límite de peticiones) quien tenga el access vencido pierde la sesión **aunque su refresh siguiera siendo válido**. Con `auth` totalmente caído (conexión rechazada) sí se porta bien: 503 y cookies intactas. | Web real en el puerto 8011 con `AUTH_SERVICE_URL` apuntando a un servidor falso y una cookie `hn_refresh` real: 503/500/502/429 → HTTP 401 y cookies borradas (igual que el control con 401); conexión rechazada → 503 sin borrar nada; el refresh real seguía válido (200) | ⬜ Abierto. Propuesta: solo `401`/`403` revocan; el resto (5xx, 429, tiempo agotado) lanza `UpstreamUnavailable("auth")` y conserva las cookies. Prueba de regresión en `test_resilience.py` (web alternativa + `auth` que responde 503) y unitaria en `services/web/tests` (hoy solo existe el caso 401, `test_pages.py:90`) |
| **D29** | Media (pruebas) | **Las pruebas no limpian lo que crean.** `_new_database` (`test_resilience.py:32-39`) crea una base por ejecución y nunca la borra; los usuarios de QA tampoco se eliminan. En el PostgreSQL de desarrollo hay 16 bases `weather_qa_empty_*`, 54 `auth_qa_mail_*`, 13 `auth_qa_mailfail_*`, 13 `auth_qa_mailnone_*`, **269 de 305 usuarios** de `auth_db` son `qa.*` y 308 archivos en `.mail/`. | Consulta a `pg_database`, a `users` y al directorio `.mail/` tras ejecutar las suites | ⬜ Abierto. Propuesta: finalizador con `DROP DATABASE … WITH (FORCE)`; fixture que desactive (como ya hace `admin_creds`) o borre las cuentas `qa.*`; comando `dev.py clean-qa` para limpiar lo acumulado |
| **D30** | Media (pruebas) | **La suite de rendimiento exige `--no-rate-limit` pero no lo comprueba.** Con el límite por IP por defecto (`global`: 300 peticiones por minuto, `ratelimit.py:127`; registro: 10 cada 30 min) fallan **5 de 12** (2 fallos y 3 errores) con mensajes que no explican la causa: `/ingresar no trae token CSRF` y `{200, 429}`. | Suite ejecutada contra una web alternativa con `RATE_LIMIT_ENABLED=1` | ⬜ Abierto. Propuesta: en `conftest.py` detectar el 429 (o leer una cabecera/estado del límite) y hacer `pytest.skip`/`pytest.exit` con «arranque con `--no-rate-limit`» |
| **D31** | Media (pruebas) | **Los umbrales no respaldan lo que se documenta.** `test-process.md:78-79` y el §2 afirman «p95 secuencial 63–91 ms» y «p95 ≤ 150 ms con 10 concurrentes». La prueba con concurrencia solo falla por encima de `5 × límite` (2–4 s, `test_performance.py:62`): una degradación de 25 veces seguiría en verde. Las cifras actuales tampoco coinciden: calendario del mes 128–157 ms secuencial y **479–565 ms** con 10 concurrentes; pronóstico 164–231 ms; lugares 121–175 ms. | Dos corridas completas de `test_performance.py` en el mismo equipo | ⬜ Abierto. Propuesta: calibrar los límites con margen razonable sobre la medición real (p. ej. 2× el p95 medido), guardar la línea base en un archivo y actualizar las cifras de la documentación con fecha y equipo. El calendario es el punto caliente |
| **D32** | Media (cobertura) | **Resiliencia y sesión solo prueban el fallo «fácil».** (a) El proveedor se simula siempre con un **puerto cerrado** (rechazo instantáneo): `WEATHER_PROVIDER_TIMEOUT_S="2"` se configura pero **nunca se ejercita**; faltan proveedor colgado, 5xx (Open-Meteo devolvió 503 de verdad durante la QA) y JSON mal formado. (b) No hay prueba de **recuperación** (el proveedor vuelve y desaparece la marca `stale`). (c) No hay prueba de que `auth` falle **durante la renovación** de la sesión (origen de D28). (d) Nada con la base de datos caída ni con `/readyz`. (e) La redirección `next` solo prueba `//evil.com`; la sesión expirada se simula **borrando la cookie** del cliente, no con un token vencido o corrupto. | Revisión de las 13 pruebas y sondeos manuales: cookies corruptas (`basura`, firma alterada, 8 KB) → 200/401, nunca 500; `next` con `/\evil.com`, `https://evil.com`, `///evil.com`, `javascript:` → `/`; `/%2fevil.com` se queda en la misma web (no es redirección abierta). El producto aguanta esos casos, pero no están en la suite | ⬜ Abierto. Propuesta: añadir las pruebas (proveedor lento, 5xx, JSON inválido, recuperación, `auth` 503 al renovar, token vencido y corrupto, batería de `next`) |
| **D33** | Baja (pruebas) | **`Proc` da por bueno un arranque sin comprobar nada.** Usa puertos fijos (5012, 5013, 8001) y solo espera un `200` en `/healthz`: no verifica que el puerto estuviera libre ni que **su propio proceso** siga vivo. En Windows dos procesos pueden compartir un puerto (`SO_REUSEADDR`), así que la petición de la prueba puede llegar a un proceso viejo con otra configuración (la misma causa de D7). La salida de errores va a `DEVNULL`, por lo que un arranque fallido no deja pista, y en Linux `terminate()` no espera a que el puerto se libere. | Con un servidor ocupando el 8001, `Proc("web", 8001, …)` devolvió sin error y el proceso nuevo siguió vivo | ⬜ Abierto. Propuesta: puerto libre elegido por el sistema, comprobar `self.p.poll()` en cada ciclo de espera, guardar `stderr` en un archivo y `wait()` al detener |
| **D34** | Baja (pruebas) | **No son herméticas.** Tres pruebas de resiliencia necesitan datos reales ya guardados en `weather_db`/`forecast_db` (la primera llama antes al servicio vivo para «asegurar» el dato) y escriben contra la base de desarrollo compartida; si Open-Meteo no responde en el primer acceso, fallan por una causa ajena a lo que prueban. La del calendario solo exige `any(d["available"])`, sin comprobar que sea lo almacenado. `test_performance` depende igualmente del clima real. | Lectura del código (`test_resilience.py:98-142`) | ⬜ Abierto. Propuesta: sembrar los datos que necesita cada prueba en su propia base temporal y afirmar el contenido, no solo que exista |
| **D35** | Media (estrés) | **`stress.py ramp` usa `50` como valor mágico** (`stress.py:264`: `settings.concurrency != 50`). Con la concurrencia por defecto (50) y también con `--concurrency 50` explícito recorre escalones hasta **400 conexiones**, mientras que `--concurrency 60` se detiene en 50 y `--concurrency 100` en 100: el comportamiento no es monótono y no se puede pedir «hasta 50». | Reproducida la condición del bucle: 10→[10], 25→[10,25], **50→[10…400]**, 60→[10,25,50], 100→[10…100] | ⬜ Abierto. Propuesta: `--concurrency` con valor por defecto `None` y un `--max-level` propio para la rampa |
| **D36** | Media (estrés) | **La herramienta de estrés nunca falla.** Todos los escenarios imprimen un veredicto (✅/⚠️/❌) pero terminan con código 0, así que no sirve como criterio de aceptación ni de integración continua. `oversize` no compara contra un resultado esperado (413/414/431) y su caso «7 MB (límite 6 MB)» **no prueba el límite de 6 MB** (`config.py:44`): ya el cuerpo de **1 MB** se rechaza con 413 en `/ingresar`, de modo que lo que corta es, con toda probabilidad, otro límite del formulario y el de 6 MB solo se alcanzaría con subidas de fotos (requiere administrador). | `stress.py baseline` y `oversize` contra el sistema: todo 413/414/431 en menos de 60 ms y código de salida 0 | ⬜ Abierto. Propuesta: código de salida ≠ 0 ante ❌ o resultado inesperado, estado esperado por caso, y un caso de subida de foto de 7 MB con sesión de administrador |
| **D37** | Baja (estrés) | **El «usuario normal» es demasiado liviano.** La sonda solo pide `/politica-de-cookies` y `/api/v1/places` (este último con caché pública de 30 s), por lo que el veredicto «✅ NO se ve afectado» es optimista: ni se inunda ni se sondea el endpoint más caro (calendario del mes, el que más sube con concurrencia) ni un ingreso real (scrypt ≈ 130 ms). Además la inundación de ingreso usa correos inexistentes, que nunca llegan al bloqueo de cuenta. | Lectura de `PROBE_PATHS`, `read_paths` y `login_flood` + mediciones de D31 | ⬜ Abierto. Propuesta: sonda autenticada que pida clima y calendario, y una variante de `read-flood` con la sesión de un usuario |
| **D38** | Baja (documentación) | **Contradicciones y cifras viejas.** §4 «Abierto» dice que las conexiones lentas (*slowloris*) «no se pudieron probar», pero §6.5 y la fila de `test-process.md` afirman que se probaron 300 y que se cubren «conexiones masivas y lentas». La tabla del §1/§2 omite `test_tickets_e2e.py` (5) y `test_visits_e2e.py` (10) y cuenta 28 de aceptación (hay 29); el §7 dice «796» unitarias y «175» de QA cuando el total correcto es **934 + 191** (comprobado con `pytest --collect-only`). | Comparación de los textos con la recolección real de pruebas | ⬜ Abierto. Propuesta: unificar la redacción (se probaron contra el servidor de desarrollo; **no** contra gunicorn ni con un proxy) y regenerar los conteos |
| **D39** | Baja (pruebas) | **Descuidos menores.** `in (200,)` con una sola opción (`test_session.py:55`, `test_resilience.py:101`); `import re` sin usar (`test_resilience.py:152` y `:176`); parámetro `member` sin usar en `test_web_places_degrade_gracefully…`; «lugares (público)» se mide con la sesión de un usuario, no como visitante; `test_main_page_and_static_assets_load_fast` promete «recursos estáticos» pero solo mide el tamaño de `app.js`; `127.0.0.1` y los puertos 5001/5002 están escritos a mano (`test_session.py:44` y `:92`, `test_resilience.py:100`) aunque `conftest.py` define `QA_BASE_URL`/`QA_AUTH_URL`; y los percentiles se calculan distinto en `test_performance.py` (`round(q·(n−1))`) y en `stress.py` (`int(q·n)`), por lo que las cifras no son comparables. | Lectura del código | ⬜ Abierto |
| **D40** | Baja (seguridad / diseño) | **El bloqueo de cuenta revela si el correo existe.** Tras 5 contraseñas incorrectas, la 6.ª responde `429 ACCOUNT_LOCKED` (`Retry-After: 899`) solo si la cuenta existe; un correo inexistente responde siempre `401`. Contradice la frase del §5 «`login` … no filtran información» y permite a un tercero bloquear la cuenta de otra persona durante ~15 min. (No hay filtración por tiempo: ≈ 130 ms en ambos casos, porque se calcula un hash tanto si la cuenta existe como si no.) | Siete intentos seguidos sobre una cuenta real y sobre una inexistente | ⬜ Abierto. Decisión de producto: aceptar el riesgo (como el registro, que ya revela el correo) y documentarlo, o bloquear por par cuenta + IP / responder igual en ambos casos |

**Comprobado sin hallazgos:** conteos de las tablas (7, 6, 12 y las 9 pruebas de la herramienta); las 25 pruebas en verde; cookies corruptas
o manipuladas sin errores 500; redirección `next` segura; sin diferencia de tiempos en el ingreso; cuerpos de hasta 40 MB, direcciones de
100 000 caracteres y 500 cabeceras rechazados en menos de 60 ms; `SameSite=Lax` cubierto en `test_security.py:186`.

**Rastro de esta revisión:** los sondeos crearon 3 cuentas `qa-probe.*` y la ejecución de `test_resilience.py` una base `weather_qa_empty_*` más,
que quedan dentro de lo descrito en D29.

### Sexta ronda (2026-11-30 a 2026-12-01) — rendimiento, capacidad e integración continua

Alcance: la rampa de estrés (10 → 400 conexiones y luego 400 → 800) medida con `scripts/stress.py` y con k6
(`scripts/k6/rampa.js`) mientras se registraba el CPU de cada proceso y las conexiones TCP; la integración continua de GitHub;
y el sistema en Docker. Regla de la ronda: **ninguna prueba existente se modificó para que pasara**; cada corrección lleva su
prueba nueva y, cuando se pudo, se comprobó que esa prueba falla sin la corrección.

| ID | Sev. | Hallazgo | Cómo se detectó | Estado |
|---|:-:|---|---|---|
| **D41** | Alta (rendimiento) | **El servidor de desarrollo cerraba cada conexión** (`Connection: close`). Cada petición, hacia la web y de la web hacia `catalog`, dejaba un puerto ocupado; con 200 conexiones se sumaban ~16 400, el tope de Windows: 1 650 errores, y con 400 la persona normal no recibía ninguna respuesta (`catalog: down` en `/readyz`). | Medición de la rampa: casi una conexión en espera por petición | ✅ `dev.py up --server waitress` (`scripts/serve_waitress.py`): reutiliza conexiones; 637 en espera en vez de 16 530 y 0 errores + 11 pruebas |
| **D42** | Alta (disponibilidad) | **waitress se caía con más de 512 conexiones en Windows** («too many file descriptors in select()»): el límite de conexiones estaba en 1 000, por encima de lo que `select()` vigila. | k6 a 400 usuarios más las conexiones del escalón anterior | ✅ Límite de 510 en Windows (las demás esperan en cola) y `poll()` en Linux/macOS + prueba que abre 532 conexiones (falla con el valor anterior) |
| **D43** | Media (rendimiento) | **`catalog` agotaba un núcleo** sirviendo la lista y el detalle de lugares, iguales para todo el mundo. | CPU por proceso durante la rampa | ✅ Caché de 5 s en la web (`public_cache.py`), borrada por cualquier escritura vía la web; las opiniones siguen sin caché. Capacidad × 2 + 18 pruebas |
| **D44** | Media (escalabilidad) | **La web no podía correr en varios procesos:** el límite por IP, la caché y la coordinación de la renovación de sesión vivían en memoria (con 2 procesos: el doble de cupo para quien abusa, datos viejos y sesiones cerradas al azar). | Revisión del diseño para pasar de ~750 respuestas/s | ✅ Estado compartido en Redis (`shared_state.py`, `redis_stores.py`); con varios procesos sin almacén compartido se niega a arrancar; si Redis cae, cada pieza sigue de forma segura + 23 pruebas. Medido en Docker: 800 conexiones, 0 errores |
| **D45** | Media (integración continua) | **La CI de `main` estaba en rojo desde el 27/10:** 44 vulnerabilidades conocidas en `certifi` y Pillow; 3 pruebas de QA fallaban porque en el runner la base empieza vacía (sin pronóstico todavía y sin cuentas); y los registros de `.logs/` no se subían al fallar (carpeta oculta). | Registros de GitHub Actions y reproducción local con la base vacía | ✅ Dependencias actualizadas (`pip-audit`: 0); la CI espera el primer pronóstico y corre primero las pruebas que registran cuentas; `include-hidden-files`. CI 4/4 en verde |
| **D46** | Baja (medición) | **`stress.py` subestimaba la capacidad:** desde ~100 conexiones gastaba más CPU (110–154 %) que la propia web, en el mismo equipo. | CPU de la herramienta durante la rampa | ✅ Rampa equivalente con k6 (~30 % de CPU), escalones y tiempo de espera configurables, y guía `docs/Guia-pruebas-k6.docx` |

**Límites del sistema operativo (no son defectos):** en Windows, waitress vigila como mucho ~508 conexiones por proceso y Windows
deja en espera como mucho 200 conexiones sin aceptar (medido); por eso más de ~500 conexiones solo se sostienen en Linux (Docker).
Con un juego abierto (GTA V) el equipo se quedó sin CPU y la medición dio miles de rechazos falsos: se descartó y se repitió.

**Relación con los hallazgos abiertos de la quinta ronda:** D36 queda mitigado para la capacidad (k6 termina con error si un
escalón no cumple p95 < 1 s o < 1 % de errores), pero `stress.py` sigue terminando siempre con código 0. D28, D35 y D37 siguen
abiertos: la renovación compartida en Redis conserva el comportamiento de D28 (cualquier respuesta distinta de 200 cierra la
sesión).

**Máximo actual y prueba por internet (2026-12-06, sin defectos nuevos):** en Docker con 2 procesos y Redis se subió de 600 a
2 000 usuarios a la vez con k6 (`TIMEOUT=8s`). Con 650 y 700 el p95 quedó en 927 y 999 ms; con 1 000, 2 095 ms y 0 errores;
con 1 250, 1 500 y 2 000, entre 266 y 42 peticiones (3 % a 0,5 %) tardaron más de 8 s, sin caídas, y la persona normal recibió
todas sus respuestas. El límite es el CPU (web ~2,2 núcleos, `catalog` ~1). Después se publicó la web con un túnel de
Cloudflare: visitantes de afuera cargaron portada, lugares y fotos sin errores, y con `TRUSTED_PROXY_HOPS=1` el registro
guardó la IP real de cada uno. Docker Desktop no arrancó una vez por un archivo de socket que quedó de la sesión anterior;
al cerrarlo y abrirlo de nuevo arrancó bien (problema del entorno, no del sistema).

## 5. Observaciones (no son defectos) y riesgos aceptados

- **Caché pública de 30 s** en `/api/v1/places`: tras editar, un visitante puede ver el texto anterior hasta 30 s (la foto usa claves inmutables, sin este efecto).
- **El registro revela si un correo ya existe** (`409 EMAIL_TAKEN`). Se prefirió la claridad para el usuario; `login` y `reenviar código` no filtran información.
- **Un access token sigue válido hasta 15 min tras cerrar sesión** (JWT sin estado); el *refresh* sí se revoca de inmediato.
- Cabecera `Server: Werkzeug/…` visible: solo en el servidor de desarrollo; en producción usa gunicorn tras un proxy.
- Varias cuentas pueden iniciar sesión a la vez; cerrar una no cierra las demás (verificado).
- **La suite de QA abre unas 2 400 conexiones por ejecución** y en Windows quedan en `TIME_WAIT` unos 2 minutos: dos ejecuciones seguidas pueden agotar los puertos locales (`WinError 10048`) y hacer fallar una prueba al azar (pasa sola). Esperar ~2 min entre corridas completas.
- **Las pruebas de latencia con concurrencia dependen de que el equipo esté libre.** Con menos de 1 GB de memoria libre (juego, Discord y navegador abiertos) la QA tardó 8 minutos en vez de 3 y `test_latency_under_concurrency_has_no_errors[calendario del mes]` midió p95 = 4,6 s frente al límite de 4 s; al repetirla con el equipo despejado pasó. No indica un problema del código, pero conviene cerrar otros programas antes de correr `qa/test_performance.py`.
- **Las opiniones se moderan después de publicarse** (no hay cola previa) y solo se bloquean los enlaces: no hay filtro de insultos.
- **La cuenta administradora local tiene una contraseña más corta que el mínimo actual (10 caracteres)**: su dueña la fijó directamente en la base de desarrollo, fuera de los flujos que aplican la política (registro y `create-admin`). La política no es retroactiva. Antes de publicar el sistema hay que cambiarla por una que la cumpla. La cuenta de ejemplo que usaba una clave aún más corta ya se eliminó.
- Quien ya tenía cuenta aceptó la política anterior; no se le pide aceptar la nueva (queda la versión registrada por cuenta).

## 6. Lo que NO se probó (y conviene antes de producción)

1. **Entrega real de correo a Gmail**: se probó de punta a punta contra un servidor SMTP local (autenticación, destinatario correcto, fallos), pero **no** contra Gmail ni en bandejas reales (no hay credenciales en el entorno). Usar `python scripts/dev.py setup-mail` y `test-mail` con la cuenta real; revisar también la carpeta de spam.
2. **«Loguear con cuentas de Gmail»** se implementó como correo (Gmail o cualquier otro) confirmado con código. **No** hay «Iniciar sesión con Google» (OAuth); requiere credenciales de Google Cloud.
3. **Despliegue con Caddy**: las imágenes de Docker se construyeron y los 7 contenedores (con Redis) quedaron sanos en Docker Desktop (sexta ronda), pero el despliegue de `deploy/aws/` con Caddy delante no se volvió a ejecutar ni a medir en esta ronda. La protección contra conexiones lentas en producción depende de Caddy.
4. **Navegadores y dispositivos**: solo Chromium; sin lectores de pantalla reales ni dispositivos físicos.
5. **Carga**: se midió con `scripts/stress.py` y k6 en Windows (servidor de Flask y waitress, hasta 800 conexiones, ingreso masivo, conexiones lentas, cuerpos gigantes) y en Docker con gunicorn (1 y 2 procesos + Redis, hasta 2 000 usuarios a la vez). Falta: pruebas de larga duración (soak), medir desde otro equipo (la herramienta comparte CPU con el sistema) y medir con Caddy delante. Las cifras son de referencia y varían con la carga del equipo.
6. **Políticas de privacidad y de cookies**: son textos base; requieren revisión legal (Ley N.° 29733) y un correo de contacto real (`CONTACT_EMAIL`).
7. **Datos de fotos reales**: las cascadas del diseño muestran un marcador hasta que el administrador suba fotos.
8. Sin herramientas externas de pentesting (ZAP/Burp); la batería de seguridad es manual/automatizada propia.

## 7. Cómo reproducirlo

```bash
python scripts/dev.py up --mail file --no-rate-limit   # sistema completo (otra terminal); la QA lee los códigos de .mail/
python scripts/run_tests.py                    # revisión de secretos + 989 pruebas unitarias y de integración
cd qa && python -m pytest -q                   # 175 pruebas de QA de extremo a extremo
```

Las pruebas de administración crean una **cuenta administradora temporal** (registro + código del correo + promoción en la base) y la desactivan al terminar; si prefieres una existente, define `QA_ADMIN_EMAIL` y `QA_ADMIN_PASSWORD`. Las pruebas de opiniones crean datos reales en la base de desarrollo y los eliminan al terminar.
