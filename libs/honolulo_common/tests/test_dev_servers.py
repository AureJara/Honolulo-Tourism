"""Servidores con los que ``dev.py up`` arranca los servicios: el de desarrollo de Flask y waitress.

El de Flask responde ``Connection: close``: cada petición abre una conexión nueva y, con cientos de peticiones por segundo,
Windows se queda sin puertos locales (unos 16 400) aunque ningún servicio esté caído. Se midió con la rampa de estrés: casi una
conexión en espera por petición, tanto hacia la web como de la web hacia catalog. Waitress reutiliza las conexiones. Estas
pruebas fijan lo que ese cambio no debe romper."""

import argparse
import http.client
import os
import socket
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))

import dev  # noqa: E402
import serve_waitress  # noqa: E402
import stress  # noqa: E402


def echo_app(environ, start_response):
    """Devuelve la cabecera X-Forwarded-For tal como le llegó a la aplicación."""
    body = (environ.get("HTTP_X_FORWARDED_FOR") or "-").encode()
    start_response("200 OK", [("Content-Type", "text/plain"), ("Content-Length", str(len(body)))])
    return [body]


@pytest.fixture
def waitress_port():
    pytest.importorskip("waitress")
    from waitress import create_server
    server = create_server(echo_app, **serve_waitress.options("catalog", 0))        # puerto 0: el sistema elige uno libre
    threading.Thread(target=server.run, daemon=True).start()
    yield server.effective_port
    server.close()


# ------------------------------------------------------------------------------ el registro de servidores
def test_flask_and_waitress_are_registered():
    assert {"flask", "waitress"} <= set(dev.WEB_SERVERS)


@pytest.mark.parametrize("name", ["flask", "waitress"])
def test_every_server_builds_a_start_command_for_every_service(name):
    for service, port in dev.PORTS.items():
        command = dev.WEB_SERVERS[name].command(service, port)
        assert str(port) in command


def test_the_waitress_command_tells_the_launcher_which_service_to_serve():
    command = dev.WEB_SERVERS["waitress"].command("catalog", 5004)
    assert command[1].endswith("serve_waitress.py") and "catalog" in command


def test_the_default_is_still_the_flask_development_server():
    parser = argparse.ArgumentParser()
    dev._configure_up(parser)
    assert parser.parse_args([]).server == "flask"
    assert parser.parse_args(["--server", "waitress"]).server == "waitress"


def test_asking_for_a_server_whose_package_is_missing_explains_how_to_install_it(monkeypatch):
    monkeypatch.setattr(dev.importlib.util, "find_spec", lambda name: None)
    with pytest.raises(SystemExit, match="requirements-dev.txt"):
        dev.ensure_web_server("waitress")
    dev.ensure_web_server("flask")                  # el de Flask no necesita ningún paquete extra


# ------------------------------------------------------------------------------ opciones de waitress
def test_every_service_that_dev_starts_has_waitress_options():
    assert set(serve_waitress.PER_SERVICE) == set(dev.PORTS)


def test_the_connection_limit_covers_the_most_the_stress_tool_can_open():
    """Por defecto waitress admite 100 conexiones a la vez: con más, las demás esperarían sin ser atendidas."""
    assert serve_waitress.options("web", 8000)["connection_limit"] >= stress.MAX_CONCURRENCY


def test_on_windows_the_connection_limit_stays_within_what_select_can_watch():
    """En Windows select() admite 512 sockets; por encima waitress se cae en vez de dejar de aceptar."""
    windows = serve_waitress.options("web", 8000, "nt")
    assert windows["connection_limit"] <= serve_waitress.SELECT_LIMIT_WINDOWS
    assert not windows.get("asyncore_use_poll")                      # poll() no existe en Windows
    assert serve_waitress.options("web", 8000, "posix")["asyncore_use_poll"] is True     # sin ese tope


@pytest.mark.skipif(os.name != "nt", reason="el tope de select() es de Windows; en Linux y macOS se usa poll()")
def test_more_connections_than_select_can_watch_do_not_bring_the_server_down(waitress_port):
    """Pasó con k6: 400 usuarios más las conexiones que seguían abiertas del escalón anterior tumbaron la web con
    «too many file descriptors in select()». Ahora las que no caben esperan en la cola del sistema operativo."""
    extra = [socket.create_connection(("127.0.0.1", waitress_port), timeout=5)
             for _ in range(serve_waitress.SELECT_LIMIT_WINDOWS + 20)]
    time.sleep(0.5)                                        # tiempo para que waitress acepte todas las que le caben
    for sock in extra:
        sock.close()
    conn = http.client.HTTPConnection("127.0.0.1", waitress_port, timeout=10)
    conn.request("GET", "/")
    assert conn.getresponse().status == 200


def test_the_web_gets_the_same_size_limits_as_the_caddy_proxy_in_production():
    caddyfile = (ROOT / "deploy" / "aws" / "Caddyfile").read_text(encoding="utf-8")
    assert "max_header_size 16KB" in caddyfile and "max_size 6MB" in caddyfile
    web = serve_waitress.options("web", 8000)
    assert (web["max_request_header_size"], web["max_request_body_size"]) == (16 * 1024, 6 * 1024 * 1024)
    assert "max_request_body_size" not in serve_waitress.options("catalog", 5004)     # servicio interno: Caddy no lo cubre


# ------------------------------------------------------------------------------ comportamiento real
def test_waitress_passes_x_forwarded_for_on_so_the_web_decides_whom_to_trust(waitress_port):
    """Si lo borrara (su valor por defecto), todas las personas parecerían 127.0.0.1 y el límite por IP las trataría como una."""
    conn = http.client.HTTPConnection("127.0.0.1", waitress_port, timeout=5)
    conn.request("GET", "/", headers={"X-Forwarded-For": "198.51.100.50"})
    assert conn.getresponse().read() == b"198.51.100.50"


def test_waitress_keeps_the_connection_open_between_requests(waitress_port):
    conn = http.client.HTTPConnection("127.0.0.1", waitress_port, timeout=5)
    conn.request("GET", "/")
    first = conn.getresponse()
    first.read()
    assert first.will_close is False
    sock = conn.sock
    conn.auto_open = 0          # si el servidor la hubiera cerrado, la segunda petición fallaría en vez de reconectar en silencio
    conn.request("GET", "/")
    second = conn.getresponse()
    assert second.status == 200 and conn.sock is sock


def test_the_flask_development_server_closes_the_connection_after_each_response():
    """Documenta el problema que se corrige: es lo que agota los puertos locales de Windows."""
    from flask import Flask
    from werkzeug.serving import make_server

    app = Flask(__name__)
    app.add_url_rule("/", "index", lambda: "ok")
    server = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        conn.request("GET", "/")
        response = conn.getresponse()
        response.read()
        assert response.will_close is True
    finally:
        server.shutdown()
