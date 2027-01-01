"""Android transport over adb: finding adb, parsing its device list, the device commands.

Usage: from device_adb import AdbTransport, find_adb
"""

import os
import re
import shlex
import shutil
import struct
import sys
import zlib
from collections.abc import Callable, Mapping
from pathlib import Path

from device_transport import Device, DeviceError, execute, output

# Android Studio's documented default SDK folder per OS: (environment variable, folders below it).
DEFAULT_SDK = {
    "win32": ("LOCALAPPDATA", "Android", "Sdk"),
    "darwin": ("HOME", "Library", "Android", "sdk"),
    "linux": ("HOME", "Android", "Sdk"),
}
SDK_VARIABLES = ("ANDROID_HOME", "ANDROID_SDK_ROOT")  # read by the Android build tools
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_SAMPLES = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}  # PNG specification: samples per pixel by colour type
MAX_IMAGE_BYTES = 256_000_000  # upper bound of an inflated screenshot


def find_adb(
    given: str | None = None,
    env: Mapping[str, str] = os.environ,
    which: Callable[[str], str | None] = shutil.which,
    system: str = sys.platform,
) -> str:
    """--adb, then the SDK variables, then PATH, then the default SDK folder."""
    if given:
        if not Path(given).is_file():
            raise DeviceError(f"--adb: no file {given}", 2)
        return str(Path(given).resolve())
    name = "adb.exe" if system == "win32" else "adb"
    for variable in SDK_VARIABLES:
        if env.get(variable) and (tool := Path(env[variable], "platform-tools", name)).is_file():
            return str(tool)
    if found := which("adb"):
        return found
    variable, *parts = DEFAULT_SDK.get(system, DEFAULT_SDK["linux"])
    if (
        env.get(variable)
        and (tool := Path(env[variable], *parts, "platform-tools", name)).is_file()
    ):
        return str(tool)
    raise DeviceError("adb not found: pass --adb or set ANDROID_HOME", 2)


def parse_devices(text: str) -> list[Device]:
    """The rows of `adb devices -l` below its header."""
    _, _, body = text.partition("List of devices attached")
    found = []
    for line in body.splitlines():
        words = line.split()
        if len(words) < 2 or words[0] == "*":
            continue
        model = next((w.removeprefix("model:") for w in words if w.startswith("model:")), "")
        found.append(Device(words[0], words[1], model))
    return found


def inflates(header: bytes, packed: bytes) -> bool:
    """True when the image data is a complete stream of exactly the size the header announces."""
    if len(header) != 13:
        return False
    width, height, depth, kind, _, _, interlace = struct.unpack(">IIBBBBB", header)
    samples = PNG_SAMPLES.get(kind)
    size = height * (1 + (width * (samples or 0) * depth + 7) // 8)
    if not samples or interlace or not 0 < size <= MAX_IMAGE_BYTES:
        return False
    stream = zlib.decompressobj()
    try:
        raw = stream.decompress(packed, size + 1)
    except zlib.error:
        return False
    return stream.eof and len(raw) == size


def whole_png(data: bytes) -> bytes | None:
    """The PNG in the data, signature to IEND, when every chunk and the image are intact."""
    start = data.find(PNG_SIGNATURE)  # screencap may print a warning before the image
    if start < 0:
        return None
    at, header, packed = start + len(PNG_SIGNATURE), b"", []
    while at + 12 <= len(data):
        length, tag = struct.unpack(">I4s", data[at : at + 8])
        end = at + 12 + length
        stored = data[end - 4 : end]
        if end > len(data) or zlib.crc32(data[at + 4 : end - 4]) != int.from_bytes(stored):
            return None
        if tag == b"IHDR":
            header = data[at + 8 : end - 4]
        elif tag == b"IDAT":
            packed.append(data[at + 8 : end - 4])
        elif tag == b"IEND":
            return data[start:end] if inflates(header, b"".join(packed)) else None
        at = end
    return None


def text_arguments(text: str) -> list[str]:
    """Quoted arguments for `input text`, one command each.

    `input text` turns `%s` into a space, so a literal `%s` is split over two commands.
    """
    if not text or not all(" " <= char <= "~" for char in text):
        raise DeviceError("text must be printable ASCII, which is all `input text` can type", 2)
    return [shlex.quote(part.replace(" ", "%s")) for part in re.split(r"(?<=%)(?=s)", text)]


class AdbTransport:
    def __init__(self, adb: str):
        self.adb = adb

    def run(self, serial: str, *args: str, timeout: int = 120, check: bool = True):
        done = execute([self.adb, "-s", serial, *args], timeout)
        if check and done.returncode:
            raise DeviceError(f"adb {args[0]} failed: {output(done).strip()[-300:]}")
        return done

    def devices(self) -> list[Device]:
        done = execute([self.adb, "devices", "-l"])
        if done.returncode:
            raise DeviceError(f"adb devices failed: {output(done).strip()[-300:]}")
        return parse_devices(output(done))

    def screenshot(self, serial: str) -> bytes:
        done = self.run(serial, "exec-out", "screencap", "-p")
        if image := whole_png(done.stdout):
            return image
        if PNG_SIGNATURE in done.stdout:
            raise DeviceError("the screenshot is truncated or damaged")
        # exec-out reports no exit status, so the device's own words are all there is.
        said = output(done).strip()[-300:] or "no output"
        raise DeviceError(f"screencap failed on the device: {said}")

    def tap(self, serial: str, x: int, y: int, ms: int = 0) -> None:
        if ms:  # a swipe that does not move is a held finger
            self.swipe(serial, (x, y), (x, y), ms)
        else:
            self.run(serial, "shell", f"input tap {int(x)} {int(y)}")

    def swipe(self, serial: str, start: tuple[int, int], end: tuple[int, int], ms: int) -> None:
        points = " ".join(str(int(v)) for v in (*start, *end, ms))
        self.run(serial, "shell", f"input swipe {points}")

    def type_text(self, serial: str, text: str) -> None:
        for argument in text_arguments(text):
            self.run(serial, "shell", f"input text {argument}")

    def app_log(self, serial: str, package: str, level: str) -> tuple[str, list[str]]:
        """The process id and buffered log lines of the running app. The buffer is not cleared."""
        words = output(self.run(serial, "shell", f"pidof {package}", check=False)).split()
        if not words or not words[0].isdigit():
            raise DeviceError(f"{package} is not running; --crash reads the crash buffer", 3)
        command = ("logcat", "-d", "-v", "threadtime", f"--pid={words[0]}", f"*:{level}")
        return words[0], output(self.run(serial, *command)).splitlines()

    def crash_log(self, serial: str) -> list[str]:
        command = ("logcat", "-b", "crash", "-d", "-v", "threadtime")
        return output(self.run(serial, *command)).splitlines()

    def install(self, serial: str, app: Path) -> None:
        """Replace in place (`-r` keeps the app's data); never uninstall to make it fit."""
        done = self.run(serial, "install", "-r", str(app), timeout=900, check=False)
        text = output(done).strip()
        if done.returncode or "Success" not in text:
            last = text.splitlines()[-1][:300] if text else "no output"
            raise DeviceError(f"install failed (nothing was uninstalled): {last}")
