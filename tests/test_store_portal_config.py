"""store_portal_config: the off switch, https and host rules, refused words, listing and diff."""

import json
import random
import string

import pytest
import store_portal_config as config
from store_common import StoreError

HOST = "portal.example.com"
BASE = f"https://{HOST}/drafts"

TOML = f"""
[store.portal]
enabled = true
hosts = ["{HOST}"]
login_url = "{BASE}"
signed_in = "#drafts"
listing = "store/listing.toml"
draft_file = "store/draft.json"

[store.portal.ids]
package_id = "000000"

[[store.portal.pages]]
name = "details"
url = "{BASE}/{{package_id}}/details"
ready = "#details"
save = "#save"
save_label = "Save draft"

[store.portal.pages.fields]
summary = "#summary"
description = "#description"
"""


def project(tmp_path, text=TOML, folder="Game"):
    root = tmp_path / folder
    root.mkdir(parents=True)
    (root / "crepidoma.toml").write_text(text, encoding="utf-8")
    return root


@pytest.mark.parametrize("folder", ["Game", "apps/My Game"])
def test_load_reads_pages_ids_and_paths(tmp_path, folder):
    root = project(tmp_path, folder=folder)
    nested = root / "sub"
    nested.mkdir()
    settings = config.load(nested)
    page = settings.pages[0]
    assert page.url == f"{BASE}/000000/details"
    assert page.fields == {"summary": "#summary", "description": "#description"}
    assert settings.listing == (root / "store" / "listing.toml").resolve()
    assert settings.draft == (root / "store" / "draft.json").resolve()
    assert settings.pause >= 1


@pytest.mark.parametrize("line", ["", "enabled = false", 'enabled = "true"', "enabled = 1"])
def test_off_unless_enabled_is_true(tmp_path, line):
    root = project(tmp_path, TOML.replace("enabled = true", line))
    with pytest.raises(StoreError, match="enabled = true"):
        config.load(root)


def test_off_without_a_config_file(tmp_path):
    with pytest.raises(StoreError, match="enabled = true"):
        config.load(tmp_path)


@pytest.mark.parametrize("key", ["hosts", "login_url", "signed_in"])
def test_missing_required_key_is_named(tmp_path, key):
    text = "\n".join(x for x in TOML.splitlines() if not x.startswith(f"{key} "))
    with pytest.raises(StoreError, match=key):
        config.load(project(tmp_path, text))


@pytest.mark.parametrize(
    "url",
    [
        "http://portal.example.com/a",
        "https://other.example.com/a",
        "https://portal.example.com.evil.example/a",
        "https://user:pw" + "@portal.example.com/a",  # scrub:allow invented login
        "https://evil.example\\@portal.example.com/a",
        "https://portal.example.com:8443/a",
        "file:///a",
        "javascript:alert(1)",
    ],
)
def test_only_https_on_named_hosts(url):
    with pytest.raises(StoreError) as caught:
        config.check_address(url, (HOST,))
    assert url not in str(caught.value)


def test_address_property_accepted_urls_are_https_on_a_named_host():
    pick = random.Random(7)  # noqa: S311
    alphabet = string.ascii_letters + string.digits + ":/@\\.?#%-[] "
    for _ in range(3000):
        tail = "".join(pick.choices(alphabet, k=pick.randint(0, 12)))
        url = pick.choice(["https://", "http://", "https:", ""]) + pick.choice([HOST, ""]) + tail
        try:
            config.check_address(url, (HOST,))
        except StoreError:
            continue
        assert url.lower().startswith(f"https://{HOST}")
        assert url[len(f"https://{HOST}") :][:1] in ("", "/", "?", "#")


@pytest.mark.parametrize("value", ["a/b", "..", "a?b", "a#b", "a b", "", "%2e"])
def test_ids_cannot_change_the_address(tmp_path, value):
    text = TOML.replace('package_id = "000000"', f'package_id = "{value}"')
    with pytest.raises(StoreError, match="package_id"):
        config.load(project(tmp_path, text))


