import random

import pytest
import unity_common as common
import unity_procs as procs

APPS, A, H = "/Applications", "/a", "/h"  # invented paths are built from pieces

CIM = '"ProcessId","CommandLine"\n"42","hub\\Editor\\Unity.exe -projectPath ""work\\My Game"""\n'
WMIC = "Node,CommandLine,ProcessId\r\r\nPC,Unity.exe -projectPath work/game -x a,b,42\r\r\n"


def test_parses_all_three_listings():
    assert procs.parse_windows(CIM)[0][0] == 42
    assert procs.parse_windows(WMIC) == [(42, "Unity.exe -projectPath work/game -x a,b")]
    ps = (
        "  7 hub/Editor/0/Editor/Unity -projectPath w/game\n"
        f"  8 {APPS}/Unity Hub.app/Contents/MacOS/Unity Hub\n"
        f"  9 {A}/Unity.app/Contents/MacOS/Unity -batchMode\n"
        " 10 grep Unity\n"
    )
    assert [pid for pid, _ in procs.parse_ps(ps)] == [7, 9]


def test_holds_project_matches_on_a_path_boundary():
    assert procs.holds_project('-projectPath "work\\Game"', "work/game")
    assert not procs.holds_project("-projectPath work/game2", "work/game")
    assert not procs.holds_project("-projectPath work/game-old", "work/game")
    rng = random.Random(4)  # noqa: S311
    for _ in range(200):
        name = "".join(rng.choice("abc_-.") for _ in range(rng.randint(1, 6)))
        line = f"-projectPath w/{name} -x"
        assert procs.holds_project(line, f"w/{name}")
        assert not procs.holds_project(line, f"w/{name}z")


def lock(root):
    path = root / "Temp" / "UnityLockfile"
    path.parent.mkdir()
    path.write_text("", encoding="utf-8")
    return path


def held(*args, **kwargs):
    raise PermissionError


def host(listing="", code=0, **kwargs):
    return common.Host(env={}, platform="linux", run=lambda a, cwd=None: (code, listing), **kwargs)


def marked(root):
    (root / "ProjectSettings").mkdir()
    (root / "ProjectSettings" / "ProjectVersion.txt").write_text("", encoding="utf-8")


def test_status_free_open_and_stale(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    marked(tmp_path)
    assert procs.main(["status"], host()) == 0
    assert capsys.readouterr().out == "editor=free lock=none\n"
    listing = f"7 {H}/Editor/Unity -projectPath {tmp_path.resolve()}\n"
    assert procs.main(["status"], host(listing)) == 3
    assert capsys.readouterr().out == "editor=open pid=7 lock=none\n"
    lock(tmp_path)
    assert procs.main(["status"], host()) == 0
    assert "lock=stale" in capsys.readouterr().out
    assert procs.main(["status"], host(opener=held)) == 3
    assert "lock=held" in capsys.readouterr().out


def test_unreadable_process_list_with_a_lock_counts_as_open(tmp_path):
    lock(tmp_path)
    assert procs.inspect(tmp_path, host(code=127)).busy
    (tmp_path / "Temp" / "UnityLockfile").unlink()
    assert not procs.inspect(tmp_path, host(code=127)).busy


def test_windows_falls_back_from_wmic(tmp_path):
    def run(args, cwd=None):
        return (127, "") if args[0] == "wmic" else (0, CIM)

    assert procs.editors(common.Host(platform="win32", run=run))[0][0] == 42


def clocked(states):
    now = [0.0]

    def sleep(seconds):
        now[0] += seconds

    def probe():
        return states.pop(0) if len(states) > 1 else states[0]

    return probe, common.Host(clock=lambda: now[0], sleep=sleep)


def test_wait_announces_once_and_returns_when_free(capsys):
    busy = procs.State(True, 5, "held")
    free = procs.State(False, None, "none")
    probe, fake = clocked([busy, busy, free])
    state, elapsed = procs.wait_free(probe, 100, 15, fake)
    assert not state.busy and elapsed == 30
    assert capsys.readouterr().err == "waiting for editor pid=5\n"


@pytest.mark.parametrize("seconds", [0, 20])
def test_wait_gives_up(seconds):
    probe, fake = clocked([procs.State(True, 5, "held")])
    state, elapsed = procs.wait_free(probe, seconds, 15, fake)
    assert state.busy and elapsed == seconds


def test_wait_command(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    marked(tmp_path)
    assert procs.main(["wait"], host()) == 2
    assert "--seconds or [unity] wait" in capsys.readouterr().out
    assert procs.main(["wait", "--seconds", "1"], host()) == 0
    assert "project free" in capsys.readouterr().out
    listing = f"7 {H}/Editor/Unity -projectPath {tmp_path.resolve()}\n"
    now = [0.0]
    fake = host(listing, clock=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s))
    assert procs.main(["wait", "--seconds", "30"], fake) == 3
    assert "still held after 30s pid=7" in capsys.readouterr().out
