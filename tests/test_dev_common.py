"""Shared plumbing of the docker: and dev: tools."""

import random
import subprocess

import dev_common as common
import pytest


def repo(path):
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=path, check=True)
    return path


@pytest.mark.parametrize("layout", ["", "services/web app"])
def test_locate_dir_finds_the_one_folder_at_any_depth(tmp_path, layout):
    top = repo(tmp_path)
    target = top / layout
    target.mkdir(parents=True, exist_ok=True)
    (target / "compose.yaml").write_text("services: {}\n", encoding="utf-8")
    assert common.locate_dir(top, ("compose.yaml",), "--file") == target.resolve()


def test_locate_dir_refuses_none_and_several(tmp_path):
    top = repo(tmp_path)
    with pytest.raises(common.UsageError, match="--file"):
        common.locate_dir(top, ("compose.yaml",), "--file")
    for name in ("one", "two"):
        (top / name).mkdir()
        (top / name / "compose.yaml").write_text("", encoding="utf-8")
    with pytest.raises(common.UsageError, match="one, two"):
        common.locate_dir(top, ("compose.yaml",), "--file")


def test_section_reads_nested_tables(tmp_path):
    (tmp_path / "crepidoma.toml").write_text('[dev.smoke]\nbase = "x"\n', encoding="utf-8")
    assert common.section(tmp_path, "dev", "smoke") == {"base": "x"}
    assert common.section(tmp_path, "dev", "env") == {}
    assert common.section(tmp_path, "docker") == {}


def test_emit_is_bounded_and_keeps_the_verdict(tmp_path, capsys):
    rng = random.Random(1)  # noqa: S311
    for _ in range(100):
        lines = ["\u017c\U0001f600x" * rng.randint(0, 120) for _ in range(rng.randint(0, 60))]
        lines.append("verdict: FAIL")
        common.emit(lines)
        out = capsys.readouterr().out
        assert len(out.splitlines()) <= 20
        assert len(out.encode("utf-8")) <= 1024
        assert out.splitlines()[-1] == "verdict: FAIL"


def test_emit_writes_everything_to_the_report_and_strips_control_codes(tmp_path, capsys):
    lines = [f"\x1b[31mline {n}\x07" for n in range(50)]
    common.emit(lines, str(tmp_path / "out" / "r.txt"), keep="tail")
    out = capsys.readouterr().out
    assert "\x1b" not in out and "line 49" in out and "line 0\n" not in out
    assert len((tmp_path / "out" / "r.txt").read_text(encoding="utf-8").splitlines()) == 50


def test_run_main_maps_usage_errors_to_2(capsys):
    def boom():
        raise common.UsageError("pass --x")

    assert common.run_main(boom) == 2
    assert "pass --x" in capsys.readouterr().err
