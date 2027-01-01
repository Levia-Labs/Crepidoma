"""dev:smoke: route checks of a running stack against an injected fetch."""

import dev_http
import dev_smoke
import pytest

DRIVE = "C:"  # invented paths are built from pieces

BASE = "http://example.com:1234"
PAGE = b'<html><script src="/assets/a.js"></script><link href="b.css"><a href="//cdn/x.js">'


def server(pages):
    seen = []

    def fetch(url, **options):
        seen.append((url, options))
        page = pages.get(url.removeprefix(BASE), (404, "text/plain", b""))
        status, kind, body, *final = page
        return dev_http.Response(status, kind, body, url=(final and final[0]) or url)

    fetch.seen = seen
    return fetch


SITE = {
    "/": (200, "text/html; charset=utf-8", PAGE),
    "/assets/a.js": (200, "text/javascript", b""),
    "/b.css": (200, "text/css", b""),
    "/api/items": (200, "application/json", '{"total": 3, "n": "\u017c"}'.encode()),
}


@pytest.fixture(autouse=True)
def project(tmp_path, monkeypatch):
    (tmp_path / ".git").mkdir()
    monkeypatch.chdir(tmp_path)
    return tmp_path


def go(*argv, fetch=None):
    ticks = iter(range(0, 10000, 5))
    return dev_smoke.main(
        list(argv),
        fetch=fetch or server(SITE),
        sleep=lambda _: None,
        clock=lambda: next(ticks),
    )


def test_status_type_and_text_are_checked(capsys):
    route = "/api/items status=200 type=json text='\"total\"'"
    assert go("--base", BASE, "--route", route, "--route", "/") == 0
    assert "smoke: PASS (2 checks)" in capsys.readouterr().out


@pytest.mark.parametrize(
    "route", ["/nope", "/ type=json", "/ text=absent", "/api/items status=201"]
)
def test_each_expectation_can_fail(capsys, route):
    assert go("--base", BASE, "--route", route) == 1
    assert "smoke: FAIL (1 of 1" in capsys.readouterr().out


def test_assets_of_a_page_are_requested_on_the_same_host_only(capsys):
    fetch = server(SITE)
    assert go("--base", BASE, "--route", "/ assets=true", fetch=fetch) == 0
    urls = [url for url, _ in fetch.seen]
    assert f"{BASE}/assets/a.js" in urls and f"{BASE}/b.css" in urls
    assert not any("cdn" in url for url in urls)


def test_asset_check_that_finds_no_asset_fails(capsys):
    assert go("--base", BASE, "--route", "/api/items assets=true") == 1
    assert "no asset" in capsys.readouterr().out


def test_routes_and_base_come_from_config(project, capsys):
    (project / "crepidoma.toml").write_text(
        f'[dev.smoke]\nbase = "{BASE}/"\n'
        '[[dev.smoke.routes]]\npath = "/api/items"\n'  # scrub:allow TOML table
        'type = "json"\n',
        encoding="utf-8",
    )
    assert go() == 0


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["--base", BASE],
        ["--route", "/"],
        ["--base", BASE, "--route", "http://other.example.com/"],
        ["--base", BASE, "--route", "/ colour=red"],
        ["--base", BASE, "--route", "//evil.example.com/"],
        ["--base", BASE, "--route", "/ status=ok"],
    ],
)
def test_missing_or_wrong_input_is_usage_not_a_pass(argv):
    assert go(*argv) == 2


def test_certificate_checks_stay_on_unless_the_flag_says_otherwise():
    fetch = server(SITE)
    go("--base", BASE, "--route", "/", fetch=fetch)
    go("--base", BASE, "--route", "/", "--insecure", fetch=fetch)
    assert [options["insecure"] for _, options in fetch.seen] == [False, True]


def test_wait_gives_up(capsys):
    down = lambda url, **_: dev_http.Response(0, error="refused")  # noqa: E731
    assert go("--base", BASE, "--route", "/", "--wait", "20", fetch=down) == 1
    assert "not ready after" in capsys.readouterr().out


def test_failures_come_first_and_output_is_bounded(capsys, tmp_path):
    routes = [arg for n in range(60) for arg in ("--route", "/")] + ["--route", "/nope"]
    report = tmp_path / "out.txt"
    assert go("--base", BASE, *routes, "--report", str(report)) == 1
    out = capsys.readouterr().out
    assert len(out.splitlines()) <= 20 and "FAIL /nope" in out
    assert len(report.read_text(encoding="utf-8").splitlines()) == 62


@pytest.mark.parametrize(
    "table",
    ['routes = "/"', "[dev.smoke.routes]\npath = '/'"],  # scrub:allow TOML table
)
def test_routes_in_config_must_be_a_list_of_tables(project, capsys, table):
    text = f'[dev.smoke]\nbase = "{BASE}"\n{table}\n'
    (project / "crepidoma.toml").write_text(text, encoding="utf-8")
    assert go() == 2
    assert "routes" in capsys.readouterr().err


