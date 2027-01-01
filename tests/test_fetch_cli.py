import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import fetch_cli
import fetch_client
import fetch_net
import pytest

ETC = "/etc"  # invented paths are built from pieces

BODY = b"0123456789" * 1000


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_GET(self):
        site = self.server.site
        site.seen.append((self.path, dict(self.headers)))
        queue = site.routes.get(self.path)
        status, headers, body = (
            (queue.pop(0) if len(queue) > 1 else queue[0]) if queue else (404, {}, b"")
        )
        if "ETag" in headers and self.headers.get("If-None-Match") == headers["ETag"]:
            status, body = 304, b""
        start = self.headers.get("Range", "bytes=0-")[6:-1]
        if status == 200 and int(start) and self.headers.get("If-Range") == headers.get("ETag"):
            status = 206
            headers = {**headers, "Content-Range": f"bytes {start}-{len(body) - 1}/{len(body)}"}
            body = body[int(start) :]
        self.send_response(status)
        cut = headers.pop("cut", None) if status == 200 else None
        if "nolength" not in headers:
            self.send_header("Content-Length", str(len(body)))
        for key, value in headers.items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body[:cut])


class Site:
    def __init__(self, server):
        self.server, self.routes, self.seen = server, {}, []
        self.url = f"http://127.0.0.1:{server.server_address[1]}"

    def serve(self, path, *answers):
        self.routes[path] = list(answers)

    def paths(self):
        return [path for path, _ in self.seen]


def serving():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    server.site = Site(server)
    thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
    thread.start()
    yield server.site
    server.shutdown()
    server.server_close()


@pytest.fixture
def site():
    yield from serving()


@pytest.fixture
def other():
    yield from serving()


@pytest.fixture
def sleeps(monkeypatch):
    waited = []
    monkeypatch.setattr(fetch_client.time, "sleep", waited.append)
    return waited


@pytest.fixture
def run(tmp_path, capsys, sleeps):
    def call(*argv, private=True, delay="0"):
        options = ["--cache", str(tmp_path / "my cache"), "--delay", delay]
        code = fetch_cli.main([*argv, *options, *(["--allow-private"] if private else [])])
        captured = capsys.readouterr()
        return code, captured.out + captured.err

    return call


def ok(body=BODY, **headers):
    return 200, headers, body


def test_get_then_conditional_request(site, run, tmp_path):
    site.serve("/page", ok(ETag='"v1"'))
    target = tmp_path / "out dir" / "page.html"
    code, out = run("get", site.url + "/page", "-o", str(target))
    assert code == 0 and "fetched" in out and target.read_bytes() == BODY
    agent = site.seen[-1][1]["User-Agent"]
    assert agent == "crepidoma-fetch/1.0" and "@" not in agent
    target.unlink()
    code, out = run("get", site.url + "/page", "-o", str(target))
    assert code == 0 and "not modified" in out and target.read_bytes() == BODY


def test_robots_is_honoured_and_read_once(site, run, tmp_path):
    site.serve("/robots.txt", ok(b"User-agent: *\nDisallow: /no\n"))
    site.serve("/yes", ok())
    site.serve("/no", ok())
    code, out = run("many", site.url + "/no", site.url + "/yes", "--dir", str(tmp_path / "d"))
    assert code == 1 and "robots.txt" in out and "ok 1, failed 1" in out
    assert site.paths() == ["/robots.txt", "/yes"]


def test_unreachable_robots_means_no(site, run, tmp_path):
    site.serve("/robots.txt", (500, {}, b""))
    site.serve("/yes", ok())
    assert run("get", site.url + "/yes", "-o", str(tmp_path / "f"))[0] == 1
    assert "/yes" not in site.paths()


def test_private_address_needs_the_flag(site, run, tmp_path):
    code, out = run("get", site.url + "/page", "-o", str(tmp_path / "f"), private=False)
    assert code == 1 and "--allow-private" in out and site.seen == []


def test_redirect_to_a_private_address_is_blocked(site, run, tmp_path, monkeypatch):
    real = fetch_net.is_public
    monkeypatch.setattr(fetch_net, "is_public", lambda ip: ip == "127.0.0.1" or real(ip))
    inner = site.url.replace("127.0.0.1", "127.0.0.2")
    site.serve("/go", (302, {"Location": inner + "/secret"}, b""))
    code, out = run("get", site.url + "/go", "-o", str(tmp_path / "f"), private=False)
    assert code == 1 and "private or local" in out
    assert site.paths() == ["/robots.txt", "/go"]


