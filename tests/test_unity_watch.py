import random
import subprocess
from pathlib import Path

import pytest
import unity_common as common
import unity_procs
import unity_run as run

ROOT_PID = 100


@pytest.fixture
def game(tmp_path, monkeypatch):
    project = tmp_path / "games here" / "client"
    (project / "ProjectSettings").mkdir(parents=True)
    (project / "ProjectSettings" / "ProjectVersion.txt").write_text(
        "m_EditorVersion: 0000.0.0f0\n", encoding="utf-8"
    )
    (project / "unity").write_text("", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    monkeypatch.chdir(project)
    return project


class Editor:
    """A fake editor process on a fake clock; `grows` and `busy` say what each poll shows."""

    pid = ROOT_PID

    def __init__(self, log, *, grows=0, busy=0, lasts=10_000, table=True):
        self.log, self.grows, self.busy, self.lasts = log, grows, busy, lasts
        self.table, self.now, self.polls, self.code = table, 0.0, 0, None
        self.killed: list[int] = []
        self.commands: list[list[str]] = []

    def wait(self, timeout=None):
        if self.code is None:
            self.now += timeout
            self.polls += 1
            if self.polls <= self.grows:
                with self.log.open("a", encoding="utf-8") as handle:
                    handle.write(f"importing {self.polls}\n")
            if self.now >= self.lasts:
                self.code = 0
        if self.code is None:
            raise subprocess.TimeoutExpired("editor", timeout)
        return self.code

    def poll(self):
        return self.code

    def kill(self):
        self.killed.append(self.pid)
        self.code = -9

    def run(self, args, cwd=None, timeout=None):
        self.commands.append(args)
        if not self.table:
            return 1, "no"
        seconds = min(self.polls, self.busy) * 100
        stale = self.polls * 100
        # (pid, parent, age in seconds or None, processor seconds). 555 is older than the root and
        # kept its dead parent's id, which the root now has; 557 has no readable start.
        rows = [
            (ROOT_PID, 1, 600, 1),
            (101, ROOT_PID, 599, seconds),
            (102, 101, 540, 0),
            (999, 1, 9000, 540),
            (555, ROOT_PID, 86400, stale),
            (556, 555, 500, 0),
            (557, ROOT_PID, None, stale),
        ]
        if args[0] == "ps":
            return 0, "".join(
                f"{pid} {parent} {'-' if age is None else clock(age)} {clock(cpu)}\n"
                for pid, parent, age, cpu in rows
            )
        header = '"ProcessId","ParentProcessId","KernelModeTime","UserModeTime","Started"\n'
        return 0, header + "".join(
            f'"{pid}","{parent}","0","{cpu * 10_000_000}",'
            f'"{"" if age is None else (100_000 - age) * 10_000_000}"\n'
            for pid, parent, age, cpu in rows
        )


def clock(seconds):
    return f"{seconds // 60}:{seconds % 60:02d}"


def start(game, platform="linux", **behaviour):
    log = game / "Out" / "validate.log"
    editor = Editor(log, **behaviour)
    launched = []

    def spawn(command):
        log.write_text("loading\nfirst\nlast words é ☃\n", encoding="utf-8")
        return editor

    def launch(command, timeout):
        launched.append(command)
        Path(command[command.index("-logFile") + 1]).write_text("", encoding="utf-8")
        return 0

    host = common.Host(
        env={"UNITY_EDITOR": str(game / "unity"), "XDG_CACHE_HOME": str(game / "cache")},
        platform=platform,
        home=game,
        run=editor.run,
        launch=launch,
        spawn=spawn,
        kill=editor.killed.append,
        clock=lambda: editor.now,
    )
    return host, editor, launched


def validate(host, *args):
    return run.main(["validate", "--log-dir", "Out", *args], host)


def test_a_silent_editor_is_stalled_and_only_its_own_tree_ends(game, capsys):
    host, editor, _ = start(game)
    assert validate(host, "--stall", "60") == 4
    out = capsys.readouterr().out
    assert out.startswith("stalled after=60s") and "last words é ☃" in out
    assert sorted(editor.killed) == [ROOT_PID, 101, 102]
    assert 60 <= editor.now <= 90


@pytest.mark.parametrize("platform", ["linux", "darwin", "win32"])
@pytest.mark.parametrize("limit", [["--stall", "60"], ["--timeout", "60"]])
def test_only_children_born_after_their_parent_are_ended(game, platform, limit):
    host, editor, launched = start(game, platform)
    assert validate(host, *limit) == (4 if limit[0] == "--stall" else 1)
    assert sorted(editor.killed) == [ROOT_PID, 101, 102] and launched == []
    assert not any(command[0] == "taskkill" for command in editor.commands)


@pytest.mark.parametrize("sign", ["grows", "busy"])
def test_a_growing_log_or_processor_time_is_not_a_stall(game, sign):
    host, editor, _ = start(game, lasts=600, **{sign: 10_000})
    assert validate(host, "--stall", "60") == 0
    assert editor.killed == []


def test_without_process_times_nothing_is_called_stalled(game, capsys):
    host, editor, _ = start(game, table=False)
    assert validate(host, "--stall", "60", "--timeout", "300") == 1
    assert "timed out after 300s" in capsys.readouterr().out
    assert editor.killed == [ROOT_PID]


def test_an_interrupt_ends_the_editor_it_started(game):
    host, editor, _ = start(game)

    def interrupted(timeout=None):
        raise KeyboardInterrupt

    editor.wait, first = interrupted, editor.kill
    editor.kill = lambda: (setattr(editor, "wait", lambda timeout=None: 0), first())
    with pytest.raises(KeyboardInterrupt):
        validate(host, "--stall", "60")
    assert ROOT_PID in editor.killed


def test_the_limit_is_off_unless_given_and_for_windowed_runs(game, capsys):
    host, _, launched = start(game)
    assert validate(host) == 0
    (game / "crepidoma.toml").write_text("[unity]\nstall = 60\n", encoding="utf-8")
    method = ["execute", "--method", "A.B", "--gui", "--log-dir", "Out"]
    assert run.main(method, host) == 0
    assert len(launched) == 2
    assert validate(host) == 4
    assert run.main([*method, "--stall", "5"], host) == 2
    assert "--gui" in capsys.readouterr().out


def test_processor_times_of_any_length_are_read():
    chance = random.Random(0)  # noqa: S311
    for _ in range(200):
        days, hours = chance.randrange(3), chance.randrange(24)
        minutes, seconds = chance.randrange(60), chance.randrange(60)
        text = f"{days}-{hours:02d}:{minutes:02d}:{seconds:02d}" if days else None
        text = text or f"{hours:02d}:{minutes:02d}:{seconds:02d}"
        want = days * 86400 + hours * 3600 + minutes * 60 + seconds
        assert unity_procs.cpu_seconds(text) == want
        assert (
            unity_procs.cpu_seconds(f"{minutes}:{seconds:02d}.50") == minutes * 60 + seconds + 0.5
        )


def test_a_process_that_names_itself_parent_does_not_loop():
    table = {1: (1, 0.0, 1), 2: (1, 0.0, 2), 3: (2, 0.0, 3), 4: (9, 0.0, 4)}
    assert sorted(unity_procs.descendants(table, 1)) == [2, 3]


def test_without_a_start_time_for_the_root_no_child_is_ended():
    table = {1: (0, 0.0, None), 2: (1, 0.0, 5.0)}
    assert unity_procs.descendants(table, 1) == []
    assert unity_procs.descendants({2: (1, 0.0, 5.0)}, 1) == []
