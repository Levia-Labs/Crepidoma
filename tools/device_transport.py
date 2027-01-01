"""What every device platform shares: the transport interface, device choice, checks and errors.

Usage: from device_transport import DeviceError, Transport, select

A platform implements Transport; device_adb.AdbTransport is the Android one. No method may
uninstall an app, clear its data or reset the device.
"""

import re
import subprocess
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from project_root import RootError, config_table

# Android applicationId rules: dot-separated identifiers, at least two, each starting with a letter.
PACKAGE_RE = re.compile(r"[A-Za-z]\w*(\.[A-Za-z]\w*)+", re.ASCII)
READY = "device"  # the state adb prints for a usable device
# Windows runs these through cmd.exe, which reads these characters in arguments as syntax.
BATCH_SUFFIXES = (".bat", ".cmd")
CMD_METACHARACTERS = frozenset('&|<>^%!"()\r\n')


class DeviceError(Exception):
    """A message and the exit code: 1 failure, 2 usage or missing tool, 3 no usable device."""

    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Device:
    serial: str
    state: str
    model: str


class Transport(Protocol):
    def devices(self) -> list[Device]: ...
    def screenshot(self, serial: str) -> bytes: ...
    def tap(self, serial: str, x: int, y: int, ms: int = 0) -> None: ...
    def swipe(self, serial: str, start: tuple[int, int], end: tuple[int, int], ms: int) -> None: ...
    def type_text(self, serial: str, text: str) -> None: ...
    def app_log(self, serial: str, package: str, level: str) -> tuple[str, list[str]]: ...
    def crash_log(self, serial: str) -> list[str]: ...
    def install(self, serial: str, app: Path) -> None: ...


def select(devices: list[Device], serial: str | None) -> Device:
    """The named device, or the only ready one; never a guess between several."""
    if serial:
        for device in devices:
            if device.serial == serial:
                if device.state != READY:
                    raise DeviceError(f"device {serial} is {device.state}", 3)
                return device
        raise DeviceError(f"device {serial} is not connected", 3)
    ready = [device for device in devices if device.state == READY]
    if len(ready) > 1:
        names = ", ".join(device.serial for device in ready[:8])
        raise DeviceError(f"{len(ready)} devices ({names}); pass --serial or set ANDROID_SERIAL", 2)
    if not ready:
        states = ", ".join(f"{device.serial} is {device.state}" for device in devices[:4])
        raise DeviceError(f"no device ready{f' ({states})' if states else ''}", 3)
    return ready[0]


def check_batch(command: list[str]) -> None:
    """Refuse what cmd.exe could misread when the program is a batch file. Values are not echoed."""
    launcher = command[0].rstrip(" .")  # Windows drops these from a file name
    if not launcher.lower().endswith(BATCH_SUFFIXES):
        return
    found = set(launcher) & (CMD_METACHARACTERS - set("()"))
    found |= {char for argument in command[1:] for char in argument if char in CMD_METACHARACTERS}
    if found:
        raise DeviceError(
            f"{Path(launcher).name} is a batch file and cmd.exe would misread "
            f"{' '.join(map(repr, sorted(found)))} in its command; use an .exe or the .jar",
            2,
        )


def utf8_console() -> None:
    """A piped Windows console encodes as cp1252 and cannot print every path or log line."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def execute(command: list[str], timeout: int = 120) -> subprocess.CompletedProcess[bytes]:
    """Run without a host shell. Messages never repeat the arguments."""
    check_batch(command)
    try:
        return subprocess.run(command, capture_output=True, check=False, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise DeviceError(f"{Path(command[0]).stem} gave no answer in {timeout} s") from None
    except OSError as error:
        raise DeviceError(f"cannot run {command[0]}: {error.strerror}", 2) from None


def output(done: subprocess.CompletedProcess[bytes]) -> str:
    return (done.stdout + done.stderr).decode("utf-8", "replace").replace("\r", "")


def settings(cwd: Path) -> dict[str, object]:
    """The `[device]` table of `crepidoma.toml`."""
    try:
        return config_table(cwd, "device")
    except RootError as error:
        raise DeviceError(str(error), 2) from error


def package_name(given: str | None, cwd: Path) -> str:
    """The app to act on: argument, then config, no default. It reaches a device shell."""
    name = given or settings(cwd).get("package")
    if not name:
        raise DeviceError("no package: pass --package or set package under [device]", 2)
    if not isinstance(name, str) or not PACKAGE_RE.fullmatch(name):
        raise DeviceError(f"not a package name: {name!r}", 2)
    return name


def write_report(path: Path | None, text: str, inputs: Iterable[Path] = ()) -> None:
    if path is None:
        return
    if any(path.resolve() == item.resolve() for item in inputs):
        raise DeviceError(f"--report would overwrite an input: {path}", 2)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
