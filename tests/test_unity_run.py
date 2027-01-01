import subprocess
from pathlib import Path

import pytest
import unity_common as common
import unity_platforms as platforms
import unity_run as run

X = "/x"  # invented paths are built from pieces

RESULTS = (
    '<test-run result="{result}" total="2" passed="{passed}" failed="{failed}" inconclusive="0" '
    'skipped="0" duration="1,5"><test-case fullname="Game.ATests.Breaks" result="{case}">'
    "<failure><message>Expected: 1\n  But was: 2</message></failure></test-case></test-run>"
)


@pytest.fixture
def game(tmp_path, monkeypatch):
    settings = tmp_path / "ProjectSettings"
    settings.mkdir()
    (settings / "ProjectVersion.txt").write_text("m_EditorVersion: 0000.0.0f0\n", encoding="utf-8")
    (tmp_path / "unity").write_text("", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return tmp_path


class Running:
    """A started editor on the fake launch: done at once, or never when it is to time out."""

    pid = 100

    def __init__(self, code, now):
        self.code, self.now = code, now

    def wait(self, timeout=None):
        if self.code == common.TIMED_OUT:
            self.now[0] += timeout
            raise subprocess.TimeoutExpired("editor", timeout)
        return self.code

    def poll(self):
        return None if self.code == common.TIMED_OUT else self.code

    def kill(self):
        self.code = -9


def value(command, flag):
    return command[command.index(flag) + 1]


def fake(game, *, code=0, log="", xml=None):
    seen = []
    now = [0.0]

    def launch(command, timeout):
        seen.append((command, timeout))
        Path(value(command, "-logFile")).write_text(log, encoding="utf-8")
        if xml is not None and "-testResults" in command:
            Path(value(command, "-testResults")).write_text(xml, encoding="utf-8")
        return code

    host = common.Host(
        env={"UNITY_EDITOR": str(game / "unity"), "XDG_CACHE_HOME": str(game / "cache")},
        platform="linux",
        home=game,
        launch=launch,
        spawn=lambda command: Running(launch(command, None), now),
        clock=lambda: now[0],
        run=lambda args, cwd=None, timeout=None: (0, ""),
    )
    return host, seen


def xml(failed=0):
    case = "Failed" if failed else "Passed"
    return RESULTS.format(result=case, passed=2 - failed, failed=failed, case=case)


def test_validate_quits_and_reports_ok(game, capsys):
    host, seen = fake(game)
    assert run.main(["validate"], host) == 0
    command, timeout = seen[0]
    assert {"-batchmode", "-nographics", "-quit"} <= set(command)
    assert value(command, "-projectPath") == str(game.resolve())
    assert timeout is None
    assert capsys.readouterr().out.startswith("compile=ok exit=0 errors=0")


def test_timeout_and_log_folder_come_from_config_or_argument(game):
    (game / "crepidoma.toml").write_text(
        '[unity]\ntimeout = 7\nlog_dir = "Out"\n', encoding="utf-8"
    )
    host, seen = fake(game, code=common.TIMED_OUT)
    run.main(["validate"], host)
    first = host.clock()
    run.main(["validate", "--timeout", "9"], host)
    assert (first, host.clock() - first, len(seen)) == (7, 9, 2)
    assert (game / "Out" / "validate.log").is_file()


def test_a_log_outside_the_repo_is_refused(game, monkeypatch):
    monkeypatch.setattr(run.path_guard, "toplevel", lambda: game.resolve())
    host, seen = fake(game)
    assert run.main(["validate", "--log", str(game.parent / "x.log")], host) == 2
    assert not seen


def test_validate_fails_on_compiler_errors(game, capsys):
    line = "Assets/A.cs(1,1): error CS1002: ; expected"
    host, _ = fake(game, log=f"noise\n{line}\n{line}\n")
    assert run.main(["validate"], host) == 1
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("compile=fail exit=0 errors=1") and out[1] == line


@pytest.mark.parametrize(("mode", "platform"), [("edit", "EditMode"), ("play", "PlayMode")])
def test_test_run_uses_unitys_own_runner(game, capsys, mode, platform):
    host, seen = fake(game, xml=xml())
    assert run.main(["test", "--mode", mode, "--filter", "A;B"], host) == 0
    command = seen[0][0]
    assert value(command, "-testPlatform") == platform
    assert value(command, "-testFilter") == "A;B"
    assert "-runTests" in command and "-quit" not in command
    assert capsys.readouterr().out.startswith("tests=ok total=2")


def test_failures_are_named(game, capsys):
    host, _ = fake(game, code=2, xml=xml(failed=1))
    assert run.main(["test"], host) == 1
    out = capsys.readouterr().out
    assert "FAIL Game.ATests.Breaks: Expected: 1 | But was: 2" in out


def test_stale_results_are_removed_and_missing_results_show_errors(game, capsys):
    host, _ = fake(game, code=1, log="Scripts have compiler errors\n")
    results = common.scratch(host, game.resolve()) / "logs" / "edit-results.xml"
    results.parent.mkdir(parents=True)
    results.write_text(xml(), encoding="utf-8")
    assert run.main(["test"], host) == 1
    out = capsys.readouterr().out
    assert "results=missing" in out and "Scripts have compiler errors" in out


def test_clean_results_with_a_bad_exit_code_fail(game, capsys):
    host, _ = fake(game, code=3, xml=xml())
    assert run.main(["test"], host) == 1
    assert capsys.readouterr().out.startswith("tests=fail")


def test_timeout_is_named(game, capsys):
    host, _ = fake(game, code=common.TIMED_OUT)
    assert run.main(["validate", "--timeout", "5"], host) == 1
    assert "timed out after 5s" in capsys.readouterr().out


def test_open_editor_means_not_now(game, capsys):
    host, seen = fake(game)
    host.run = lambda args, cwd=None: (0, f"7 {X}/Editor/Unity -projectPath {game.resolve()}\n")
    assert run.main(["validate"], host) == 3
    assert not seen and "pid=7" in capsys.readouterr().out


def test_execute_prints_tagged_lines_and_passes_extra_args(game, capsys):
    (game / "crepidoma.toml").write_text('[unity]\nexecute_tags = ["[build]"]\n', encoding="utf-8")
    host, seen = fake(game, log="[build] done\nother\n[mine] hi\n")
    argv = ["execute", "--method", "Game.Build.Run", "--tag", "[mine]", "--", "-out", "a b"]
    assert run.main(argv, host) == 0
    command = seen[0][0]
    assert value(command, "-executeMethod") == "Game.Build.Run"
    assert command[-2:] == ["-out", "a b"] and "-quit" in command
    out = capsys.readouterr().out
    assert "[build] done" in out and "[mine] hi" in out and "other" not in out


def test_execute_gui_and_no_quit(game):
    host, seen = fake(game)
    run.main(["execute", "--method", "A.B", "--gui"], host)
    run.main(["execute", "--method", "A.B", "--no-quit"], host)
    assert not {"-batchmode", "-quit", "-nographics"} & set(seen[0][0])
    assert "-batchmode" in seen[1][0] and "-quit" not in seen[1][0]


def test_player_mode_writes_settings(game):
    host, seen = fake(game, xml=xml())
    assert run.main(["test", "--mode", "player", "--backend", "IL2CPP"], host) == 0
    command = seen[0][0]
    assert value(command, "-testPlatform") == "StandaloneLinux64"
    assert value(command, "-buildTarget") == "Linux64"
    assert "IL2CPP" in Path(value(command, "-testSettingsFile")).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "option", [["--backend", "IL2CPP"], ["--platform", "Android"], ["--player-timeout", "5"]]
)
@pytest.mark.parametrize("mode", [[], ["--mode", "play"]])
def test_player_options_need_player_mode(game, capsys, mode, option):
    host, seen = fake(game, xml=xml())
    assert run.main(["test", *mode, *option], host) == 2 and not seen
    assert "--mode player" in capsys.readouterr().out


