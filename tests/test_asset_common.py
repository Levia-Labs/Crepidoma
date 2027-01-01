import random
import subprocess

import asset_common as ac
import pytest


def test_defaults_without_config_file(tmp_path):
    cfg = ac.load_config(tmp_path)
    assert cfg.roots == ("Assets",)
    assert "Library/PackageCache" in cfg.meta_roots
    assert cfg.mods_install == cfg.mods_source == cfg.mods_backups == ""
    assert cfg.third_party == ("Packages",)
    assert cfg.mods_keep == cfg.shader_words == ()


def test_config_table_overrides_defaults(tmp_path):
    text = '[asset]\nroots = ["Assets/Game/"]\nexclude = ["Assets/Game/Vendor"]\n'
    (tmp_path / "crepidoma.toml").write_text(text, encoding="utf-8")
    cfg = ac.load_config(tmp_path)
    assert cfg.roots == ("Assets/Game",)
    assert ac.excluded("Assets/Game/Vendor/a.png", cfg.exclude)
    assert not ac.excluded("Assets/Game/VendorNot/a.png", cfg.exclude)


@pytest.mark.parametrize("body", ['roots = "Assets"', "mods_source = 3", "rots = []"])
def test_config_rejects_wrong_type_and_unknown_key(tmp_path, body):
    (tmp_path / "crepidoma.toml").write_text(f"[asset]\n{body}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        ac.load_config(tmp_path)


def test_cap_never_exceeds_limits_for_any_input():
    rng = random.Random(7)  # noqa: S311
    for _ in range(300):
        lines = ["é" * rng.randint(0, 200) for _ in range(rng.randint(0, 60))]
        shown = ac.cap(lines)
        assert len(shown) <= 20
        assert len("\n".join(shown).encode("utf-8")) <= 1024
        if shown != lines:
            assert "--report" in shown[-1]


def test_emit_writes_full_report_inside_repo(tmp_path, monkeypatch, capsys):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    monkeypatch.chdir(tmp_path)
    lines = [f"line {i}" for i in range(50)]
    ac.emit(lines, "out/full.txt")
    assert (tmp_path / "out/full.txt").read_text(encoding="utf-8").splitlines() == lines
    assert len(capsys.readouterr().out.splitlines()) <= 20
    with pytest.raises(ValueError):
        ac.emit(lines, str(tmp_path.parent / "outside.txt"))
