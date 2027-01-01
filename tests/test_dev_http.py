"""The shared HTTP client: error bodies, short bodies and bodies cut at the limit."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import dev_http
import dev_openapi
import dev_smoke
import dev_wait
import pytest


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        status, declared, body = {
            "/error": (503, None, b"warming up"),
            "/short": (200, 100, b"hello"),
            "/short-error": (500, 100, b"hello"),
            "/exact": (200, 8, b"12345678"),
            "/long": (200, 12, b"12345678abcd"),
            "/undeclared": (200, None, b"12345678abcd"),
        }[self.path]
        self.send_response(status)
        self.send_header("Content-Type", "text/plain")
        if declared is not None:
            self.send_header("Content-Length", str(declared))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def base():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


@pytest.fixture(autouse=True)
def project(tmp_path, monkeypatch):
    (tmp_path / ".git").mkdir()
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_an_error_response_keeps_its_body(base):
    reply = dev_http.fetch(f"{base}/error")
    assert (reply.status, reply.body) == (503, b"warming up")
    route = "/error status=503 text='warming up'"
    assert dev_smoke.main(["--base", base, "--route", route]) == 0


@pytest.mark.parametrize("path", ["/short", "/short-error"])
def test_a_body_shorter_than_declared_is_a_failure(base, capsys, path):
    reply = dev_http.fetch(base + path)
    assert reply.status == 0 and "short body: 5 of 100 bytes" in reply.error
    assert dev_smoke.main(["--base", base, "--route", f"{path} text=hello"]) == 1
    assert "short body" in capsys.readouterr().out


def test_a_body_at_the_limit_is_whole(base, monkeypatch):
    monkeypatch.setattr(dev_http, "MAX_BODY", 8)
    reply = dev_http.fetch(f"{base}/exact")
    assert (reply.status, reply.body, reply.truncated) == (200, b"12345678", False)


@pytest.mark.parametrize("path", ["/long", "/undeclared"])
def test_a_body_cut_at_the_limit_is_said_so(base, capsys, monkeypatch, path):
    monkeypatch.setattr(dev_http, "MAX_BODY", 8)
    reply = dev_http.fetch(base + path)
    assert (reply.status, reply.body, reply.truncated) == (200, b"12345678", True)
    assert dev_smoke.main(["--base", base, "--route", f"{path} text=9012"]) == 1
    assert "cut at 8 bytes" in capsys.readouterr().out
    assert dev_smoke.main(["--base", base, "--route", f"{path} assets=true"]) == 1
    assert "cut at 8 bytes" in capsys.readouterr().out
    argv = ["--url", base + path, "--until", "9012", "--timeout", "0"]
    assert dev_wait.main(argv) == 3
    assert "cut at 8 bytes" in capsys.readouterr().out


def test_a_cut_schema_is_not_compared(project, capsys, monkeypatch):
    monkeypatch.setattr(dev_http, "MAX_BODY", 8)
    (project / "committed.json").write_text(json.dumps({"openapi": "3.1.0"}), encoding="utf-8")
    argv = ["--schema", "http://example.com/s", "--committed", "committed.json"]
    fetch = lambda url, **_: dev_http.Response(200, body=b"{", truncated=True)  # noqa: E731
    assert dev_openapi.main(argv, fetch=fetch) == 1
    assert "cut at 8 bytes" in capsys.readouterr().out
