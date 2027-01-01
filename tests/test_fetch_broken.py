import fetch_net
import pytest

from tests.test_fetch_cli import BODY, ok, other, run, site, sleeps

__all__ = ["other", "run", "site", "sleeps"]
ROBOTS = b"User-agent: *\nDisallow: /no\n"


def partial(content_range, body):
    return 206, {"ETag": '"v1"', "Content-Range": content_range}, body


def test_short_range_stays_partial(site, run, tmp_path):
    slice_ = partial("bytes 4000-4999/10000", BODY[4000:5000])
    site.serve("/big", ok(ETag='"v1"', cut=4000), slice_, ok(ETag='"v1"'))
    target = tmp_path / "big.bin"
    for _ in range(2):
        assert run("get", site.url + "/big", "-o", str(target), "--retries", "0")[0] == 1
        assert not target.exists()
    assert run("get", site.url + "/big", "-o", str(target))[0] == 0
    assert site.seen[-1][1]["Range"] == "bytes=5000-" and target.read_bytes() == BODY


@pytest.mark.parametrize(
    "content_range",
    [
        "bytes 0-999/10000",
        "bytes 4000-9999/10000",
        "bytes 4000-4999/*",
        "bytes 4000-4999/4500",
        "nonsense",
    ],
)
def test_wrong_content_range_is_not_a_file(site, run, tmp_path, content_range):
    wrong = partial(content_range, BODY[4000:5000])
    site.serve("/big", ok(ETag='"v1"', cut=4000), wrong)
    target = tmp_path / "big.bin"
    for _ in range(2):
        assert run("get", site.url + "/big", "-o", str(target), "--retries", "0")[0] == 1
    assert not target.exists()


@pytest.mark.parametrize(
    "robots",
    [
        (200, {"Transfer-Encoding": "chunked", "nolength": "1"}, b"zz\r\n"),
        (200, {"cut": 14}, ROBOTS),
        (302, {"Location": "http://[bad"}, b""),
    ],
)
def test_broken_robots_answer_fails_its_host_only(site, other, run, tmp_path, robots):
    site.serve("/robots.txt", robots)
    site.serve("/no", ok())
    other.serve("/yes", ok())
    urls = [site.url + "/no", other.url + "/yes"]
    code, out = run("many", *urls, "--dir", str(tmp_path / "d"))
    assert code == 1 and "ok 1, failed 1" in out
    assert "/no" not in site.paths()


def test_one_bad_url_does_not_stop_the_rest(site, run, tmp_path):
    site.serve("/yes", ok())
    urls = ["http://[bad", "ftp://example.com/x", site.url + "/yes"]
    code, out = run("many", *urls, "--dir", str(tmp_path / "d"))
    assert code == 1 and "ok 1, failed 2" in out


def test_crawl_delay_counts_from_the_robots_request(site, run, tmp_path, sleeps):
    site.serve("/robots.txt", ok(b"User-agent: *\nCrawl-delay: 7\n"))
    site.serve("/a", ok())
    assert run("get", site.url + "/a", "-o", str(tmp_path / "f"))[0] == 0
    assert len([wait for wait in sleeps if wait > 6]) == 1


@pytest.mark.parametrize(
    ("url", "address"),
    [
        ("http://[2606:4700::1111]/x", ("2606:4700::1111", 80)),
        ("https://[2606:4700:0:0:0:0:0:1111]:8443/", ("2606:4700::1111", 8443)),
        ("http://example.com/", ("example.com", 80)),
    ],
)
def test_ipv6_literal_connects_to_the_address_and_port(monkeypatch, url, address):
    seen = []

    def connector(allow_private):
        def connect(target, *args, **kwargs):
            seen.append(target)
            raise OSError("stop here")

        return connect

    monkeypatch.setattr(fetch_net, "_connector", connector)
    assert fetch_net.url_problem(url) == ""
    with pytest.raises(OSError, match="stop here"):
        fetch_net.open_url(fetch_net.normalize(url), {}, False, 1)
    assert seen == [address]


@pytest.mark.parametrize(
    "url", ["http://[v1.abc]/", "http://[::1]junk/", "http://::1/", "http://[example.com]/"]
)
def test_malformed_ipv6_literals_are_refused(url):
    assert fetch_net.url_problem(url)