def test_missing_editor_names_the_argument(game, capsys):
    host, seen = fake(game)
    host.env = {"UNITY_EDITOR": str(game / "gone")}
    assert run.main(["validate"], host) == 2
    assert not seen and "editor=missing" in capsys.readouterr().out


def test_player_helpers(tmp_path):
    assert platforms.build_target("Custom") == "Custom"
    log = tmp_path / "p.log"
    assert platforms.build_line(log) is None
    log.write_text("Build completed with a result of 'Succeeded'\n", encoding="utf-8")
    assert platforms.build_line(log).endswith("'Succeeded'")
    assert platforms.host_platform("darwin") == "StandaloneOSX"


def test_a_refused_run_leaves_no_older_results_to_report(game, capsys):
    host, _ = fake(game, xml=xml())
    assert run.main(["test"], host) == 0
    assert run.unity_report.main([], host) == 0
    host.run = lambda args, cwd=None: (0, f"7 {X}/Editor/Unity -projectPath {game.resolve()}\n")
    assert run.main(["test"], host) == 3
    assert run.unity_report.main([], host) == 1


WRAPPER = (
    "System.Reflection.TargetInvocationException: "
    "Exception has been thrown by the target of an invocation."
)
INNER = "System.InvalidOperationException: boom"
FRAME = "  at Game.Build.Run () [0x00000] in <0>:0 "
THREW = "executeMethod method Game.Build.Run threw exception."


@pytest.mark.parametrize(
    "lines",
    [
        [THREW, f"{WRAPPER} ---> {INNER}", FRAME],
        [THREW, WRAPPER, f" ---> {INNER}", FRAME, "--- End of inner exception stack trace ---"],
        [INNER, FRAME, "", THREW],
    ],
)
def test_a_method_that_threw_says_what_and_where(game, capsys, lines):
    host, _ = fake(game, log="\n".join(["OldException: earlier", "noise", *lines]) + "\n")
    assert run.main(["execute", "--method", "Game.Build.Run"], host) == 1
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("execute=fail")
    assert out[1:3] == [INNER, FRAME.strip()]


def test_a_threw_line_without_details_is_still_shown(game, capsys):
    host, _ = fake(game, code=1, log=f"{THREW}\n")
    assert run.main(["execute", "--method", "Game.Build.Run"], host) == 1
    assert THREW in capsys.readouterr().out
