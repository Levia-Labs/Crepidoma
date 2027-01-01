import json
import random
import string
import subprocess
from pathlib import Path

import pytest
import repos_list as rl

BS = "\\"  # invented paths are built from pieces


def test_argument_beats_env_and_platform_default(tmp_path):
    env = {rl.ENV: str(tmp_path / "env.json"), "APPDATA": str(tmp_path / "roaming")}
    assert rl.list_path(str(tmp_path / "arg.json"), env, "win32") == tmp_path / "arg.json"
    assert rl.list_path(None, env, "win32") == tmp_path / "env.json"


@pytest.mark.parametrize(
    ("platform", "env", "tail"),
    [
        ("win32", {"APPDATA": "base"}, "base/crepidoma/repos.json"),
        ("linux", {"XDG_CONFIG_HOME": "base"}, "base/crepidoma/repos.json"),
        ("linux", {}, ".config/crepidoma/repos.json"),
        ("darwin", {}, "Library/Application Support/crepidoma/repos.json"),
    ],
)
def test_platform_location(platform, env, tail):
    assert rl.list_path(None, env, platform).as_posix().endswith(tail)


def test_refuses_to_write_inside_a_repository(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path / "game")], check=True)
    target = tmp_path / "game" / "sub folder" / "repos.json"
    with pytest.raises(rl.ListError, match="never written into"):
        rl.save(target, [{"path": "~/x"}])
    assert not target.exists()


def test_save_then_load_keeps_unknown_keys(tmp_path):
    path = tmp_path / "cfg dir" / "repos.json"
    rl.save(path, [{"path": str(tmp_path / "Game"), "note": "kept"}])
    (repo,) = rl.load(path)
    assert (repo.name, repo.path, repo.problem) == ("Game", tmp_path / "Game", "")
    assert json.loads(path.read_text(encoding="utf-8"))["repos"][0]["note"] == "kept"


def test_missing_file_is_empty_and_bad_file_is_error(tmp_path):
    assert rl.load(tmp_path / "none.json") == []
    (tmp_path / "bad.json").write_text("{", encoding="utf-8")
    with pytest.raises(rl.ListError):
        rl.load(tmp_path / "bad.json")


def test_bad_entry_is_a_problem_of_that_entry_only(tmp_path):
    path = tmp_path / "repos.json"
    entries = [
        {"path": "relative/Game"},
        {"path": str(tmp_path / "a"), "url": "ext::sh -c x"},
        {"path": str(tmp_path / "b"), "url": "--upload-pack=x"},
        {"path": str(tmp_path / "c"), "url": "https://example.com/c.git"},
    ]
    path.write_text(json.dumps({"repos": entries}), encoding="utf-8")
    assert [bool(r.problem) for r in rl.load(path)] == [True, True, True, False]


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/g.git",
        "ssh://git@example.com/g.git",
        "git@example.com:org/g.git",
        "file:///srv/repo/g.git",
        "/srv/repo/git/g.git",
        f"C:{BS}mirrors{BS}g.git",
    ],
)
def test_accepted_urls(url):
    assert rl.url_problem(url) == ""


@pytest.mark.parametrize(
    "url",
    ["", "-x", "fd::1", "ssh://-oProxyCommand=x/g", "ftp://example.com/g", "a\nb", "../g.git"],
)
def test_refused_urls(url):
    assert rl.url_problem(url)


def test_property_no_accepted_url_is_an_option_or_a_helper():
    rng = random.Random(7)  # noqa: S311
    alphabet = string.ascii_letters + string.digits + " -:/@.\\\n\t"
    accepted = 0
    for _ in range(4000):
        url = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 20)))
        if rng.random() < 0.3:
            url = rng.choice(["https://", "ssh://", "-", "ext::"]) + url
        if rl.url_problem(url) == "":
            accepted += 1
            assert not url.startswith("-") and "::" not in url and url.isprintable()
    assert accepted


def test_credentials_are_stripped():
    secret = "us" + "er:to" + "ken@"
    assert rl.strip_credentials(f"https://{secret}example.com/g") == "https://example.com/g"
    assert rl.strip_credentials(f"ssh://{secret}example.com/g") == "ssh://user@example.com/g"
    assert rl.strip_credentials("git@example.com:g") == "git@example.com:g"


def test_portable_path_uses_tilde_under_home(tmp_path):
    assert rl.portable(tmp_path / "my games" / "Game", tmp_path) == "~/my games/Game"
    assert rl.portable(Path(tmp_path.anchor) / "elsewhere", tmp_path).endswith("elsewhere")