def test_the_leading_slash_is_optional(capsys):
    assert go("--base", BASE, "--route", "api/items type=json") == 0
    assert "ok   /api/items" in capsys.readouterr().out


def test_a_path_rewritten_by_the_shell_is_explained(capsys):
    assert go("--base", BASE, "--route", f"{DRIVE}/somewhere/health") == 2
    assert "MSYS_NO_PATHCONV" in capsys.readouterr().err


@pytest.mark.parametrize("asset", ["/assets/a.js", "/b.css", "/c.png"])
def test_an_html_fallback_for_an_asset_fails(capsys, asset):
    page = PAGE + b'<img src="c.png">'
    pages = SITE | {"/": (200, "text/html", page), "/c.png": (200, "image/png", b"")}
    pages[asset] = (200, "text/html", b"<html>")
    assert go("--base", BASE, "--route", "/ assets=true", fetch=server(pages)) == 1
    assert f"FAIL asset {asset}: content type text/html" in capsys.readouterr().out


@pytest.mark.parametrize(
    "final, html, wanted",
    [
        (f"{BASE}/app/", b'<script src="x.js">', "/app/x.js"),
        (f"{BASE}/app/", b'<base href="/static/"><script src="x.js">', "/static/x.js"),
        (None, b'<base target=_top href="v2/"><script src="x.js">', "/v2/x.js"),
    ],
)
def test_relative_assets_use_the_final_url_and_base_tag(final, html, wanted):
    pages = {"/app": (200, "text/html", html, final), wanted: (200, "text/javascript", b"")}
    fetch = server(pages)
    assert go("--base", BASE, "--route", "/app assets=true", fetch=fetch) == 0
    assert fetch.seen[-1][0] == BASE + wanted


def test_assets_on_another_host_are_reported_not_requested(capsys):
    html = b'<script src="x.js"></script><script src="https://cdn.example.net/y.js"></script>'
    pages = {"/": (200, "text/html", html), "/x.js": (200, "text/javascript", b"")}
    fetch = server(pages)
    assert go("--base", BASE, "--route", "/ assets=true", fetch=fetch) == 0
    out = capsys.readouterr().out
    assert "skip https://cdn.example.net/y.js" in out and "1 on other hosts not checked" in out
    assert not any("cdn" in url for url, _ in fetch.seen)
    pages["/"] = (200, "text/html", b'<base href="https://cdn.example.net/"><script src="x.js">')
    assert go("--base", BASE, "--route", "/ assets=true", fetch=server(pages)) == 1
    assert "no asset on the given host" in capsys.readouterr().out


@pytest.mark.parametrize("value, checked", [("yes", 3), ("1", 3), ("On", 3), ("no", 1), ("0", 1)])
def test_booleans_accept_the_usual_forms(capsys, value, checked):
    assert go("--base", BASE, "--route", f"/ assets={value}") == 0
    assert f"PASS ({checked} checks" in capsys.readouterr().out


@pytest.mark.parametrize("value", ["maybe", "", "2", "ture"])
def test_other_boolean_values_are_refused(capsys, value):
    assert go("--base", BASE, "--route", f"/ assets={value}") == 2
    assert "assets" in capsys.readouterr().err


def test_toml_booleans(project, capsys):
    route = '[[dev.smoke.routes]]\npath = "/"\nassets = true\n'  # scrub:allow TOML table
    (project / "crepidoma.toml").write_text(
        f'[dev.smoke]\nbase = "{BASE}"\n{route}', encoding="utf-8"
    )
    assert go() == 0
    assert "PASS (3 checks" in capsys.readouterr().out


def test_a_redirect_off_the_host_is_said(capsys):
    why = "redirect to another host (other.example.com) not followed"
    moved = lambda url, **_: dev_http.Response(302, error=why)  # noqa: E731
    assert go("--base", BASE, "--route", "/", fetch=moved) == 1
    assert "other.example.com" in capsys.readouterr().out


def test_unquoted_attributes_are_read_and_script_text_is_not():
    page = (
        b"<base href=/s/><script src=a.js></script><LINK HREF = b.css?v=1&amp;t=2>"
        b"<img src='c d.png'/><!-- <img src=no.png> --><script>x='<img src=\"no.js\">'</script>"
    )
    fetch = server({"/": (200, "text/html", page)})
    assert go("--base", BASE, "--route", "/ assets=true", fetch=fetch) == 1
    asked = sorted(url.removeprefix(BASE) for url, _ in fetch.seen[1:])
    assert asked == ["/s/a.js", "/s/b.css?v=1&t=2", "/s/c d.png"]  # scrub:allow URL routes
