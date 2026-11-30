"""Arranca UN servicio con waitress: el servidor de producción que sí funciona en Windows.

Lo usa ``python scripts/dev.py up --server waitress``. El servidor de desarrollo de Flask responde ``Connection: close``: cada
petición abre una conexión nueva y deja un puerto local ocupado un par de minutos. Con unos cientos de peticiones por segundo
Windows se queda sin puertos (unos 16 400) y empiezan los errores aunque ningún servicio esté caído. Waitress reutiliza las
conexiones (HTTP/1.1), como gunicorn dentro de Docker.

Uso:  python scripts/serve_waitress.py SERVICIO --port PUERTO      (SERVICIO: web, auth, weather, forecast, catalog)
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Las opciones comunes, las de cada sistema operativo y las de cada servicio van en tablas: servir otro servicio o soportar
# otro sistema es añadir una fila, no tocar la lógica.
COMMON = {
    "host": "127.0.0.1",
    # Waitress borra por defecto X-Forwarded-For & co. Aquí NO: la web decide en quién confiar con TRUSTED_PROXY_HOPS (igual
    # que con el servidor de desarrollo y con gunicorn). Si las borrara, todas las personas parecerían 127.0.0.1 y el límite por
    # IP trataría a la persona normal y al atacante como una sola.
    "clear_untrusted_proxy_headers": False,
}
# Cuántas conexiones atiende a la vez (por defecto 100: las demás esperarían sin ser atendidas). Al llegar al límite deja de
# aceptar y las nuevas esperan en la cola del sistema operativo; no se cae.
#   * Windows: waitress vigila las conexiones con select(), que en Python admite como mucho 512 sockets. Por encima el
#     proceso se CAE («too many file descriptors in select()»): se vio con k6 a 400 usuarios más las conexiones que seguían
#     abiertas del escalón anterior. 510 deja sitio al socket que escucha y al aviso interno de waitress.
#   * Linux y macOS: poll() no tiene ese tope.
SELECT_LIMIT_WINDOWS = 512
PER_PLATFORM: dict[str, dict] = {
    "nt": {"connection_limit": SELECT_LIMIT_WINDOWS - 2},
    "posix": {"connection_limit": 1000, "asyncore_use_poll": True},
}
# Cabeceras y cuerpo máximos de Caddy (deploy/aws/Caddyfile), el proxy que protege a la web en producción.
EDGE_LIMITS = {"max_request_header_size": 16 * 1024, "max_request_body_size": 6 * 1024 * 1024}
# Hilos iguales a los de producción (procesos × hilos de gunicorn en cada Dockerfile): el cuello de botella debe parecerse.
PER_SERVICE: dict[str, dict] = {
    "web": {"threads": 8, **EDGE_LIMITS},
    "auth": {"threads": 8},
    "catalog": {"threads": 8},
    "weather": {"threads": 4},
    "forecast": {"threads": 4},
}


def options(service: str, port: int, platform: str = os.name) -> dict:
    """Argumentos de ``waitress.serve`` para ese servicio en ese sistema operativo (``os.name``)."""
    return {**COMMON, **PER_PLATFORM[platform], **PER_SERVICE[service], "port": port}


def load_app(service: str):
    """Importa ``wsgi.app`` del servicio (cada uno tiene su ``services/<servicio>/wsgi.py``)."""
    folder = ROOT / "services" / service
    os.chdir(folder)                      # igual que ``flask run`` lanzado desde la carpeta del servicio
    sys.path.insert(0, str(folder))
    from wsgi import app
    return app


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("service", choices=sorted(PER_SERVICE))
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args(argv)
    try:
        from waitress import serve
    except ImportError:
        raise SystemExit("Falta waitress. Instálalo con: pip install -r requirements-dev.txt") from None
    serve(load_app(args.service), **options(args.service, args.port))


if __name__ == "__main__":
    main()
