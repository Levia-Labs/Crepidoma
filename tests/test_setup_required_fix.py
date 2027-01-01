import json
import os
import random
from pathlib import Path

import pytest
import required_tools
import setup_required
import setup_required_edit as edit
import setup_required_fix as fix

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "templates"


class FakeRun:
    def __init__(self, root: Path, code: int = 0):
        self.root, self.code, self.calls = root, code, []

    def __call__(self, args: list[str], cwd: Path) -> tuple[int, str]:
        self.calls.append(args)
        if not self.code:
            (cwd / "graphify-out").mkdir(exist_ok=True)
            (cwd / "graphify-out" / "graph.json").write_text("{}", encoding="utf-8")
        return self.code, "boom" if self.code else ""


@pytest.fixture(params=["", "nested dir/client"])
def root(request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(required_tools, "on_path", lambda _: True)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config"))
    path = tmp_path / "repo" / request.param
    (path / ".claude").mkdir(parents=True)
    return path


def settings(root: Path) -> Path:
    return root / ".claude" / "settings.json"


def test_adds_only_the_missing_keys_and_keeps_formatting(root: Path) -> None:
    before = (
        '{\r\n    "model": "m",\r\n    "enabledPlugins": {"a@b": true},\r\n'
        '    "env": {\r\n        "X": "1"\r\n    }\r\n}\r\n'
    )
    settings(root).write_bytes(before.encode())
    fix.fix(root, dry_run=False, run=FakeRun(root))
    after = settings(root).read_bytes().decode()
    data = json.loads(after)
    assert list(data) == ["model", "enabledPlugins", "env", "extraKnownMarketplaces"]
    assert data["enabledPlugins"] == {"a@b": True, "caveman@caveman": True}
    template = json.loads((TEMPLATE / "settings.json").read_text(encoding="utf-8"))
    assert data["extraKnownMarketplaces"] == {
        "caveman": template["extraKnownMarketplaces"]["caveman"]
    }
    assert '"env": {\r\n        "X": "1"\r\n    }' in after
    assert "\n" not in after.replace("\r\n", "")


@pytest.mark.parametrize("repo", ["JuliusBrussee/caveman", "someone/fork"])
def test_an_existing_marketplace_entry_is_never_merged_into(root: Path, repo: str) -> None:
    source = {"source": "github", "repo": repo}
    data = {"extraKnownMarketplaces": {"caveman": {"source": source}}}
    settings(root).write_text(json.dumps(data), encoding="utf-8")
    fix.fix(root, dry_run=False, run=FakeRun(root))
    assert (
        json.loads(settings(root).read_text(encoding="utf-8"))["extraKnownMarketplaces"]
        == (data["extraKnownMarketplaces"])
    )


def test_explicit_false_is_refused(root: Path) -> None:
    text = '{\n  "enabledPlugins": {\n    "caveman@caveman": false\n  }\n}\n'
    settings(root).write_text(text, encoding="utf-8")
    lines = fix.fix(root, dry_run=False, run=FakeRun(root))
    assert settings(root).read_text(encoding="utf-8") == text
    assert any("refused" in ln and ".claude/settings.json:3" in ln for ln in lines)


def test_creates_absent_settings_and_filters(root: Path) -> None:
    run = FakeRun(root)
    fix.fix(root, dry_run=False, run=run)
    assert json.loads(settings(root).read_text(encoding="utf-8"))["enabledPlugins"] == {
        "caveman@caveman": True
    }
    copied = (root / ".rtk" / "filters.toml").read_bytes()
    assert copied == (TEMPLATE / "rtk-filters.toml").read_bytes()
    assert run.calls == [list(required_tools.GRAPH_COMMAND)]


def test_existing_filters_are_never_replaced(root: Path) -> None:
    (root / ".rtk").mkdir()
    (root / ".rtk" / "filters.toml").write_text("[broken\n", encoding="utf-8")
    fix.fix(root, dry_run=False, run=FakeRun(root))
    assert (root / ".rtk" / "filters.toml").read_text(encoding="utf-8") == "[broken\n"


def test_dry_run_writes_and_runs_nothing(root: Path) -> None:
    run = FakeRun(root)
    lines = fix.fix(root, dry_run=True, run=run)
    assert not settings(root).exists() and not (root / ".rtk").exists() and not run.calls
    assert sum(ln.startswith("would ") for ln in lines) == 3


def test_without_graphify_nothing_runs(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(required_tools, "on_path", lambda _: False)
    run = FakeRun(root)
    fix.fix(root, dry_run=False, run=run)
    assert not run.calls


def test_failed_index_build_is_reported(root: Path) -> None:
    lines = fix.fix(root, dry_run=False, run=FakeRun(root, code=1))
    assert any("failed" in ln and "boom" in ln for ln in lines)


def test_user_settings_are_never_written(root: Path, tmp_path: Path) -> None:
    user = tmp_path / "config" / "settings.json"
    user.parent.mkdir()
    user.write_text("{}", encoding="utf-8")
    fix.fix(root, dry_run=False, run=FakeRun(root))
    assert user.read_text(encoding="utf-8") == "{}"


def test_a_failed_write_leaves_the_file_and_no_temp_file(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings(root).write_text('{"model": "m"}\n', encoding="utf-8")

    def refuse(*_: object) -> None:
        raise PermissionError("in use")

    monkeypatch.setattr(os, "replace", refuse)
    with pytest.raises(PermissionError):
        fix.fix(root, dry_run=False, run=FakeRun(root))
    assert settings(root).read_text(encoding="utf-8") == '{"model": "m"}\n'
    assert [p.name for p in settings(root).parent.iterdir()] == ["settings.json"]


def link_folder(link: Path, target: Path) -> None:
    """A directory link that needs no privilege: a junction on Windows, else a symlink."""
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


def test_settings_linked_outside_the_project_are_refused(root: Path, tmp_path: Path) -> None:
    outside = tmp_path / "shared"
    outside.mkdir()
    (outside / "settings.json").write_text("{}", encoding="utf-8")
    settings(root).parent.rmdir()
    link_folder(settings(root).parent, outside)
    lines = fix.fix(root, dry_run=False, run=FakeRun(root))
    assert (outside / "settings.json").read_text(encoding="utf-8") == "{}"
    assert any(ln.startswith("refused") and "outside" in ln for ln in lines)


def test_settings_linked_inside_the_project_are_written_through(root: Path) -> None:
    real = root / "config"
    real.mkdir()
    settings(root).parent.rmdir()
    link_folder(settings(root).parent, real)
    fix.fix(root, dry_run=False, run=FakeRun(root))
    assert "caveman@caveman" in (real / "settings.json").read_text(encoding="utf-8")


def test_cli_fix_prints_what_it_cannot_do(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(required_tools, "on_path", lambda _: False)
    assert setup_required.main([str(root), "--fix"]) == 1
    out = capsys.readouterr().out
    for command in ("cargo install", "rtk init -g", "uv tool install graphifyy", "graph:"):
        assert command in out


def random_object(rng: random.Random, depth: int = 0) -> dict:
    values = [1, "a}b{,", True, None, [1, {"k": "]"}], 'q"uote\\']
    out = {}
    for i in range(rng.randrange(4)):
        nested = depth < 2 and rng.random() < 0.4
        out[f"k{i}"] = random_object(rng, depth + 1) if nested else rng.choice(values)
    return out


@pytest.mark.parametrize("seed", range(200))
def test_add_inserts_one_member_and_changes_nothing_else(seed: int) -> None:
    rng = random.Random(seed)  # noqa: S311 - seeded test data, not cryptography
    data = random_object(rng)
    path, node = [], data
    while node and rng.random() < 0.6:
        key = rng.choice(list(node))
        if not isinstance(node[key], dict):
            break
        path.append(key)
        node = node[key]
    path += ["new", "deeper"][: rng.randrange(1, 3)]
    text = json.dumps(data, indent=rng.choice([None, 2, 4, "\t"]))
    if rng.random() < 0.5:
        text = text.replace("\n", "\r\n")
    result = edit.add(text, path, {"v": [1]})
    expected = json.loads(text)
    target = expected
    for key in path[:-1]:
        target = target.setdefault(key, {})
    target[path[-1]] = {"v": [1]}
    assert json.dumps(json.loads(result)) == json.dumps(expected)  # same keys, same order
    head = next(i for i, (a, b) in enumerate(zip(text, result, strict=False)) if a != b)
    tail = next(i for i, (a, b) in enumerate(zip(text[::-1], result[::-1], strict=False)) if a != b)
    empty_object_rewritten = "{}" in text
    assert empty_object_rewritten or head + tail >= len(text)


def test_add_refuses_an_existing_key_or_a_scalar_parent() -> None:
    for path in (["a"], ["a", "b"]):
        with pytest.raises(ValueError):
            edit.add('{"a": 1}', path, 2)
