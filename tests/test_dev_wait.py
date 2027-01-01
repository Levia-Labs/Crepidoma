"""dev:wait: a log line or an HTTP status, with a limit; plus the shared HTTP client."""

import random
import string
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import dev_http
import dev_wait
import pytest


def clock_of(step=1.0):
    ticks = iter(range(100000))
    return lambda: next(ticks) * step


def go(*argv, fetch=None, sleep=lambda _: None):
    extra = {"fetch": fetch} if fetch else {}
    return dev_wait.main(list(argv), sleep=sleep, clock=clock_of(), **extra)


@pytest.mark.parametrize("folder", ["", "run logs/za\u017c\u00f3\u0142\u0107"])
def test_matching_line_ends_the_wait(tmp_path, capsys, folder):
    log = tmp_path / folder / "server.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("starting\nlistening \u2713\n", encoding="utf-8")
    assert go("--file", str(log), "--until", "listening") == 0
    assert "match: listening \u2713" in capsys.readouterr().out


def test_a_quiet_file_without_the_line_is_not_a_pass(tmp_path, capsys):
    log = tmp_path / "server.log"
    log.write_text("starting\n", encoding="utf-8")
    assert go("--file", str(log), "--until", "ready", "--quiet", "1", "--timeout", "20") == 3
    assert capsys.readouterr().out.startswith("timeout")


def test_quiet_without_pattern_needs_content(tmp_path, capsys):
    log = tmp_path / "build.log"
    assert go("--file", str(log), "--quiet", "3", "--timeout", "10") == 3
    log.write_text("done\n", encoding="utf-8")
    assert go("--file", str(log), "--quiet", "3", "--timeout", "30") == 0


def test_line_written_while_waiting_is_seen(tmp_path):
    log = tmp_path / "a.log"
    assert (
        go(
            "--file",
            str(log),
            "--until",
            "up",
            sleep=lambda _: log.write_text("up\n", encoding="utf-8"),
        )
        == 0
    )


def test_output_is_bounded(tmp_path, capsys):
    log = tmp_path / "big.log"
    log.write_text("\n".join("x" * 500 for _ in range(300)) + "\nREADY\n", encoding="utf-8")
    assert go("--file", str(log), "--until", "READY", "--tail", "100") == 0
    out = capsys.readouterr().out
    assert len(out.splitlines()) <= 20 and len(out.encode()) <= 1024 and "READY" in out


def test_status_is_awaited(capsys):
    answers = iter([dev_http.Response(0, error="refused"), dev_http.Response(503)])
    last = dev_http.Response(204)
    fetch = lambda url, **_: next(answers, last)  # noqa: E731
    assert go("--url", "http://127.0.0.1:1/health", "--status", "204", fetch=fetch) == 0
    assert "204" in capsys.readouterr().out


def test_wrong_status_times_out(capsys):
    fetch = lambda url, **_: dev_http.Response(500)  # noqa: E731
    assert go("--url", "http://example.com/", "--timeout", "5", fetch=fetch) == 3
    assert "last 500" in capsys.readouterr().out


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["--file", "x"],
        ["--file", "x", "--until", "("],
        ["--url", "ftp://example.com/"],
        ["--url", "http://user:pw@example.com/"],
        ["--url", "http://example.com/", "--file", "x"],
    ],
)
def test_usage_errors(argv, capsys):
    assert go(*argv) == 2
    assert "pw@" not in capsys.readouterr().err


def test_only_plain_http_urls_pass_the_check():
    rng = random.Random(11)  # noqa: S311
    alphabet = string.ascii_lowercase + ":/@.?[]# %"
    for _ in range(1000):
        url = "".join(rng.choices(alphabet, k=rng.randint(0, 20)))
        url = rng.choice(["", "http://", "https://", "file:"]) + url
        try:
            dev_http.check_url(url)
        except dev_http.UsageError:
            continue
        assert url.lower().startswith(("http://", "https://"))
        assert "@" not in url.split("//")[1].split("/")[0].split("?")[0].split("#")[0]


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/moved":
            self.send_response(302)
            self.send_header("Location", "/")
            self.end_headers()
            return
        self.send_response(200 if self.path == "/" else 404)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"hello")

    def log_message(self, *args):
        pass


def test_fetch_reports_status_type_and_body():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        ok = dev_http.fetch(f"{base}/")
        assert (ok.status, ok.content_type, ok.body) == (200, "text/plain", b"hello")
        assert dev_http.fetch(f"{base}/none").status == 404
        assert dev_http.fetch(f"{base}/moved").status == 200
        assert dev_http.fetch(f"{base}/moved", follow=False).status == 302
    finally:
        server.shutdown()
        server.server_close()
    down = dev_http.fetch(f"{base}/", timeout=2)
    assert down.status == 0 and down.error


def test_a_request_never_outlasts_the_limit():
    limits = []

    def fetch(url, *, timeout, **_):
        limits.append(timeout)
        return dev_http.Response(500)

    assert go("--url", "http://example.com/", "--timeout", "3", fetch=fetch) == 3
    assert limits and max(limits) <= 3


class Moving(BaseHTTPRequestHandler):
    def do_GET(self):
        target = {"/near": "/seen", "/away": "http://elsewhere.example.com/x"}.get(self.path)
        self.send_response(302 if target else 200)
        if target:
            self.send_header("Location", target)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(self.path.encode())

    def log_message(self, *args):
        pass


@pytest.fixture
def moving():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Moving)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def test_the_final_url_is_reported(moving):
    assert dev_http.fetch(f"{moving}/near").url == f"{moving}/seen"


def test_a_redirect_to_another_host_is_not_followed(moving):
    reply = dev_http.fetch(f"{moving}/away")
    assert reply.status == 302 and "elsewhere.example.com" in reply.error


@pytest.mark.parametrize(
    "path, sent",
    [
        ("/za\u017c\u00f3\u0142\u0107.js", b"/za%C5%BC%C3%B3%C5%82%C4%87.js"),
        ("/a%20b?q=\u2713&x=1", b"/a%20b?q=%E2%9C%93&x=1"),
    ],
)
def test_non_ascii_paths_are_percent_encoded(moving, path, sent):
    reply = dev_http.fetch(moving + path)
    assert (reply.status, reply.body) == (200, sent)


def test_encoding_any_url_gives_ascii_and_is_stable():
    rng = random.Random(13)  # noqa: S311
    alphabet = "ab/?&=#% .\u017c\u2713\U0001f600|^"
    for _ in range(500):
        url = "http://example.com/" + "".join(rng.choices(alphabet, k=rng.randint(0, 15)))
        encoded = dev_http.encode_url(url)
        assert encoded.isascii() and " " not in encoded
        assert dev_http.encode_url(encoded) == encoded
