"""device commands against a fake adb: no device or emulator is touched."""

import struct
import subprocess
import zlib

import device_cli
import device_transport
import pytest


def chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))


# A whole 1x1 RGB image.
PNG = (
    b"\x89PNG\r\n\x1a\n"
    + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
    + chunk(b"IDAT", zlib.compress(bytes(4)))
    + chunk(b"IEND", b"")
)
ONE = "List of devices attached\nemulator-5554 device model:Example\n"


class FakeAdb:
    def __init__(self, devices=ONE):
        self.calls = []
        self.answers = {"devices": devices}

    def __call__(self, command, **_options):
        args = command[1:]
        if args[:1] == ["-s"]:
            args = args[2:]
        self.calls.append(args)
        key = " ".join(args[:2])
        out = self.answers.get(args[0], self.answers.get(key, ""))
        code = 0
        if isinstance(out, tuple):
            code, out = out
        data = out if isinstance(out, bytes) else out.encode()
        return subprocess.CompletedProcess(command, code, data, b"")


@pytest.fixture
def adb(tmp_path, monkeypatch):
    tool = tmp_path / "sdk dir" / "adb"
    tool.parent.mkdir()
    tool.write_text("fake", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("ANDROID_SERIAL", raising=False)
    fake = FakeAdb()
    monkeypatch.setattr(device_transport.subprocess, "run", fake)
    fake.main = lambda command, *argv: device_cli.main([command, "--adb", str(tool), *argv])
    return fake


def test_list(adb, capsys):
    assert adb.main("list") == 0
    assert "emulator-5554 device Example" in capsys.readouterr().out


def test_no_device_is_not_a_pass(adb, capsys):
    adb.answers["devices"] = "List of devices attached\n"
    assert adb.main("list") == 3
    assert adb.main("tap", "1", "2") == 3
    assert "no device" in capsys.readouterr().err


def test_several_devices_need_a_serial(adb, monkeypatch):
    adb.answers["devices"] = ONE + "0123456789 device\n"
    assert adb.main("tap", "1", "2") == 2
    assert adb.main("tap", "1", "2", "--serial", "0123456789") == 0
    monkeypatch.setenv("ANDROID_SERIAL", "emulator-5554")
    assert adb.main("tap", "1", "2") == 0


def test_tap_hold_swipe_and_text(adb):
    assert adb.main("tap", "10", "20") == 0
    assert adb.main("tap", "10", "20", "--ms", "900") == 0
    assert adb.main("swipe", "1", "2", "3", "4") == 0
    assert adb.main("text", "a b") == 0
    sent = [call for call in adb.calls if call[0] == "shell"]
    assert sent == [
        ["shell", "input tap 10 20"],
        ["shell", "input swipe 10 20 10 20 900"],
        ["shell", "input swipe 1 2 3 4 300"],
        ["shell", "input text a%sb"],
    ]


def test_bad_coordinates(adb):
    with pytest.raises(SystemExit) as error:
        adb.main("tap", "-1", "2")
    assert error.value.code == 2


def test_shot_writes_the_png(adb, tmp_path):
    adb.answers["exec-out"] = b"[Warning] two displays\n" + PNG
    assert adb.main("shot", "--out", "shots/one.png") == 0
    assert (tmp_path / "shots" / "one.png").read_bytes() == PNG
    adb.answers["exec-out"] = b"error"
    assert adb.main("shot", "--out", "two.png") == 1
    assert not (tmp_path / "two.png").exists()
    assert adb.main("shot", "--out", "notes.txt") == 2


def test_log_reads_only_the_app_and_keeps_output_short(adb, tmp_path, capsys):
    line = "01-01 10:00:00.000  77  78 E Example: " + "x" * 300
    adb.answers["shell pidof com.example.game"] = "77\n"
    adb.answers["shell"] = "77\n"
    adb.answers["logcat"] = (line + "\n") * 60
    assert adb.main("log", "--package", "com.example.game", "--report", "log.txt") == 0
    out = capsys.readouterr().out
    assert "pid=77 lines=60 errors=60" in out
    assert len(out.splitlines()) <= 20 and len(out) <= 1024
    assert len((tmp_path / "log.txt").read_text(encoding="utf-8").splitlines()) == 60
    assert ["logcat", "-d", "-v", "threadtime", "--pid=77", "*:V"] in adb.calls
    assert not any("-c" in call for call in adb.calls)


def test_log_needs_a_running_app_and_a_package(adb, capsys):
    assert adb.main("log") == 2
    assert "--package" in capsys.readouterr().err
    adb.answers["shell"] = (1, "")
    assert adb.main("log", "--package", "com.example.game") == 3
    adb.answers["logcat"] = "crash line\n"
    assert adb.main("log", "--crash") == 0


def test_install_replaces_and_never_uninstalls(adb, tmp_path, capsys):
    (tmp_path / "my app.apk").write_bytes(b"x")
    adb.answers["install"] = "Performing Streamed Install\nSuccess\n"
    assert adb.main("install", "my app.apk") == 0
    adb.answers["install"] = (1, "Failure [INSTALL_FAILED_UPDATE_INCOMPATIBLE: signatures]\n")
    assert adb.main("install", "my app.apk") == 1
    assert "INSTALL_FAILED" in capsys.readouterr().err
    assert all(word not in call for call in adb.calls for word in ("uninstall", "clear", "-d"))


def test_install_input_errors(adb, tmp_path):
    (tmp_path / "game.aab").write_bytes(b"x")
    assert adb.main("install", "game.aab") == 2
    assert adb.main("install", "gone.apk") == 1


@pytest.mark.parametrize(
    ("data", "said"),
    [
        (PNG[:-1], "truncated"),
        (PNG[:40], "truncated"),
        (PNG[:8] + PNG[8:].replace(b"IDAT", b"IDAX"), "truncated"),
        (PNG[:41] + bytes([PNG[41] ^ 1]) + PNG[42:], "truncated"),
        (b"Error: Permission denied\n", "Permission denied"),
        (b"", "no output"),
    ],
)
def test_broken_screenshot_is_reported_and_not_written(adb, tmp_path, capsys, data, said):
    adb.answers["exec-out"] = data
    assert adb.main("shot", "--out", "s.png") == 1
    assert said in capsys.readouterr().err
    assert not (tmp_path / "s.png").exists()


def test_text_after_the_image_is_dropped(adb, tmp_path):
    adb.answers["exec-out"] = PNG + b"[Warning] trailing\n"
    assert adb.main("shot", "--out", "s.png") == 0
    assert (tmp_path / "s.png").read_bytes() == PNG