def test_redirects_are_followed_only_to_http(site, run, tmp_path):
    site.serve("/go", (302, {"Location": "/page"}, b""))
    site.serve("/page", ok())
    site.serve("/bad", (302, {"Location": f"file://{ETC}/x"}, b""))
    assert run("get", site.url + "/go", "-o", str(tmp_path / "f"))[0] == 0
    assert (tmp_path / "f").read_bytes() == BODY
    assert run("get", site.url + "/bad", "-o", str(tmp_path / "g"))[0] == 1
    assert not (tmp_path / "g").exists()


def test_partial_file_is_resumed(site, run, tmp_path):
    site.serve("/big", ok(ETag='"v1"', cut=4000), ok(ETag='"v1"'))
    target = tmp_path / "big.bin"
    code, out = run("get", site.url + "/big", "-o", str(target), "--retries", "0")
    assert code == 1 and not target.exists()
    code, out = run("get", site.url + "/big", "-o", str(target))
    assert code == 0 and "resumed" in out and target.read_bytes() == BODY
    assert site.seen[-1][1]["Range"] == "bytes=4000-"


def test_changed_resource_is_fetched_whole(site, run, tmp_path):
    site.serve("/big", ok(ETag='"v1"', cut=4000), ok(b"new", ETag='"v2"'))
    target = tmp_path / "big.bin"
    run("get", site.url + "/big", "-o", str(target), "--retries", "0")
    assert run("get", site.url + "/big", "-o", str(target))[0] == 0
    assert target.read_bytes() == b"new"


@pytest.mark.parametrize("headers", [{}, {"nolength": "1"}])
def test_size_limit(site, run, tmp_path, headers):
    site.serve("/big", (200, headers, BODY))
    code, out = run("get", site.url + "/big", "-o", str(tmp_path / "f"), "--max-bytes", "100")
    assert code == 1 and "--max-bytes" in out and not (tmp_path / "f").exists()


def test_retry_after_is_waited_for(site, run, tmp_path, sleeps):
    site.serve("/slow", (429, {"Retry-After": "3"}, b""), ok())
    assert run("get", site.url + "/slow", "-o", str(tmp_path / "f"))[0] == 0
    assert 3 in sleeps


def test_long_retry_after_is_not_now(site, run, tmp_path):
    site.serve("/slow", (503, {"Retry-After": "99999"}, b""))
    code, out = run("get", site.url + "/slow", "-o", str(tmp_path / "f"))
    assert code == 3 and "99999" in out


def test_delay_between_requests_to_one_host(site, run, tmp_path, sleeps):
    site.serve("/a", ok())
    site.serve("/b", ok())
    run("many", site.url + "/a", site.url + "/b", "--dir", str(tmp_path / "d"), delay="5")
    assert len([wait for wait in sleeps if wait > 4]) == 2


def test_many_from_a_list(site, run, tmp_path):
    site.serve("/a.txt", ok(b"a"))
    listing = tmp_path / "urls.txt"
    listing.write_text(f"# c\n{site.url}/missing\n\n{site.url}/a.txt\n", encoding="utf-8")
    code, out = run("many", "--list", str(listing), "--dir", str(tmp_path / "d"))
    assert code == 1 and "HTTP 404" in out
    (saved,) = (tmp_path / "d").iterdir()
    assert saved.name.endswith("-a.txt") and saved.read_bytes() == b"a"


def test_nothing_to_fetch_is_not_a_pass(run, tmp_path):
    (tmp_path / "urls.txt").write_text("\n", encoding="utf-8")
    assert run("many", "--list", str(tmp_path / "urls.txt"), "--dir", str(tmp_path))[0] == 2
    assert run("get", "ftp://example.com/x", "-o", str(tmp_path / "f"))[0] == 2


def test_property_file_names_stay_inside_the_folder():
    for tail in ["..", "%2e%2e", "a%2F..%2Fb", "CON", ".hidden", "x" * 500, "\u6e38\u620f", ""]:
        name = fetch_cli.file_name(f"http://example.com/dir/{tail}")
        assert "/" not in name and "\\" not in name and not name.startswith(".")
        assert 0 < len(name) <= 80 and name.upper() != "CON"
