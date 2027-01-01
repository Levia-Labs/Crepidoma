"""web_run: package manager and script discovery, and the bounded result."""

import json
import random
import subprocess
import sys
from pathlib import Path

import pytest
import web_run

DRIVE = "C:"  # invented paths are built from pieces

SCRIPTS = {"test": "runner", "typecheck": "checker", "build": "builder"}


def project(folder: Path, lock: str | None = "package-lock.json", **extra) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    data = {"name": "game-site", "scripts": SCRIPTS, **extra}
    (folder / "package.json").write_text(json.dumps(data), encoding="utf-8")
    if lock:
        (folder / lock).write_text("", encoding="utf-8")
    return folder


class Fake:
    def __init__(self, code: int = 0, output: str = "Tests  3 passed (3)") -> None:
        self.code, self.output, self.calls = code, output, []

    def install(self, monkeypatch) -> "Fake":
        def execute(command, cwd, timeout):
            self.calls.append((command, cwd))
            return self.code, self.output

        monkeypatch.setattr(web_run, "execute", execute)
        monkeypatch.setattr(web_run.shutil, "which", lambda name: name)
        return self


@pytest.fixture(params=[".", "sub project/front end"])
def root(request, tmp_path, monkeypatch) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)
    return project(tmp_path / request.param)


@pytest.mark.parametrize(
    ("lock", "command"),
    [
        ("package-lock.json", ["npm", "run", "test", "--", "-x"]),
        ("pnpm-lock.yaml", ["pnpm", "run", "test", "-x"]),
        ("yarn.lock", ["yarn", "run", "test", "-x"]),
        ("bun.lock", ["bun", "run", "test", "-x"]),
    ],
)
def test_the_lockfile_picks_the_manager(tmp_path, monkeypatch, lock, command):
    monkeypatch.chdir(project(tmp_path, lock))
    fake = Fake().install(monkeypatch)
    assert web_run.main(["test", "--", "-x"]) == 0
    assert fake.calls == [(command, tmp_path.resolve())]


def test_workspace_lockfile_above_the_project(tmp_path, monkeypatch):
    project(tmp_path, "pnpm-lock.yaml")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.chdir(project(tmp_path / "packages" / "ui", None))
    fake = Fake().install(monkeypatch)
    assert web_run.main(["build"]) == 0
    assert fake.calls[0][0] == ["pnpm", "run", "build"]


def test_two_lockfiles_need_a_choice(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(project(tmp_path))
    (tmp_path / "yarn.lock").write_text("", encoding="utf-8")
    Fake().install(monkeypatch)
    assert web_run.main(["test"]) == 2
    assert "--manager" in capsys.readouterr().err
    assert web_run.main(["test", "--manager", "yarn"]) == 0
    project(tmp_path, packageManager="yarn@4.0.0")
    assert web_run.main(["test"]) == 0


def test_missing_lockfile_or_script_is_a_usage_error(tmp_path, monkeypatch, capsys):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.chdir(project(tmp_path, None))
    Fake().install(monkeypatch)
    assert web_run.main(["test"]) == 2
    assert "lockfile" in capsys.readouterr().err
    assert web_run.main(["test", "--manager", "npm", "--script", "e2e"]) == 2
    assert "build, test, typecheck" in capsys.readouterr().err


def test_project_argument_and_configured_script(root, tmp_path, monkeypatch, capsys):
    (tmp_path / "crepidoma.toml").write_text('[web]\ntypes_script = "build"\n', encoding="utf-8")
    fake = Fake().install(monkeypatch)
    assert web_run.main(["types", "--project", str(root)]) == 0
    assert fake.calls[0][0] == ["npm", "run", "build"]
    assert capsys.readouterr().out.startswith("ok npm run build")


def test_failure_summary_is_bounded_and_report_is_full(root, tmp_path, monkeypatch, capsys):
    noise = "\n".join(f"line {n} " + "é" * 300 for n in range(500))
    Fake(1, f"src/a.ts(1,1): error TS2322: bad\n{noise}\nlast words").install(monkeypatch)
    assert web_run.main(["types", "--report", str(tmp_path / "log.txt")]) == 1
    out = capsys.readouterr().out
    assert len(out.splitlines()) <= 20 and len(out.encode()) <= 1024
    assert out.startswith("fail npm run typecheck: exit 1")
    assert "TS2322" in out and "last words" in out
    assert "line 499" in (tmp_path / "log.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "output",
    ["No test files found, exiting with code 0", "No tests found", "# tests 0\n# pass 0"],
)
def test_a_run_without_tests_is_not_a_pass(root, monkeypatch, capsys, output):
    Fake(0, output).install(monkeypatch)
    assert web_run.main(["test"]) == 1
    assert "no tests" in capsys.readouterr().out


@pytest.mark.parametrize("seed", range(100))
def test_batch_shims_never_get_shell_metacharacters(seed):
    rng = random.Random(seed)  # noqa: S311
    word = "".join(rng.choice('ab-= &|<>^%!"\n') for _ in range(rng.randint(1, 8)))
    try:
        web_run.check_args(f"{DRIVE}/x/npm.CMD", [word])
    except ValueError:
        return
    assert not set(word) & set('&|<>^%!"\n')


def test_execute_captures_output_and_stops_on_timeout(tmp_path):
    code, output = web_run.execute([sys.executable, "-c", "print('hi')"], tmp_path, 60)
    assert (code, output.strip()) == (0, "hi")
    sleeper = [sys.executable, "-c", "import time; time.sleep(60)"]
    code, output = web_run.execute(sleeper, tmp_path, 1)
    assert code != 0 and "timed out" in output


@pytest.mark.parametrize(
    "output",
    [
        "  0 passing (3ms)",
        "  0 passing (3ms)\n  2 pending",
        "0 specs, 0 failures",
        "No specs found",
        " Test Files  1 skipped (1)\n      Tests  2 skipped (2)",
        "      Tests  no tests",
        "Tests:       2 skipped, 2 total",
        "Tests:       0 total",
        "\u2139 tests 0\n\u2139 pass 0",
        "1..0\n# skip",
        "TOTAL: 0 SUCCESS",
        "Chrome: Executed 0 of 0 SUCCESS",
        " 0 pass\n 0 fail\nRan 0 tests across 1 files.",
    ],
)
def test_empty_runs_of_common_runners_are_not_ok(root, monkeypatch, capsys, output):
    Fake(0, output).install(monkeypatch)
    assert web_run.main(["test"]) == 1
    assert "no tests" in capsys.readouterr().out


@pytest.mark.parametrize(
    "output",
    [
        "  10 passing (3ms)",
        "Tests:       2 skipped, 8 passed, 10 total",
        "      Tests  3 passed | 2 skipped (5)",
        "\u2139 tests 10\n\u2139 pass 10",
        "1..4\nok 1",
        "Executed 20 of 20 SUCCESS",
        "40 specs, 0 failures",
    ],
)
def test_runs_with_tests_stay_ok(root, monkeypatch, output):
    Fake(0, output).install(monkeypatch)
    assert web_run.main(["test"]) == 0


def test_a_duplicate_key_in_package_json_is_named(tmp_path):
    text = '{"scripts": {"test": "a", "test": "b"}}'
    (tmp_path / "package.json").write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate key 'test'"):
        web_run.package(tmp_path)
