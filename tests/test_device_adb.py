"""adb discovery, device list parsing and the text sent to the device shell."""

import random
import shlex
import struct
import zlib

import device_adb
import device_transport
import pytest


def typed(chunk):
    """What Android's `input text` types: `%s` becomes a space."""
    out, escape = [], False
    for char in chunk:
        if escape and char == "s":
            out[-1] = " "
            escape = False
            continue
        escape = char == "%"
        out.append(char)
    return "".join(out)


def test_any_printable_text_survives_the_device_shell():
    rng = random.Random(4)  # noqa: S311 - seeded test data
    alphabet = "ab s%'\"$`\\;&|<>()*?!#~{}[]-="
    for _ in range(600):
        text = "".join(rng.choice(alphabet) for _ in range(rng.randrange(1, 14)))
        words = [shlex.split(argument) for argument in device_adb.text_arguments(text)]
        assert all(len(word) == 1 for word in words)
        assert "".join(typed(word[0]) for word in words) == text


@pytest.mark.parametrize("text", ["", "two\nlines", "café", "tab\there"])
def test_text_the_device_cannot_type_is_refused(text):
    with pytest.raises(device_transport.DeviceError) as error:
        device_adb.text_arguments(text)
    assert error.value.code == 2


def test_device_list_parsing():
    text = (
        "* daemon started successfully\nList of devices attached\n"
        "emulator-5554   device product:p model:Example_Phone device:d transport_id:1\n"
        "0123456789      unauthorized usb:1-1\n\n"
    )
    found = device_adb.parse_devices(text)
    assert [(d.serial, d.state, d.model) for d in found] == [
        ("emulator-5554", "device", "Example_Phone"),
        ("0123456789", "unauthorized", ""),
    ]


def sdk_with_adb(root, system="linux"):
    name = "adb.exe" if system == "win32" else "adb"
    tool = root / "platform-tools" / name
    tool.parent.mkdir(parents=True)
    tool.write_text("fake", encoding="utf-8")
    return tool


def none_on_path(_name):
    return None


def test_adb_is_found_in_the_documented_order(tmp_path):
    given = sdk_with_adb(tmp_path / "given sdk")
    home = sdk_with_adb(tmp_path / "env")
    on_path = sdk_with_adb(tmp_path / "path")
    env = {"ANDROID_HOME": str(tmp_path / "env"), "HOME": str(tmp_path / "me")}
    find = device_adb.find_adb
    assert find(str(given), env, lambda _: str(on_path), "linux") == str(given.resolve())
    assert find(None, env, lambda _: str(on_path), "linux") == str(home)
    assert find(None, {}, lambda _: str(on_path), "linux") == str(on_path)


@pytest.mark.parametrize(
    ("system", "variable", "parts"),
    [
        ("linux", "HOME", ("Android", "Sdk")),
        ("darwin", "HOME", ("Library", "Android", "sdk")),
        ("win32", "LOCALAPPDATA", ("Android", "Sdk")),
    ],
)
def test_adb_default_folders_come_from_the_environment(tmp_path, system, variable, parts):
    tool = sdk_with_adb(tmp_path.joinpath("my home", *parts), system)
    env = {variable: str(tmp_path / "my home")}
    assert device_adb.find_adb(None, env, none_on_path, system) == str(tool)


def test_missing_adb_names_the_argument_and_variable(tmp_path):
    with pytest.raises(device_transport.DeviceError) as error:
        device_adb.find_adb(None, {}, none_on_path, "linux")
    assert error.value.code == 2
    assert "--adb" in str(error.value) and "ANDROID_HOME" in str(error.value)
    with pytest.raises(device_transport.DeviceError):
        device_adb.find_adb(str(tmp_path / "gone"), {}, none_on_path, "linux")


def test_only_an_intact_png_is_returned_from_damaged_data():
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    head = struct.pack(">IIBBBBB", 3, 2, 8, 6, 0, 0, 0)
    chunks = chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(bytes(26))) + chunk(b"IEND", b"")
    good = device_adb.PNG_SIGNATURE + chunks
    assert device_adb.whole_png(b"note\n" + good + b"tail") == good
    rng = random.Random(8)  # noqa: S311 - seeded test data
    for _ in range(500):
        data = bytearray(good)
        if rng.randrange(2):
            del data[rng.randrange(len(data)) :]
        else:
            data[rng.randrange(len(data))] ^= rng.randrange(1, 256)
        assert device_adb.whole_png(bytes(data)) is None
