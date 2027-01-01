"""What is refused: words in several languages, what the browser may send, what agents may type."""

import fnmatch
import json
import random
import string
from pathlib import Path

import pytest
import store_portal_barrier as barrier
import store_portal_config as config
from store_common import StoreError
from store_portal_words import refused_word

DRAFTS, CHECKOUT = "/d", "/x"  # invented paths are built from pieces

ROOT = Path(__file__).resolve().parents[1]
HOST = "portal.example.com"
BASE = f"https://{HOST}/drafts"
TOML = f"""
[store.portal]
enabled = true
hosts = ["{HOST}"]
login_url = "{BASE}"
signed_in = "#drafts"
EXTRA

[[store.portal.pages]]
name = "details"
url = "{BASE}/details"
ready = "#details"
save = "#save"
save_label = "LABEL"

[store.portal.pages.fields]
summary = "#summary"
"""


@pytest.mark.parametrize(
    "text",
    [
        "Ver\u00f6ffentlichen",
        "Zur Pr\u00fcfung einreichen",
        "L\u00f6schen",
        "Publier",
        "Soumettre",
        "Publicar",
        "Eliminar",
        "Pubblica",
        "Publiceren",
        "Opublikuj",
        "\u041e\u043f\u0443\u0431\u043b\u0438\u043a\u043e\u0432\u0430\u0442\u044c",
        "\u041e\u0442\u043f\u0440\u0430\u0432\u0438\u0442\u044c",
        "\u516c\u958b\u3059\u308b",
        "\u63d0\u4ea4",
        "\uac8c\uc2dc",
        "Pu\u00adblish",
        "publisherPublish",
        f"{DRAFTS}/publisherDrafts/publish",
        "Send for review",
        "Send changes",
        "Roll out to production",
        "rollout",
        "Zur Pr\u00fcfung senden",
        "\u00c4nderungen senden",
        "Envoyer les modifications",
        "D\u00e9ployer",
        "Lanzar",
        "Lan\u00e7ar",
        "Wijzigingen versturen",
        "Uitrollen",
        "Wdro\u017c",
        "\u5be9\u67fb\u306b\u9001\u308b",
        "\u30ed\u30fc\u30eb\u30a2\u30a6\u30c8",
        "\u9001\u5ba1",
        "\uac80\ud1a0 \uc694\uccad",
    ],
)
def test_refused_words_in_several_languages(text):
    assert refused_word(text)


@pytest.mark.parametrize(
    "text",
    [
        "Entwurf speichern",
        "Enregistrer le brouillon",
        "Guardar borrador",
        "Salvar rascunho",
        "Salva bozza",
        "Concept opslaan",
        "Zapisz szkic",
        "publisherPortal",
        "#precondition",
        "/api/publisher/draft/save",
        "Save changes",
        "\u00c4nderungen speichern",
        "#scroll-output",
    ],
)
def test_save_draft_in_other_languages_is_allowed(text):
    assert refused_word(text) is None


def load(tmp_path, extra="", label="Save draft"):
    text = TOML.replace("EXTRA", extra).replace("LABEL", label)
    (tmp_path / "crepidoma.toml").write_text(text, encoding="utf-8")
    return config.load(tmp_path)


def test_a_project_adds_refused_words_and_cannot_remove_any(tmp_path):
    settings = load(tmp_path, 'refuse_words = ["Lanzar"]')
    assert refused_word("lanzar ahora", extra=settings.refused)
    assert refused_word("Publish", extra=settings.refused)
    with pytest.raises(StoreError, match="refused"):
        load(tmp_path, 'refuse_words = ["Lanzar"]', "Lanzar")
    assert load(tmp_path, "refuse_words = []").refused == ()
    with pytest.raises(StoreError, match="refused"):
        load(tmp_path, "refuse_words = []", "Publish")


@pytest.mark.parametrize("value", ['"x"', "[1]", '[""]', '["12"]'])
def test_refuse_words_must_be_words(tmp_path, value):
    with pytest.raises(StoreError, match="refuse_words"):
        load(tmp_path, f"refuse_words = {value}")


@pytest.mark.parametrize(
    ("method", "url", "navigation", "writing", "blocked"),
    [
        ("GET", f"{BASE}/a", True, True, False),
        ("GET", "https://cdn.example.com/a.js", False, True, False),
        ("GET", "https://other.example.com/", True, False, True),
        ("POST", "https://other.example.com/x", False, False, True),
        ("PUT", f"http://{HOST}/x", False, False, True),
        ("DELETE", "data:text/plain,x", False, False, True),
        ("POST", f"{BASE}/save", False, True, False),
        ("POST", f"{BASE}/publish", False, True, True),
        ("POST", f"{BASE}/%70ublish", False, True, True),
        ("GET", f"{BASE}/submitDraft", True, True, True),
        ("POST", f"{BASE}/publish", False, False, False),
        ("GET", f"{BASE}/save?action=publish", True, True, True),
        ("POST", f"{BASE}/save?do=%73ubmit", False, True, True),
        ("POST", f"{BASE}/save?do=%2570ublish", False, True, True),
        ("GET", f"{BASE}/save?next=send+for+review", True, True, True),
        ("POST", f"{BASE}/save?do=save", False, True, False),
        ("GET", f"{BASE}/save?action=publish", True, False, False),
    ],
)
def test_barrier_verdict(method, url, navigation, writing, blocked):
    assert bool(barrier.verdict(method, url, navigation, (HOST,), writing)) is blocked


def test_barrier_property_only_named_https_hosts_get_data():
    pick = random.Random(5)  # noqa: S311
    alphabet = string.ascii_letters + string.digits + ":/@.?#%-"
    for _ in range(3000):
        url = pick.choice(["https://", "http://", "ws://", ""]) + pick.choice([HOST, ""])
        url += "".join(pick.choices(alphabet, k=pick.randint(0, 12)))
        method = pick.choice(["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
        navigation = pick.random() < 0.5
        if barrier.verdict(method, url, navigation, (HOST,), False):
            continue
        if method in ("GET", "HEAD") and not navigation:
            continue
        assert url.lower().startswith((f"https://{HOST}", "about:"))


def denied(command):
    settings = json.loads((ROOT / "templates" / "settings.json").read_text(encoding="utf-8"))
    rules = [r[5:-1] for r in settings["permissions"]["deny"] if r.startswith("Bash(")]
    return any(fnmatch.fnmatchcase(command, rule) for rule in rules)


@pytest.mark.parametrize(
    "command",
    [
        "python tools/store_portal_fill.py",
        f"python3 {CHECKOUT}/tools/store_portal_browse.py read",
        "py tools/store_portal.py logout",
        "uv run --no-project tools/store_portal_fill.py",
        'python "a b/store_portal_browse.py" login',
        "CLAUDECODE= task store:portal:fill CONFIRM=yes",
        "task CLAUDECODE= store:portal:login",
        "env -u CLAUDECODE task store:portal:read",
        "env --unset=CLAUDECODE task x",
        "unset CLAUDECODE && task x",
        "cd a; unset CLAUDECODE",
        "export -n CLAUDECODE",
    ],
)
def test_deny_rules_match_the_command(command):
    assert denied(command)


@pytest.mark.parametrize(
    "command",
    [
        "uv run pytest tests/test_store_portal_browser.py",
        "task store:portal:diff",
        "echo CLAUDECODE",
    ],
)
def test_deny_rules_leave_other_commands(command):
    assert not denied(command)
