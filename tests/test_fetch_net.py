import random
import re
import string

import fetch_cache
import fetch_net
import fetch_robots
import pytest

ETC, ROUTE = "/etc", "/a"  # invented paths are built from pieces


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com/x",
        f"file://{ETC}/x",
        "example.com",
        "http://",
        "http://a b/",
        "http://example.com:99999/",
        "http://us" + "er@example.com/",
        "http://exa\\mple.com/",
        "http://example.com/\r\nX: 1",
    ],
)
def test_refused_urls(url):
    assert fetch_net.url_problem(url)


def test_normalize_encodes_and_drops_the_fragment():
    assert fetch_net.normalize("HTTP://Example.COM/a%20b/\u0105?q=\u00e9#x") == (
        "http://example.com/a%20b/%C4%85?q=%C3%A9"
    )


def test_property_accepted_urls_are_safe_to_send():
    rng = random.Random(11)  # noqa: S311
    alphabet = string.ascii_letters + string.digits + ":/@.?#%[]\\ \r\n\u0105-"
    accepted = 0
    for _ in range(4000):
        url = rng.choice(["http://", "https://", "ftp://", ""])
        url += "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 20)))
        if fetch_net.url_problem(url):
            continue
        accepted += 1
        sent = fetch_net.normalize(url)
        assert sent.isascii() and sent.isprintable() and " " not in sent
        assert sent.startswith(("http://", "https://")) and "@" not in sent.split("/")[2]
    assert accepted


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.1",  # scrub:allow private range under test
        "192.168.1.1",  # scrub:allow private range under test
        "169.254.169.254",
        "100.64.0.1",
        "0.0.0.0",  # noqa: S104
        "::1",
        "fe80::1%1",
        "fd00::1",
        "::ffff:127.0.0.1",
        "64:ff9b::7f00:1",
        "224.0.0.1",
    ],
)
def test_private_and_local_addresses(address):
    assert not fetch_net.is_public(address)


def test_public_addresses():
    assert fetch_net.is_public("93.184.216.34") and fetch_net.is_public("2606:4700::1111")


def test_robots_longest_rule_wins_and_own_group_beats_star():
    text = (
        "User-agent: *\nDisallow: /\n\nUser-agent: other\nUser-agent: crepidoma-fetch\n"
        "Disallow: /private # note\nAllow: /private/open\nDisallow: /*.pdf$\nCrawl-delay: 4\n"
    )
    rules = fetch_robots.parse(text, "crepidoma-fetch/1.0")
    assert rules.allowed("/page") and rules.crawl_delay == 4
    assert not rules.allowed("/private/x") and rules.allowed("/private/open/x")
    assert not rules.allowed(f"{ROUTE}/b.pdf") and rules.allowed(f"{ROUTE}/b.pdf?x")
    assert not fetch_robots.parse(text, "unnamed/1").allowed("/page")


def test_property_matcher_agrees_with_a_regex_oracle():
    rng = random.Random(5)  # noqa: S311
    for _ in range(3000):
        pattern = "".join(rng.choice("ab/*") for _ in range(rng.randint(1, 7)))
        anchored = rng.random() < 0.4
        path = "".join(rng.choice("ab/") for _ in range(rng.randint(0, 9)))
        oracle = ".*".join(map(re.escape, pattern.split("*"))) + (r"\Z" if anchored else "")
        found = fetch_robots.matches(pattern + ("$" if anchored else ""), path)
        assert found == bool(re.match(oracle, path)), (pattern, anchored, path)


def test_cache_place(tmp_path):
    env = {fetch_cache.ENV: str(tmp_path / "env"), "XDG_CACHE_HOME": str(tmp_path / "xdg")}
    assert fetch_cache.cache_dir(str(tmp_path / "arg"), env, "linux") == tmp_path / "arg"
    assert fetch_cache.cache_dir(None, env, "linux") == tmp_path / "env"
    del env[fetch_cache.ENV]
    assert fetch_cache.cache_dir(None, env, "linux") == tmp_path / "xdg" / "crepidoma" / "fetch"
    local = {"LOCALAPPDATA": str(tmp_path)}
    assert fetch_cache.cache_dir(None, local, "win32") == tmp_path / "crepidoma" / "fetch"
    assert fetch_cache.cache_dir(None, {}, "linux").parts[-3:] == (".cache", "crepidoma", "fetch")
