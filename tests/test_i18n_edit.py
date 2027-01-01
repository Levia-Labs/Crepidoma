"""i18n set and rm: the structure follows the base and untouched bytes stay as they were."""

import codecs
import json
import random
import subprocess
from pathlib import Path

import i18n_packs
import i18n_text
import pytest

NESTED = {"nav": {"home": "Home", "about": "About"}, "title": "Title"}


@pytest.fixture
def repo(tmp_path, monkeypatch) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "crepidoma.toml").write_text('[i18n]\nbase = "en"\n', encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def put(repo: Path, code: str, data: dict) -> Path:
    path = repo / "lang" / f"{code}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def set_values(repo: Path, payload: dict) -> int:
    file = repo / "payload.json"
    file.write_text(json.dumps(payload), encoding="utf-8")
    return i18n_packs.main(["set", str(file), "--packs-dir", str(repo / "lang")])


def run(repo: Path, *argv: str) -> int:
    return i18n_packs.main([*argv, "--packs-dir", str(repo / "lang")])


@pytest.mark.parametrize("start", [{}, {"title": "Titre"}])
def test_set_follows_the_base_structure(repo, start):
    put(repo, "en", NESTED)
    path = put(repo, "fr", start)
    assert set_values(repo, {"fr": {"nav.home": "Accueil"}}) == 0
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["nav"] == {"home": "Accueil"}
    assert "nav.home" not in data


def test_check_reports_a_literal_dotted_key_beside_a_nested_base(repo, capsys):
    put(repo, "en", NESTED)
    put(repo, "fr", {"nav.home": "Accueil", "nav": {"about": "Infos"}, "title": "Titre"})
    assert run(repo, "check") == 1
    out = capsys.readouterr().out
    assert "fr missing 1" in out and "wrong-shape 1" in out
    assert "fr wrong-shape nav.home" in out


def test_check_reports_a_group_beside_a_flat_base(repo, capsys):
    put(repo, "en", {"nav.home": "Home"})
    put(repo, "fr", {"nav": {"home": "Accueil"}})
    assert run(repo, "check") == 1
    assert "fr wrong-shape nav.home" in capsys.readouterr().out


HAND = (
    '{\r\n\t"nav" : { "home": "Home", "about": "About" },\r\n\r\n'
    '\t"list":["a",  "b"],\r\n\t"raw": "caf\\u00e9 \\/ é",\r\n   "title":   "Title"\r\n}'
)


def test_set_and_rm_change_only_the_touched_key(repo):
    for code in ("en", "fr"):
        path = repo / "lang" / f"{code}.json"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(codecs.BOM_UTF8 + HAND.encode())
    raw = codecs.BOM_UTF8 + HAND.encode()
    assert set_values(repo, {"fr": {"title": "Titre é"}}) == 0
    assert path.read_bytes() == raw.replace(b'"Title"', '"Titre é"'.encode())
    assert run(repo, "rm", "nav.about") == 0
    expected = raw.replace(b'"Title"', '"Titre é"'.encode()).replace(b', "about": "About"', b"")
    assert path.read_bytes() == expected
    assert run(repo, "rm", "nav", "list") == 0
    assert path.read_bytes().startswith(codecs.BOM_UTF8 + b'{\r\n\t"raw": "caf\\u00e9 \\/ ')


def test_new_keys_sit_where_the_base_has_them(repo):
    put(repo, "en", {"a": "1", "b": "2", "c": "3"})
    path = put(repo, "fr", {"a": "x", "c": "z"})
    assert set_values(repo, {"fr": {"b": "y"}}) == 0
    assert path.read_text(encoding="utf-8") == '{\n  "a": "x",\n  "b": "y",\n  "c": "z"\n}\n'


def leaf_paths(tree: dict, prefix: tuple = ()) -> list[tuple]:
    out = []
    for key, value in tree.items():
        out += leaf_paths(value, (*prefix, key)) if isinstance(value, dict) else [(*prefix, key)]
    return out


def random_tree(rng: random.Random, depth: int = 0) -> dict:
    tree: dict = {}
    for number in range(rng.randint(1, 4)):
        key = f"{rng.choice('abé')}{number}"
        nested = depth < 2 and rng.random() < 0.4
        tree[key] = random_tree(rng, depth + 1) if nested else f"v{rng.randrange(10**8)}"
    return tree


def random_text(rng: random.Random, tree: dict) -> str:
    indent = rng.choice([None, 2, 4, "\t"])
    separators = rng.choice([(",", ":"), (", ", ": "), (",", " : ")])
    text = json.dumps(tree, indent=indent, separators=separators, ensure_ascii=rng.random() < 0.5)
    newline = rng.choice(["\n", "\r\n"])
    return text.replace("\n", newline) + rng.choice(["", newline])


@pytest.mark.parametrize("seed", range(150))
def test_editing_is_local_and_reversible(seed):
    rng = random.Random(seed)  # noqa: S311
    tree = random_tree(rng)
    text = random_text(rng, tree)
    path = rng.choice(leaf_paths(tree))
    value = tree
    for key in path:
        value = value[key]
    changed = i18n_text.set_value(text, path, "new")
    assert changed == text.replace(f'"{value}"', '"new"')
    added = (*path[:-1], "zz", "deeper")
    grown = i18n_text.set_value(text, added, "x", [added])
    assert json.loads(grown)
    assert i18n_text.delete(grown, added) == text


def test_the_base_is_never_guessed(repo, capsys):
    (repo / "crepidoma.toml").unlink()
    for code in ("en", "fr"):
        put(repo, code, NESTED)
    assert run(repo, "check") == 2
    message = capsys.readouterr().err
    assert "--base" in message and "[i18n]" in message


def test_a_pack_with_every_key_is_not_taken_as_the_base(repo, capsys):
    (repo / "crepidoma.toml").unlink()
    put(repo, "xx", NESTED)
    put(repo, "en", {"title": "T"})
    assert run(repo, "check") == 2
    assert "--base" in capsys.readouterr().err


def test_a_folder_with_one_pack_uses_it(repo, capsys):
    (repo / "crepidoma.toml").unlink()
    put(repo, "xx", NESTED)
    assert run(repo, "check") == 0
    assert capsys.readouterr().out.startswith("ok 1 packs, 3 keys, base xx")


def test_set_adds_a_new_key_to_base_and_translations_at_once(repo):
    for code in ("en", "fr", "de"):
        put(repo, code, NESTED)
    new = {"nav.help": "Help", "items_one": "{count} file", "items_other": "{count} files"}
    assert set_values(repo, {"fr": new, "de": new, "en": new}) == 0
    for code in ("en", "fr", "de"):
        data = json.loads((repo / "lang" / f"{code}.json").read_text(encoding="utf-8"))
        assert data["nav"]["help"] == "Help" and data["items_one"] == "{count} file"


def test_set_checks_translations_against_the_edited_base(repo, capsys):
    paths = [put(repo, code, NESTED) for code in ("en", "fr")]
    before = [path.read_bytes() for path in paths]
    assert set_values(repo, {"en": {"new": "x"}, "fr": {"new": "y", "other": "z"}}) == 1
    assert "fr\tother" in capsys.readouterr().out
    assert [path.read_bytes() for path in paths] == before


def test_set_writes_every_pack_or_none(repo, monkeypatch, capsys):
    paths = [put(repo, code, NESTED) for code in ("en", "fr", "de")]
    before = [path.read_bytes() for path in paths]
    real = Path.write_bytes

    def full_disk(path: Path, body: bytes) -> int:
        if path.name == "de.json" and body != before[2]:
            real(path, body[:5])
            raise OSError("disk full")
        return real(path, body)

    monkeypatch.setattr(Path, "write_bytes", full_disk)
    assert set_values(repo, {code: {"title": "new"} for code in ("en", "fr", "de")}) == 1
    assert "disk full" in capsys.readouterr().err
    assert [path.read_bytes() for path in paths] == before


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ('{"fr": {"title": "a"}, "fr": {"nav.home": "b"}}', "'fr'"),
        ('{"fr": {"title": "a", "title": "b"}}', "'title'"),
    ],
)
def test_set_refuses_duplicates_in_its_file(repo, capsys, text, name):
    put(repo, "en", NESTED)
    path = put(repo, "fr", {})
    (repo / "payload.json").write_text(text, encoding="utf-8")
    before = path.read_bytes()
    assert run(repo, "set", str(repo / "payload.json")) == 2
    message = capsys.readouterr().err
    assert "duplicate" in message and name in message
    assert path.read_bytes() == before
