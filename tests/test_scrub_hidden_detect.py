"""Tests for `scrub_hidden_detect`. Identifier-looking values are built from pieces."""

import random

import scrub_hidden_detect as detect

GUID = "9f3c1a7e5b2d4c60" + "8e1f0a9b7c6d5e4f"
NUMBER = "4821" + "903"
HOST = "buildbox" + ".acmeinc" + ".net"
REVDNS = "com." + "acmeinc.rocket"


def kinds(line: str) -> dict[str, str]:
    return {text: kind for kind, text in detect.literals(line)}


def identifiers(line: str) -> list[str]:
    return [text for kind, text in detect.literals(line) if detect.is_identifier(kind, text)]


def test_identifiers_are_found_in_any_syntax():
    for line in (f"guid: {GUID}", f'{{"id": "{GUID}"}}', f"// see {GUID}."):
        assert identifiers(line) == [GUID]
    assert identifiers(f"appid: {NUMBER}") == [NUMBER]
    assert identifiers(f"bundle = {REVDNS}") == [REVDNS]
    assert identifiers(f"GET https://{HOST}:8080/x") == [HOST]
    assert identifiers(f"ping {HOST} now") == [HOST]
    assert identifiers("ssh 192.168." + "14.7") == ["192.168." + "14.7"]
    assert identifiers("mail ops@" + "acmeinc" + ".net") == ["ops@" + "acmeinc" + ".net"]


def test_fake_and_vendor_values_are_not_identifiers():
    for line in (
        "guid: 0123456789abcdef0123456789abcdef",
        "guid: 0000000000000000f000000000000000",
        "ids 000000 111111 123456 100000 250000 65535 65536 86400 20250131",
        "com.unity.addressables com.example.game",
        "https://github.com/o/r https://docs.unity3d.com https://example.com https://x.io",
        "http://127.0.0.1:3000 and http://localhost",
        "noreply@anthropic.com",
    ):
        assert identifiers(line) == [], line


def test_code_that_looks_like_a_host_or_an_id_is_not_one():
    for line in (
        "logger.info(x); threading.local()",
        "read .claude/settings.local.json",
        "0.123456 and #123456 and &#128512;",
        'patch("app.client.get")',
    ):
        assert identifiers(line) == [], line


def test_other_literals_are_collected_for_lookup():
    line = 'key = "Rocket Bay" # ROCKET_API_KEY #a1b2c3 Rocket/Bay.Dock ' + "ab12" * 5
    found = kinds(line)
    assert found["Rocket Bay"] == "string"
    assert found["ROCKET_API_KEY"] == "env"
    assert found["#a1b2c3"] == "color"
    assert found["Rocket/Bay.Dock"] == "dotted"
    assert found["ab12" * 5] == "hex"


def test_apostrophes_only_mid_sentence_are_not_quotes():
    assert "string" not in kinds("it isn't here and it can't be").values()


def test_any_random_guid_is_found_wherever_it_stands():
    rng = random.Random(7)  # noqa: S311
    for _ in range(200):
        guid = "".join(rng.choice("0123456789abcdef") for _ in range(32))
        if detect.fake_guid(guid):
            continue
        left, right = rng.choice(["", " ", '"', ": ", "("]), rng.choice(["", " ", '"', ",", "."])
        assert guid in identifiers(f"x {left}{guid}{right} y")
