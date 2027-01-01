"""Bundle install through bundletool, with a fake adb and java: nothing is installed."""

import subprocess
from pathlib import Path

import device_bundle
import device_transport
import pytest

SECRET = "not-a-real-password"  # noqa: S105 - invented test value


@pytest.fixture
def fake(tmp_path, monkeypatch):
    for name in ("adb", "java", "bundletool.jar", "game.aab", "my keys.jks"):
        (tmp_path / name).write_bytes(b"x")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("ANDROID_SERIAL", raising=False)
    monkeypatch.setenv("EXAMPLE_KS_PASS", SECRET)
    calls, passwords, failing = [], [], []

    def run(command, **_options):
        calls.append(command)
        if command[1:] == ["devices", "-l"]:
            return subprocess.CompletedProcess(
                command, 0, b"List of devices attached\nx device\n", b""
            )
        for item in command:
            if item.startswith("--ks-pass=file:"):
                passwords.append(Path(item.split("file:", 1)[1]).read_text(encoding="utf-8"))
        code = 1 if failing else 0
        return subprocess.CompletedProcess(command, code, f"echo {SECRET}\n".encode(), b"")

    monkeypatch.setattr(device_transport.subprocess, "run", run)
    base = ["game.aab", "--adb", "adb", "--java", "java", "--bundletool", "bundletool.jar"]
    return type("Fake", (), {"calls": calls, "passwords": passwords, "fail": failing, "base": base})


def test_debug_signing_needs_no_keystore(fake, capsys):
    assert device_bundle.main(fake.base) == 0
    build, install = fake.calls[1], fake.calls[2]
    assert "build-apks" in build and "--connected-device" in build and "--device-id=x" in build
    assert not any(item.startswith("--ks") for item in build) and "--local-testing" not in build
    assert "install-apks" in install
    assert "installed game.aab on x" in capsys.readouterr().out


def test_keystore_password_goes_through_a_file_and_is_never_shown(fake, tmp_path, capsys):
    signing = [
        "--keystore",
        "my keys.jks",
        "--key-alias",
        "upload",
        "--ks-pass-env",
        "EXAMPLE_KS_PASS",
    ]
    fake.fail.append(True)
    assert device_bundle.main([*fake.base, *signing, "--local-testing", "--report", "r.txt"]) == 1
    assert fake.passwords == [SECRET]
    assert all(SECRET not in item for command in fake.calls for item in command)
    captured = capsys.readouterr()
    report = (tmp_path / "r.txt").read_text(encoding="utf-8")
    assert SECRET not in captured.out + captured.err + report and "***" in report
    assert "--local-testing" in fake.calls[1]


def test_signing_from_config(fake, tmp_path):
    (tmp_path / "crepidoma.toml").write_text(
        '[device]\nkeystore = "my keys.jks"\nkey_alias = "upload"\n'
        'ks_pass_env = "EXAMPLE_KS_PASS"\n',
        encoding="utf-8",
    )
    assert device_bundle.main(fake.base) == 0
    assert "--ks-key-alias=upload" in fake.calls[1]


@pytest.mark.parametrize(
    ("extra", "word"),
    [
        (["--keystore", "my keys.jks"], "--key-alias"),
        (["--key-alias", "upload"], "--keystore"),
        (
            ["--keystore", "my keys.jks", "--key-alias", "a", "--ks-pass-env", SECRET],
            "--ks-pass-env",
        ),
        (["--ks-pass", SECRET], "--ks-pass"),
        ([f"--key-pass={SECRET}"], "--key-pass"),
        (["--apks", "game.aab"], ".apks"),
    ],
)
def test_usage_errors_never_echo_a_password(fake, capsys, extra, word):
    assert device_bundle.main([*fake.base, *extra]) == 2
    err = capsys.readouterr().err
    assert word in err and SECRET not in err
    assert not any("build-apks" in command for command in fake.calls)


def test_missing_files_and_tools(fake, monkeypatch, capsys):
    monkeypatch.delenv("BUNDLETOOL_JAR", raising=False)
    monkeypatch.setattr(device_bundle.shutil, "which", lambda _: None)
    assert device_bundle.main(["gone.aab", *fake.base[1:]]) == 1
    assert device_bundle.main(fake.base[:5]) == 2
    assert "BUNDLETOOL_JAR" in capsys.readouterr().err


def test_batch_launcher_takes_plain_arguments_only(fake, tmp_path, capsys):
    (tmp_path / "bundletool.bat").write_bytes(b"x")
    (tmp_path / "a&b.aab").write_bytes(b"x")
    base = ["--adb", "adb", "--bundletool", "bundletool.bat"]
    assert device_bundle.main(["a&b.aab", *base]) == 2
    err = capsys.readouterr().err
    assert "bundletool.bat" in err and ".jar" in err
    assert not any("build-apks" in command for command in fake.calls)


def test_a_jar_is_run_by_java_itself(fake, tmp_path):
    assert device_bundle.main(fake.base) == 0
    assert fake.calls[1][:3] == [str(tmp_path / "java"), "-jar", str(tmp_path / "bundletool.jar")]
