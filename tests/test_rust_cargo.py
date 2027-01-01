"""cargo wrappers: brief receipts, and a run that looked at nothing never passes.

The cargo output here is written by hand after the documented formats: no Rust toolchain was
available, so none of it is recorded from a real run.
"""

import json
import subprocess
from pathlib import Path

import pytest
import rust_cargo
import rust_report


def make_workspace(top: Path, where: str, members: tuple[str, ...] = ()) -> Path:
    subprocess.run(["git", "init", "-q", str(top)], check=True)
    root = top / where
    (root / "src").mkdir(parents=True)
    head = "[workspace]\n" if members else "[package]\n"
    (root / "Cargo.toml").write_text(head, encoding="utf-8")
    (root / "src" / "lib.rs").write_text("\n", encoding="utf-8")
    for member in members:
        (root / member).mkdir()
        (root / member / "Cargo.toml").write_text("[package]\n", encoding="utf-8")
    return root


class Fake:
    def __init__(self, *results: tuple[int, str, str]):
        self.results = list(results)
        self.calls: list[tuple[list[str], str]] = []

    def __call__(self, command, **options):
        self.calls.append((command, str(options["cwd"])))
        code, out, err = self.results.pop(0)
        return subprocess.CompletedProcess(command, code, out, err)


def artifact(name: str, executable: str | None = None) -> str:
    return json.dumps(
        {"reason": "compiler-artifact", "target": {"name": name}, "executable": executable}
    )


def diagnostic(level: str, text: str, line: int = 3) -> str:
    span = {"file_name": "src/lib.rs", "line_start": line, "is_primary": True}
    message = {"level": level, "message": text, "spans": [span]}
    return json.dumps({"reason": "compiler-message", "message": message})


def run(monkeypatch, cwd: Path, argv: list[str], *results) -> tuple[int, Fake]:
    monkeypatch.chdir(cwd)
    fake = Fake(*results)
    return rust_cargo.main([*argv, "--cargo", "cargo"], run=fake), fake


@pytest.mark.parametrize(
    "where,members", [(".", ()), ("native/My Crates", ("one", "two")), ("engine", ("core",))]
)
def test_finds_the_workspace_in_any_layout(tmp_path, monkeypatch, where, members):
    root = make_workspace(tmp_path / "a repo", where, members)
    code, fake = run(monkeypatch, tmp_path / "a repo", ["check"], (0, artifact("x"), ""))
    assert code == 0
    assert fake.calls[0][1] == str(root.resolve())
    assert {"check", "--workspace", "--all-targets"} <= set(fake.calls[0][0])


def test_separate_crates_need_a_choice(tmp_path, monkeypatch, capsys):
    make_workspace(tmp_path, "one")
    (tmp_path / "two").mkdir()
    (tmp_path / "two" / "Cargo.toml").write_text("[package]\n", encoding="utf-8")
    code, fake = run(monkeypatch, tmp_path, ["check"])
    assert code == 2 and not fake.calls
    assert "--workspace" in capsys.readouterr().err
    code, fake = run(monkeypatch, tmp_path, ["check", "--workspace", "two"], (0, artifact("x"), ""))
    assert code == 0 and fake.calls[0][1].endswith("two")


def test_check_counts_and_lists_errors_once(tmp_path, monkeypatch, capsys):
    make_workspace(tmp_path, ".")
    out = "\n".join(
        [
            diagnostic("error", "mismatched types"),
            diagnostic("error", "mismatched types"),
            diagnostic("warning", "unused ünïcode ☃", 9),
            diagnostic("error", "aborting due to 1 previous error"),
        ]
    )
    code, _ = run(monkeypatch, tmp_path, ["check"], (101, out, ""))
    printed = capsys.readouterr().out
    assert code == 1
    assert "1 error, 1 warning" in printed
    assert "src/lib.rs:3: error: mismatched types" in printed


def test_clippy_fails_on_warnings_unless_allowed(tmp_path, monkeypatch):
    make_workspace(tmp_path, ".")
    out = artifact("x") + "\n" + diagnostic("warning", "needless return")
    assert run(monkeypatch, tmp_path, ["clippy"], (0, out, ""))[0] == 1
    assert run(monkeypatch, tmp_path, ["clippy", "--allow-warnings"], (0, out, ""))[0] == 0
    assert run(monkeypatch, tmp_path, ["check"], (0, out, ""))[0] == 0
    assert run(monkeypatch, tmp_path, ["check", "--deny-warnings"], (0, out, ""))[0] == 1


@pytest.mark.parametrize("command", ["check", "clippy", "build"])
def test_nothing_compiled_is_a_failure(tmp_path, monkeypatch, command):
    make_workspace(tmp_path, ".")
    assert run(monkeypatch, tmp_path, [command], (0, "", ""))[0] == 1


def test_manifest_errors_are_shown(tmp_path, monkeypatch, capsys):
    make_workspace(tmp_path, ".")
    err = "error: failed to parse manifest at `x`\n"
    assert run(monkeypatch, tmp_path, ["build"], (101, "", err))[0] == 1
    assert "failed to parse manifest" in capsys.readouterr().out


