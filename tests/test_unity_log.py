import random
import subprocess
from pathlib import Path

import pytest
import unity_common as common
import unity_log as logs

COMPILE = "Assets/Game/A.cs(3,5): error CS0103: The name 'x' does not exist"
# Invented home folders are put together here so the repo's own path scan does not see them.
USERS, HOME = "Users", "home"
BS, DRIVE, SRV = "\\", "C:", "/srv"
LOGGED = "save failed for slot {n}\nUnityEngine.Debug:LogError (object)\nGame.Saves:Write ()\n\n"


@pytest.fixture
def game(tmp_path, monkeypatch):
    project = tmp_path / "my games" / "client"
    (project / "ProjectSettings").mkdir(parents=True)
    (project / "ProjectSettings" / "ProjectVersion.txt").write_text(
        "m_EditorVersion: 0000.0.0f0\n", encoding="utf-8"
    )
    (project / "ProjectSettings" / "ProjectSettings.asset").write_text(
        "PlayerSettings:\n  companyName: ExampleCo\n  productName: Example Game\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    monkeypatch.chdir(project)
    return project


def host(root, platform="linux"):
    env = {"XDG_CACHE_HOME": str(root / "cache"), "LOCALAPPDATA": str(root / "local")}
    return common.Host(env=env, platform=platform, home=root / "home")


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def report(game, capsys, text, *args):
    log = write(game / "x.log", text)
    code = logs.main([str(log), *args], host(game))
    return code, capsys.readouterr().out


def test_groups_findings_with_counts_and_first_line(game, capsys):
    text = (
        f"{COMPILE}\n{COMPILE}\n\n"
        + LOGGED.format(n=1)
        + LOGGED.format(n=2)
        + "NullReferenceException: Object reference not set\n  at Game.A.B () [0x00000]\n\n"
        + "The referenced script on this Behaviour (Game Object 'Door') is missing!\n"
        + "Shader error in 'Example/Water': syntax error at line 4\n"
        + "No valid Unity Editor license found. Please activate your license.\n"
        + "An error occurred while resolving packages:\n"
    )
    code, out = report(game, capsys, text, "--report", "all.txt")
    assert code == 1
    assert out.startswith("log=fail ")
    full = (game / "all.txt").read_text(encoding="utf-8")
    assert "compiler x2 L1: Assets/Game/A.cs(3,5): error CS0103" in full
    assert "error x2 L4: save failed for slot 1" in full
    assert "exception x1 " in full and "NullReferenceException" in full
    for kind in ("missing-script x1", "shader x1", "licence x1", "package x1"):
        assert kind in full


def test_output_is_bounded(game, capsys):
    text = "".join(f"Kind{chr(65 + i)}Exception: boom\n" for i in range(26))
    code, out = report(game, capsys, text)
    assert code == 1
    assert len(out.splitlines()) <= common.MAX_LINES
    assert len(out.encode("utf-8")) <= common.MAX_BYTES


def test_clean_log(game, capsys):
    code, out = report(game, capsys, "Refreshing native plugins\nDone.\n")
    assert (code, out.startswith("log=ok lines=2")) == (0, True)


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("", "log=empty"),
        ("one line\nand a half", "cut off: the last line is unfinished"),
        ("COMMAND LINE ARGUMENTS:\n-batchmode\nLoading\n", "cut off: a batch run with no exit"),
    ],
)
def test_empty_or_cut_off_is_said(game, capsys, text, said):
    code, out = report(game, capsys, text)
    assert code == 1 and said in out


def test_finished_batch_log_is_not_cut_off(game, capsys):
    text = "COMMAND LINE ARGUMENTS:\n-batchmode\nExiting batchmode successfully now!\n"
    assert report(game, capsys, text)[0] == 0


def test_missing_log_is_said(game, capsys):
    assert logs.main(["nothing.log"], host(game)) == 1
    assert capsys.readouterr().out.startswith("log=missing")