def test_unknown_placeholder_is_named(tmp_path):
    text = TOML.replace("{package_id}", "{version_id}")
    with pytest.raises(StoreError, match="version_id"):
        config.load(project(tmp_path, text))


@pytest.mark.parametrize(
    "text",
    [
        "Submit for review",
        "btnSubmit",
        "save-and-publish",
        "PUBLISHED",
        "#price",
        "Pricing",
        "I accept",
        "agree_terms",
        "Delete draft",
        "remove-item",
        "unpublish",
    ],
)
def test_refused_words(text):
    assert config.refused_word(text)


@pytest.mark.parametrize("text", ["Save draft", "#publisher-main button.save", "release_notes"])
def test_allowed_words(text):
    assert config.refused_word(text) is None


def test_refused_word_property_found_in_any_surrounding_and_case():
    pick = random.Random(11)  # noqa: S311
    noise = "-_ #.[]=123"
    for _ in range(2000):
        word = pick.choice(["submit", "publish", "price", "accept", "delete"])
        word = "".join(pick.choice([c, c.upper()]) for c in word)
        left = "".join(pick.choices(noise, k=pick.randint(0, 4)))
        right = "".join(pick.choices(noise, k=pick.randint(0, 4)))
        assert config.refused_word(left + word + right)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('save = "#save"', 'save = "#submit"'),
        ('save_label = "Save draft"', 'save_label = "Publish"'),
        ('summary = "#summary"', 'summary = "input[name=price]"'),
        ('summary = "#summary"', 'accept_terms = "#summary"'),
    ],
)
def test_refused_words_in_config_stop_even_when_listed(tmp_path, old, new):
    with pytest.raises(StoreError, match="refused"):
        config.load(project(tmp_path, TOML.replace(old, new)))


def test_doubled_field_name_across_pages_is_refused(tmp_path):
    extra = TOML[TOML.index("[[store.portal.pages]]") :].replace('"details"', '"more"')
    with pytest.raises(StoreError, match="summary"):
        config.load(project(tmp_path, TOML + extra))


def test_listing_toml_and_draft_json_round_trip(tmp_path):
    listing = tmp_path / "listing.toml"
    listing.write_text('[fields]\nsummary = """\nOne \n\nTwo\n"""\n', encoding="utf-8")
    texts = config.load_texts(listing, {"summary", "description"})
    assert texts == {"summary": "One\n\nTwo"}
    draft = tmp_path / "state" / "draft.json"
    config.write_texts(draft, texts)
    assert config.load_texts(draft, {"summary"}) == texts
    assert json.loads(draft.read_text(encoding="utf-8"))["fields"] == texts


@pytest.mark.parametrize(
    "body", ['[fields]\nsumary = "x"\n', '[fields]\nsummary = ""\n', "[fields]\nsummary = 1\n", ""]
)
def test_listing_refuses_unknown_empty_and_wrong_type(tmp_path, body):
    listing = tmp_path / "listing.toml"
    listing.write_text(body, encoding="utf-8")
    with pytest.raises(StoreError):
        config.load_texts(listing, {"summary"})


def test_listing_parser_property_normalised_text_is_stable():
    pick = random.Random(3)  # noqa: S311
    for _ in range(1000):
        text = "".join(pick.choices("ab \n\r\t\u00a0é", k=pick.randint(0, 20)))
        once = config.normalised(text)
        assert config.normalised(once) == once
        assert "\r" not in once


def test_differences_and_diff_lines():
    draft = {"summary": "old", "description": "same"}
    wanted = {"summary": "new", "description": "same"}
    assert config.differences(draft, wanted) == ["summary"]
    lines = config.diff_lines(draft, wanted)
    assert "-old" in lines and "+new" in lines
    assert not any("same" in line for line in lines)