RESULT = "test result: {} {} passed; {} failed; {} ignored; 0 measured; 0 filtered out\n"


def test_test_sums_counts_and_names_failures(tmp_path, monkeypatch, capsys):
    make_workspace(tmp_path, ".")
    out = (
        "test a::ok ... ok\ntest a::broken ... FAILED\n"
        "thread 'a::broken' panicked at src/lib.rs:7:5:\n"
        + RESULT.format("FAILED.", 2, 1, 0)
        + RESULT.format("ok.", 3, 0, 1)
    )
    code, fake = run(monkeypatch, tmp_path, ["test"], (101, out, ""))
    printed = capsys.readouterr().out
    assert code == 1 and "--no-fail-fast" in fake.calls[0][0]
    assert "5 passed, 1 failed, 1 ignored" in printed
    assert "a::broken" in printed and "src/lib.rs:7:5" in printed


@pytest.mark.parametrize("out", ["", RESULT.format("ok.", 0, 0, 0), RESULT.format("ok.", 0, 0, 4)])
def test_zero_tests_run_is_a_failure(tmp_path, monkeypatch, capsys, out):
    make_workspace(tmp_path, ".")
    assert run(monkeypatch, tmp_path, ["test"], (0, out, ""))[0] == 1
    assert "no tests ran" in capsys.readouterr().out


def test_extra_arguments_reach_cargo(tmp_path, monkeypatch):
    make_workspace(tmp_path, ".")
    argv = ["test", "--release", "--", "name", "--", "--nocapture"]
    monkeypatch.chdir(tmp_path)
    fake = Fake((0, RESULT.format("ok.", 1, 0, 0), ""))
    assert rust_cargo.main(["--cargo", "cargo", *argv], run=fake) == 0
    assert fake.calls[0][0][-3:] == ["name", "--", "--nocapture"]
    assert "--release" in fake.calls[0][0]


def test_fmt_check_lists_files_and_fmt_rewrites(tmp_path, monkeypatch, capsys):
    root = make_workspace(tmp_path, "crate dir")
    diff = f"Diff in {root.resolve() / 'src' / 'lib.rs'}:1:\n-a\n+b\n"
    assert run(monkeypatch, tmp_path, ["fmt-check"], (1, diff + diff, ""))[0] == 1
    assert "1 file needs formatting\n  src/lib.rs\n" in capsys.readouterr().out
    code, fake = run(monkeypatch, tmp_path, ["fmt"], (1, diff, ""), (0, "", ""))
    assert code == 1 and "--check" not in fake.calls[1][0]
    assert "rewrote 1 file" in capsys.readouterr().out
    assert run(monkeypatch, tmp_path, ["fmt-check"], (0, "", ""))[0] == 0


def test_fmt_over_no_sources_is_a_failure(tmp_path, monkeypatch):
    root = make_workspace(tmp_path, ".")
    (root / "src" / "lib.rs").unlink()
    assert run(monkeypatch, tmp_path, ["fmt-check"], (0, "", ""))[0] == 1


def test_missing_cargo_is_a_usage_error(tmp_path, monkeypatch, capsys):
    make_workspace(tmp_path, ".")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CARGO", raising=False)
    monkeypatch.setattr(rust_cargo.shutil, "which", lambda name, path=None: None)
    assert rust_cargo.main(["check"]) == 2
    assert "--cargo" in capsys.readouterr().err


def test_receipts_stay_short_and_the_report_is_full(tmp_path, monkeypatch, capsys):
    make_workspace(tmp_path, ".")
    out = "\n".join(diagnostic("error", f"problem {n} " + "x" * 300, n) for n in range(60))
    report = tmp_path / "full.txt"
    assert run(monkeypatch, tmp_path, ["check", "--report", str(report)], (101, out, ""))[0] == 1
    printed = capsys.readouterr().out
    assert len(printed.splitlines()) <= 20 and len(printed.encode()) <= 1024
    assert "problem 59" in report.read_text(encoding="utf-8")


@pytest.mark.parametrize("seed", range(20))
def test_test_totals_equal_the_sum_of_the_parts(seed):
    parts = [((seed * n) % 7, (seed + n) % 3, n % 2) for n in range(1, 6)]
    text = "".join(RESULT.format("ok.", *part) for part in parts)
    assert rust_report.test_totals(text) == tuple(map(sum, zip(*parts, strict=True)))


@pytest.mark.parametrize("configured", ["gone", "native/src"])
def test_a_wrong_configured_root_has_no_fallback(tmp_path, monkeypatch, capsys, configured):
    make_workspace(tmp_path, "native", ("one",))
    (tmp_path / "crepidoma.toml").write_text(f'[roots]\nrust = "{configured}"\n', encoding="utf-8")
    code, fake = run(monkeypatch, tmp_path, ["check"])
    assert code == 2 and not fake.calls
    assert "[roots] rust" in capsys.readouterr().err
