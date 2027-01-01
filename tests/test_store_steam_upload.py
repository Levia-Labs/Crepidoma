import os
import subprocess
from pathlib import Path

import pytest
import store_steam_upload as upload

APP = "000001"
DEPOT = "000002"
USER = "fake_builder"


class Steamcmd:
    """Stands in for the real binary: records the call and the script it was given."""

    def __init__(self, code=0, output=""):
        self.code, self.output, self.calls, self.scripts = code, output, [], []

    def __call__(self, command, **kwargs):
        self.calls.append((command, kwargs))
        with Path(command[command.index("+run_app_build") + 1]).open(encoding="utf-8") as handle:
            self.scripts.append(handle.read())
        return subprocess.CompletedProcess(command, self.code, self.output, "")


@pytest.fixture(params=["build", "nested area/out put"])
def setup(request, tmp_path, monkeypatch):
    folder = tmp_path / request.param
    folder.mkdir(parents=True)
    (folder / "player.bin").write_bytes(b"x")
    tool = tmp_path / "steamcmd"
    tool.write_text("", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    env = {
        "XDG_CACHE_HOME": str(tmp_path / "cache"),
        "CREPIDOMA_STEAMCMD": str(tool),
        "BUILDER": USER,
        "CONFIRM": "yes",
    }
    argv = [
        "--app",
        APP,
        "--depot",
        f"{DEPOT}={folder}",
        "--desc",
        "test build",
        "--user-env",
        "BUILDER",
    ]
    return argv, env, folder


def test_default_is_a_preview_without_set_live(setup):
    argv, env, folder = setup
    fake = Steamcmd()
    assert upload.main([*argv, "--branch", "beta"], run=fake, env=env) == 0
    command, kwargs = fake.calls[0]
    assert command[1:3] == ["+login", USER]
    assert command[-1] == "+quit"
    assert kwargs["stdin"] == subprocess.DEVNULL
    assert '"Preview" "1"' in fake.scripts[0]
    assert "SetLive" not in fake.scripts[0]
    assert f'"ContentRoot" "{folder.resolve().as_posix()}"' in fake.scripts[0]


def test_upload_sets_only_a_named_branch_live(setup):
    argv, env, _ = setup
    fake = Steamcmd()
    assert upload.main([*argv, "--upload"], run=fake, env=env) == 0
    assert "Preview" not in fake.scripts[0]
    assert "SetLive" not in fake.scripts[0]
    assert upload.main([*argv, "--upload", "--branch", "beta"], run=fake, env=env) == 0
    assert '"SetLive" "beta"' in fake.scripts[1]


@pytest.mark.parametrize("branch", ["default", "Default", " public ", 'a"b', "a b"])
def test_default_branch_is_never_set_live(setup, branch):
    argv, env, _ = setup
    fake = Steamcmd()
    assert upload.main([*argv, "--upload", "--branch", branch], run=fake, env=env) == 2
    assert not fake.calls


@pytest.mark.parametrize("confirm", [None, "", "y", "YES"])
def test_without_confirm_nothing_runs(setup, capsys, confirm):
    argv, env, _ = setup
    env = {k: v for k, v in env.items() if k != "CONFIRM"} | (
        {} if confirm is None else {"CONFIRM": confirm}
    )
    fake = Steamcmd()
    assert upload.main(argv, run=fake, env=env) == 3
    assert not fake.calls
    assert "CONFIRM=yes" in capsys.readouterr().out


def test_failed_check_runs_nothing(setup):
    argv, env, folder = setup
    (folder / "steam_appid.txt").write_text("000000", encoding="utf-8")
    fake = Steamcmd()
    assert upload.main(argv, run=fake, env=env) == 1
    assert not fake.calls


@pytest.mark.parametrize("flag", ["--password", "--guard-code", "--steam-guard", "--pass"])
def test_passwords_are_never_accepted_or_echoed(setup, capsys, flag):
    argv, env, _ = setup
    fake = Steamcmd()
    for extra in ([flag, "s3cret-value"], [f"{flag}=s3cret-value"], ["s3cret-value"]):
        assert upload.main([*argv, *extra], run=fake, env=env) == 2
    captured = capsys.readouterr()
    assert "s3cret-value" not in captured.out + captured.err
    assert not fake.calls


@pytest.mark.parametrize("user", ["+quit", "a b", "-x", "name\n+quit"])
def test_user_name_cannot_inject_commands(setup, user):
    argv, env, _ = setup
    fake = Steamcmd()
    assert upload.main(argv, run=fake, env=env | {"BUILDER": user}) == 2
    assert not fake.calls


def test_user_is_required(setup, capsys):
    argv, env, _ = setup
    assert upload.main(argv[:-2], env=env) == 2
    assert "--user" in capsys.readouterr().err
    assert upload.main(argv, env={k: v for k, v in env.items() if k != "BUILDER"}) == 2


def test_failure_shows_the_tail(setup, capsys):
    argv, env, _ = setup
    fake = Steamcmd(code=5, output="noise\n" * 100 + "Login Failure ☃\n")
    assert upload.main(argv, run=fake, env=env) == 1
    out = capsys.readouterr().out
    assert "Login Failure" in out
    assert "exited 5" in out
    assert len(out.splitlines()) < 25


def test_missing_steamcmd_exits_2(setup, capsys):
    argv, env, _ = setup
    assert upload.main(argv, env=env | {"CREPIDOMA_STEAMCMD": "absent-tool"}) == 2
    assert "--steamcmd" in capsys.readouterr().err


def vdf_files(env):
    return list(Path(env["XDG_CACHE_HOME"]).rglob("*.vdf"))


def test_each_run_has_its_own_script_and_removes_it(setup):
    argv, env, _ = setup
    paths, modes = [], []

    def run(command, **kwargs):
        path = Path(command[command.index("+run_app_build") + 1])
        paths.append(path)
        modes.append(path.parent.stat().st_mode & 0o777)
        return subprocess.CompletedProcess(command, 0, "", "")

    assert upload.main(argv, run=run, env=env) == 0
    assert upload.main(argv, run=run, env=env) == 0
    assert paths[0].name != paths[1].name
    assert paths[0].parent != paths[1].parent
    assert not [path for path in paths if path.parent.exists()]
    if os.name == "posix":
        assert modes == [0o700, 0o700]


def test_a_script_changed_after_the_check_is_refused(setup, monkeypatch, capsys):
    argv, env, _ = setup
    real = upload.find_steamcmd
    tampered = []

    def find_and_tamper(*args, **kwargs):
        for script in vdf_files(env):
            script.write_text('"AppBuild" { "SetLive" "default" }', encoding="utf-8")
            tampered.append(script)
        return real(*args, **kwargs)

    monkeypatch.setattr(upload, "find_steamcmd", find_and_tamper)
    fake = Steamcmd()
    assert upload.main([*argv, "--upload"], run=fake, env=env) == 1
    assert not fake.calls
    assert "changed" in capsys.readouterr().out
    assert len(tampered) == 1
    assert not tampered[0].exists()


def test_an_unconfirmed_run_writes_no_script(setup, capsys):
    argv, env, _ = setup
    del env["CONFIRM"]
    assert upload.main([*argv, "--upload", "--branch", "beta"], run=Steamcmd(), env=env) == 3
    assert not vdf_files(env)
    out = capsys.readouterr().out
    assert f"plan: app {APP}, mode upload, set live: beta" in out


@pytest.mark.parametrize("source", ["argument", "variable", "config"])
def test_the_account_name_is_masked_everywhere(setup, tmp_path, capsys, source):
    argv, env, _ = setup
    depot = tmp_path / f"{USER} builds"
    depot.mkdir()
    (depot / "player.bin").write_bytes(b"x")
    argv = ["--app", APP, "--depot", f"{DEPOT}={depot}", "--desc", "test build"]
    if source == "argument":
        argv += ["--user", USER]
    elif source == "variable":
        argv += ["--user-env", "BUILDER"]
    else:
        config = '[store.steam]\nuser_env = "BUILDER"\n'
        (tmp_path / "crepidoma.toml").write_text(config, encoding="utf-8")
    report = tmp_path / "report.txt"
    argv += ["--report", str(report)]
    noisy = Steamcmd(code=5, output=f"Logging in user '{USER.upper()}' ... failed\n")

    def broken(command, **kwargs):
        raise OSError(f"cannot start for {USER}")

    runs = [(argv, noisy, env, 1), (argv, broken, env, 1), (argv, Steamcmd(), env, 0)]
    runs.append((argv, Steamcmd(), {k: v for k, v in env.items() if k != "CONFIRM"}, 3))
    runs.append(([*argv, f"--upload={USER}"], Steamcmd(), env, 2))
    runs.append(([*argv, "--app", "x", "--depot", f"000003={depot / 'no'}"], Steamcmd(), env, 2))
    runs.append(([*argv, "--depot", f"000003={depot / 'absent'}"], Steamcmd(), env, 1))
    for arguments, fake, environment, code in runs:
        report.unlink(missing_ok=True)
        assert upload.main(arguments, run=fake, env=environment) == code
        captured = capsys.readouterr()
        written = report.read_text(encoding="utf-8") if report.exists() else ""
        assert USER not in (captured.out + captured.err + written).lower()


def test_a_name_given_as_the_variable_name_is_not_echoed(setup, capsys):
    argv, env, _ = setup
    assert upload.main([*argv[:-1], "typed_account"], run=Steamcmd(), env=env) == 2
    assert "typed_account" not in capsys.readouterr().err