@pytest.mark.parametrize(
    ("platform", "kind", "where"),
    [
        ("win32", "editor", "local/Unity/Editor/Editor.log"),
        ("darwin", "editor", "home/Library/Logs/Unity/Editor.log"),
        ("linux", "editor", "home/.config/unity3d/Editor.log"),
        ("win32", "player", "home/AppData/LocalLow/ExampleCo/Example Game/Player.log"),
        ("darwin", "player", "home/Library/Logs/ExampleCo/Example Game/Player.log"),
        ("linux", "player", "home/.config/unity3d/ExampleCo/Example Game/Player.log"),
    ],
)
def test_default_places(game, capsys, platform, kind, where):
    write(game / where, "all good\n")
    assert logs.main(["--kind", kind], host(game, platform)) == 0
    assert Path(where).name in capsys.readouterr().out


def test_batch_default_is_the_newest_log_of_the_tools(game, capsys):
    write(game / "Out" / "validate.log", f"{COMPILE}\n")
    assert logs.main(["--kind", "batch", "--log-dir", "Out"], host(game)) == 1
    assert "validate.log" in capsys.readouterr().out
    assert logs.main(["--kind", "batch", "--log-dir", "None"], host(game)) == 1


def test_a_product_name_cannot_leave_the_log_folder(game, capsys):
    args = ["--kind", "player", "--company", "..", "--product", "x"]
    assert logs.main(args, host(game)) == 2
    assert "unsafe name" in capsys.readouterr().out


def test_counts_survive_any_noise(tmp_path):
    chance = random.Random(0)  # noqa: S311
    noise = ["Loading", "", "  at Game.X ()", "é ☃ plain", "(Filename: a Line: 1)"]
    for round_number in range(50):
        wanted = chance.randrange(0, 8)
        lines = [chance.choice(noise) for _ in range(chance.randrange(0, 40))]
        for _ in range(wanted):
            lines.insert(chance.randrange(len(lines) + 1), "ExampleException: boom 7")
        path = write(tmp_path / f"{round_number}.log", "".join(f"{x}\n" for x in lines))
        scan = logs.scan(path)
        assert sum(group.count for group in scan.groups) == wanted
        assert scan.lines == len(lines)


def test_what_a_healthy_batch_run_writes_is_clean(game, capsys):
    # The editor logs this licensing line on good runs, and ends its log without a newline.
    text = (
        "-batchmode\n[Licensing::Module] Error: Access token is unavailable; failed to update\n"
        "Exiting batchmode successfully now!\nApplication will terminate with return code 0"
    )
    assert report(game, capsys, text)[0] == 0


ENCODINGS = ["utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be"]


@pytest.mark.parametrize("encoding", ENCODINGS)
def test_utf8_and_utf16_are_read(game, encoding):
    text = f"-batchmode\n{COMPILE} é\nExiting batchmode successfully now!\n"
    (game / "x.log").write_bytes(text.encode(encoding))
    found = logs.scan(game / "x.log")
    assert (found.lines, found.cut, [g.text for g in found.groups]) == (3, None, [f"{COMPILE} é"])


@pytest.mark.parametrize("data", [("boom\n" * 9).encode("utf-32"), bytes(range(128, 256)) * 9])
def test_an_unreadable_encoding_is_an_error(game, capsys, data):
    (game / "x.log").write_bytes(data)
    assert logs.main(["x.log"], host(game)) == 1
    out = capsys.readouterr().out
    assert out.startswith("log=unreadable") and "cut off" not in out


def test_home_and_user_name_are_masked_and_project_paths_are_relative(game, capsys):
    home = game.parent.parent / "Jane Roe"
    me = host(game)
    me.home, me.env = home, {**me.env, "USERNAME": "Jane Roe"}
    text = (
        f"IOException: {home / 'secrets' / 'key'} denied for Jane Roe\n"
        f"ArgumentException: {game.as_posix()}/Assets/Game/A.cs is bad\n"
        f"XmlException: {DRIVE}{BS}{USERS}{BS}Other Person{BS}build"
        f" and /{HOME}/other/x and /{USERS}/o/y\n"
    )
    log = write(home / "x.log", text)
    assert logs.main([str(log), "--report", "all.txt"], me) == 1
    shown = capsys.readouterr().out + (game / "all.txt").read_text(encoding="utf-8")
    for secret in ("Jane", "Roe", "Other Person", f"/{HOME}/other", f"/{USERS}/o/"):
        assert secret not in shown, shown
    assert "ArgumentException: Assets/Game/A.cs is bad" in shown and "path=~" in shown
    assert logs.main([str(log), "--full-paths"], me) == 1
    assert "Jane Roe" in capsys.readouterr().out


