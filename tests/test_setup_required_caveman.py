import json
from pathlib import Path

import pytest
import required_tools
import setup_required
import setup_required_fix as fix

OWN, VENDORED = "caveman@caveman", "caveman@studio-local"


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(required_tools, "on_path", lambda _: True)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config"))
    path = tmp_path / "game client"
    (path / ".claude").mkdir(parents=True)
    return path


def enable(root: Path, plugins: object, name: str = "settings.json", **more: object) -> None:
    text = json.dumps({"enabledPlugins": plugins, **more}, indent=2)
    (root / ".claude" / name).write_text(text, encoding="utf-8")


def install(root: Path, *plugins: str) -> None:
    registry = root.parent / "config" / "plugins" / "installed_plugins.json"
    registry.parent.mkdir(parents=True, exist_ok=True)
    data = {"version": 2, "plugins": {name: [{"scope": "user"}] for name in plugins}}
    registry.write_text(json.dumps(data), encoding="utf-8")


def found(root: Path, **kwargs: object) -> str:
    return "; ".join(f"{p.part} -> {p.repair}" for p in check(root, **kwargs))


def check(root: Path, **kwargs: object) -> list:
    return required_tools.check(root, **kwargs)["caveman"]


def snapshot(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_a_vendored_caveman_counts_and_is_named(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    enable(root, {OWN: False, VENDORED: True})
    install(root, VENDORED)
    assert check(root) == []
    setup_required.main([str(root)])
    (line,) = [ln for ln in capsys.readouterr().out.splitlines() if "caveman" in ln]
    assert line.startswith("ok") and VENDORED in line
    before = (root / ".claude" / "settings.json").read_bytes()
    assert not any("settings.json" in ln for ln in fix.fix(root, dry_run=True))
    assert (root / ".claude" / "settings.json").read_bytes() == before


def test_local_settings_switch_the_only_one_off(root: Path) -> None:
    enable(root, {VENDORED: True})
    enable(root, {VENDORED: False}, "settings.local.json")
    install(root, VENDORED)
    assert ".claude/settings.local.json:3" in found(root)
    assert check(root, ci=True) == []


def test_enabled_but_not_installed_names_the_install_task(root: Path) -> None:
    enable(root, {VENDORED: True})
    install(root, "other@x")
    assert "not installed -> task claude:skills:setup" in found(root)
    (root.parent / "config" / "plugins" / "installed_plugins.json").unlink()
    assert "not installed" in found(root)
    assert check(root, ci=True) == []


def test_an_unknown_registry_format_is_not_a_finding(root: Path) -> None:
    enable(root, {OWN: True})
    install(root)
    registry = root.parent / "config" / "plugins" / "installed_plugins.json"
    registry.write_text("[]", encoding="utf-8")
    assert check(root) == []


def test_ci_output_says_committed_settings_only(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    enable(root, {OWN: True})
    setup_required.main([str(root), "--ci"])
    out = capsys.readouterr().out
    assert "committed settings only" in out and "installed" in out.splitlines()[0]


@pytest.mark.parametrize("value", ['"x"', "[]", "null"])
@pytest.mark.parametrize("key", ["enabledPlugins", "extraKnownMarketplaces"])
@pytest.mark.parametrize("name", ["settings.json", "settings.local.json"])
def test_a_non_object_is_an_error_naming_the_line(
    root: Path, name: str, key: str, value: str, capsys: pytest.CaptureFixture[str]
) -> None:
    (root / ".claude" / name).write_text(f'{{\n  "{key}": {value}\n}}\n', encoding="utf-8")
    before = snapshot(root)
    for arguments in ([str(root)], [str(root), "--fix"]):
        assert setup_required.main(arguments) == 2
        assert f"{name}:2: {key} is not an object" in capsys.readouterr().err.replace("\\", "/")
    with pytest.raises(required_tools.Unreadable):
        fix.fix(root, dry_run=False)
    assert snapshot(root) == before
