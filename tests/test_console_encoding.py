"""Paths and device text print on a piped Windows console, whose default encoding is cp1252."""

import io
import subprocess
import sys

import device_bundle
import device_cli
import device_transport
import image_colours
import image_crop
import image_diff
import image_sheet
import pytest

NAME = "żółw 画面"


def cp1252_console(monkeypatch):
    """Call inside the test: pytest swaps sys.stdout again between fixture setup and the test."""
    streams = {name: io.TextIOWrapper(io.BytesIO(), encoding="cp1252") for name in ("out", "err")}
    monkeypatch.setattr(sys, "stdout", streams["out"])
    monkeypatch.setattr(sys, "stderr", streams["err"])

    def read(name="out"):
        streams[name].flush()
        return streams[name].buffer.getvalue().decode("utf-8")

    return read


def test_image_paths(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    console = cp1252_console(monkeypatch)
    pytest.importorskip("PIL")
    from PIL import Image

    folder = tmp_path / NAME
    folder.mkdir()
    Image.new("RGB", (4, 4)).save(folder / "a.png")
    assert image_crop.main([f"{NAME}/a.png", "--box", "0,0,2,2", "--out", f"{NAME}.png"]) == 0
    assert image_sheet.main([NAME, "--out", f"{NAME} s.png", "--width", "300"]) == 0
    assert image_diff.main([NAME, NAME]) == 0
    assert image_colours.main([NAME, "--colour", "000000"]) == 0
    assert console().count(NAME) >= 3
    assert image_colours.main([f"{NAME} gone", "--colour", "000000"]) == 1
    assert NAME in console("err")


def test_device_log_lines_and_paths(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    console = cp1252_console(monkeypatch)
    (tmp_path / "adb").write_bytes(b"x")

    def run(command, **_options):
        text = (
            "List of devices attached\nx device\n" if "devices" in command else f"E {NAME} \ufffd\n"
        )
        return subprocess.CompletedProcess(command, 0, text.encode(), b"")

    monkeypatch.setattr(device_transport.subprocess, "run", run)
    assert device_cli.main(["log", "--crash", "--adb", "adb"]) == 0
    assert NAME in console()
    assert device_bundle.main([f"{NAME}.txt"]) == 2
    assert NAME in console("err")