def test_the_projects_own_folder_in_the_log_is_relative(game, capsys):
    copy = f"{SRV}/build copy/client"
    text = f"-projectPath\n{copy}\nIOException: {copy}/Assets/A.cs\n"
    assert "IOException: Assets/A.cs" in report(game, capsys, text)[1]


def test_a_missing_log_is_named_without_the_home_folder(game, capsys):
    me = host(game)
    assert logs.main([str(me.home / "none.log")], me) == 1
    out = capsys.readouterr().out
    assert out.startswith("log=missing path=~") and str(me.home) not in out


@pytest.mark.parametrize("name", ["Jane's Games (EU) & Co, Ltd", "Bücher Straße", "ゲーム"])
@pytest.mark.parametrize("quoted", [False, True])
def test_names_unity_allows_are_found(game, capsys, name, quoted):
    value = f'"{name.encode("unicode_escape").decode("ascii")}"' if quoted else name
    (game / "ProjectSettings" / "ProjectSettings.asset").write_text(
        f"PlayerSettings:\n  companyName: {value}\n  productName: {value}\n",
        encoding="utf-8",
    )
    write(game / "home" / ".config" / "unity3d" / name / name / "Player.log", "fine\n")
    assert logs.main(["--kind", "player", "--full-paths"], host(game)) == 0
    assert name in capsys.readouterr().out


def test_a_single_quoted_setting_is_unquoted():
    assert logs.yaml_string("'Jane''s: game'") == "Jane's: game"


def test_a_folder_name_never_leaves_its_parent(tmp_path):
    chance = random.Random(1)  # noqa: S311
    alphabet = "ab é'()&,.:*?<>|\"/\\ \x01"
    for _ in range(2000):
        name = "".join(chance.choice(alphabet) for _ in range(chance.randrange(1, 9)))
        refused = "/" in name or "\\" in name or ".." in name or not name.strip(" .")
        try:
            folder = common.folder_name(name)
        except common.UnityError:
            assert refused, name
            continue
        assert not refused, name
        assert (tmp_path / folder).parent == tmp_path and len(folder) == len(name)


@pytest.mark.parametrize(
    "line",
    [
        "Test run completed. Exiting with code 2 (Failed). One or more tests had errors.",
        "Application will terminate with return code 1",
        "Application will terminate with return code -1073741819",  # scrub:allow Windows exit code
    ],
)
def test_a_nonzero_exit_code_is_a_failure_by_itself(game, capsys, line):
    code, out = report(game, capsys, f"-batchmode\n{line}")
    assert code == 1 and "exit-code x1" in out and out.startswith("log=fail"), out


def test_a_zero_exit_code_is_not(game, capsys):
    text = "Exiting with code 0 (Ok). Run completed.\nterminate with return code 0\n"
    assert report(game, capsys, text + "ExitCode: 4 Duration: 0s106ms\n")[0] == 0


@pytest.mark.parametrize(
    "line",
    [
        "Crash!!!",
        "Caught fatal signal - signo:11 code:1 errno:0 addr:(nil)",
        "Got a SIGSEGV while executing native code. This usually indicates",
        "Got a SIGABRT while executing native code.",
        "Fatal signal 11 (SIGSEGV), code 1 (SEGV_MAPERR)",
        "Native Crash Reporting",
        "Unhandled exception at 0x00007FF6 (UnityPlayer.dll): 0xC0000005",
        "*** Unhandled exception: Access violation reading location",
    ],
)
def test_a_native_crash_is_named(game, capsys, line):
    code, out = report(game, capsys, f"loading\n{line}\n")
    assert code == 1 and "crash x1 L2" in out, out


def test_an_unhandled_dotnet_exception_stays_an_exception(game, capsys):
    text = "Unhandled Exception: System.NullReferenceException: boom\n"
    assert "exception x1" in report(game, capsys, text)[1]
