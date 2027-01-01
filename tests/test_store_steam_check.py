import pytest
import store_steam_check as steam

APP = "000001"
DEPOT = "000002"


@pytest.fixture(params=[("Builds/Windows", "."), ("game client/out put/win", "game client")])
def project(request, tmp_path, monkeypatch):
    build, sub = request.param
    folder = tmp_path / build
    folder.mkdir(parents=True)
    (folder / "player.bin").write_bytes(b"x" * 2000)
    (tmp_path / "crepidoma.toml").write_text(
        f'[store.steam]\napp = "{APP}"\ndescription = "test build"\n'
        f'[store.steam.depots]\n"{DEPOT}" = "{build}"\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path / sub)
    return folder


def test_config_paths_resolve_from_the_repo_top(project, capsys):
    assert steam.main([]) == 0
    out = capsys.readouterr().out
    assert f"depot {DEPOT}: 1 file(s), 2.0 kB" in out
    assert f"ok steam check: app {APP}" in out


@pytest.mark.parametrize(
    "name",
    [
        "Game_BackUpThisFolder_ButDontShipItWithYourGame/a.txt",
        "Game_BurstDebugInformation_DoNotShip/a.txt",
        "data/game.pdb",
        "data/Game.dSYM/info",
        "steam_appid.txt",
        "data/.env",
        "data/upload.keystore",
        "ssfn000000",
        ".git/config",
        "data/config.vdf",
        "Config/LoginUsers.VDF",
        "SSFN000000",
        "tools/steamcmd",
        "tools/SteamCMD.exe",
        "tools/steamcmd.sh",
    ],
)
def test_forbidden_files_fail(project, capsys, name):
    path = project / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    assert steam.main([]) == 1
    assert "forbidden" in capsys.readouterr().out


def test_pem_is_refused_only_with_a_private_key(project):
    pem = project / "roots.pem"
    pem.write_text("-----BEGIN CERTIFICATE-----", encoding="utf-8")
    assert steam.main([]) == 0
    pem.write_text("-----BEGIN " + "PRIVATE KEY-----", encoding="utf-8")
    assert steam.main([]) == 1


def test_missing_or_empty_folder_fails(project, capsys):
    (project / "player.bin").unlink()
    (project / "empty").mkdir()
    assert steam.main([]) == 1
    assert "is empty" in capsys.readouterr().out
    assert steam.main(["--depot", f"{DEPOT}=absent"]) == 1
    assert "does not exist" in capsys.readouterr().out


def test_no_id_has_a_default(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert steam.main([]) == 2
    assert "--app" in capsys.readouterr().err
    assert steam.main(["--app", APP]) == 2
    assert "--depot" in capsys.readouterr().err
    assert steam.main(["--app", APP, "--depot", f"{DEPOT}=."]) == 2
    assert "--desc" in capsys.readouterr().err


@pytest.mark.parametrize(
    "argv",
    [
        ["--app", "0"],
        ["--app", 'x"y'],
        ["--depot", "name=."],
        ["--depot", f"{DEPOT}="],
        ["--desc", 'a "quoted" text'],
    ],
)
def test_malformed_values_exit_2(project, argv):
    assert steam.main(argv) == 2


def test_credentials_in_config_are_refused(project, tmp_path_factory):
    config = next(p for p in [project, *project.parents] if (p / "crepidoma.toml").is_file())
    path = config / "crepidoma.toml"
    text = path.read_text(encoding="utf-8").replace(
        "[store.steam]\n", '[store.steam]\npassword = "x"\n'
    )
    path.write_text(text, encoding="utf-8")
    assert steam.main([]) == 2


def test_report_lists_every_file(project, tmp_path):
    report = tmp_path / "sizes.txt"
    assert steam.main(["--report", str(report)]) == 0
    assert f"{DEPOT} 2000 player.bin" in report.read_text(encoding="utf-8")
