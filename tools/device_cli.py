"""Screenshot, touch, type, read the log of and install on a connected Android device.

Usage: device_cli.py list | shot --out FILE.png | tap X Y [--ms N] | swipe X Y X2 Y2 [--ms N]
       | text STRING | log [--package ID] [--level L] [--lines N] [--crash] [--report FILE]
       | install APP.apk
Every command takes --serial S (or ANDROID_SERIAL) and --adb PATH; a device must be named when
several are connected. Coordinates are screen pixels. log takes the package from --package or
`[device] package`. Nothing is uninstalled, cleared or reset. Exit 0 ok, 1 failed, 2 usage or adb
not found, 3 no usable device or app not running.
"""

import argparse
import os
import re
import sys
from pathlib import Path

from device_adb import AdbTransport, find_adb
from device_transport import (
    READY,
    DeviceError,
    Transport,
    package_name,
    select,
    utf8_console,
    write_report,
)

LEVELS = ("V", "D", "I", "W", "E", "F")  # logcat priorities
ERROR_LINE = re.compile(r"^\S+\s+\S+\s+\d+\s+\d+\s+[EF]\s")  # logcat's threadtime format
COMMANDS = ("list", "shot", "tap", "swipe", "text", "log", "install")


def whole(text: str) -> int:
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return value


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--serial")
    common.add_argument("--adb")
    parser = argparse.ArgumentParser(description="Act on a connected device.")
    sub = parser.add_subparsers(dest="command", required=True)
    add = {name: sub.add_parser(name, parents=[common]) for name in COMMANDS}
    add["shot"].add_argument("--out", type=Path, required=True)
    for name in ("x", "y"):
        add["tap"].add_argument(name, type=whole)
    add["tap"].add_argument("--ms", type=whole, default=0, help="hold this long")
    for name in ("x", "y", "x2", "y2"):
        add["swipe"].add_argument(name, type=whole)
    add["swipe"].add_argument("--ms", type=whole, default=300)
    add["text"].add_argument("value")
    add["log"].add_argument("--package")
    add["log"].add_argument("--level", choices=LEVELS, default="V")
    add["log"].add_argument("--lines", type=whole, default=500, help="keep the last N")
    add["log"].add_argument("--crash", action="store_true", help="read the crash buffer")
    add["log"].add_argument("--report", type=Path)
    add["install"].add_argument("app", type=Path)
    return parser


def tail(lines: list[str]) -> list[str]:
    """The last lines that fit the receipt."""
    kept, size = [], 800
    for line in reversed(lines[-15:]):
        size -= len(line[:160]) + 1
        if size < 0:
            break
        kept.append(line[:160])
    return kept[::-1]


def log(transport: Transport, serial: str, args: argparse.Namespace, package: str | None) -> str:
    if package:
        pid, lines = transport.app_log(serial, package, args.level)
        head = f"{package} pid={pid}"
    else:
        head, lines = "crash buffer", transport.crash_log(serial)
    lines = lines[-args.lines :] if args.lines else []
    errors = sum(bool(ERROR_LINE.match(line)) for line in lines)
    write_report(args.report, "".join(f"{line}\n" for line in lines))
    return "\n".join([f"{head} lines={len(lines)} errors={errors}", *tail(lines)])


def checked(args: argparse.Namespace) -> str | None:
    """Every input is checked before a device is touched. Returns the package for `log`."""
    if args.command == "shot" and args.out.suffix.lower() != ".png":
        raise DeviceError(f"--out must be a .png file: {args.out}", 2)
    if args.command == "install":
        if args.app.suffix.lower() != ".apk":
            raise DeviceError("install takes an .apk; use device:bundle for an .aab", 2)
        if not args.app.is_file():
            raise DeviceError(f"no file: {args.app}")
    if args.command == "log" and not args.crash:
        return package_name(args.package, Path.cwd())
    return None


def listing(devices: list, serial: str | None) -> int:
    for device in devices[:20]:
        print(f"{device.serial} {device.state} {device.model}".rstrip())
    if serial or not any(device.state == READY for device in devices):
        select(devices, serial)  # raises for a missing or unready device
    return 0


def act(args: argparse.Namespace) -> int:
    package = checked(args)
    transport = AdbTransport(find_adb(args.adb))
    devices = transport.devices()
    if args.command == "list":
        return listing(devices, args.serial)
    serial = select(devices, args.serial or os.environ.get("ANDROID_SERIAL")).serial
    if args.command == "shot":
        data = transport.screenshot(serial)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_bytes(data)
        print(f"{args.out} {len(data)} bytes")
    elif args.command == "tap":
        transport.tap(serial, args.x, args.y, args.ms)
        print(f"tapped {args.x},{args.y} on {serial}")
    elif args.command == "swipe":
        transport.swipe(serial, (args.x, args.y), (args.x2, args.y2), args.ms)
        print(f"swiped {args.x},{args.y} to {args.x2},{args.y2} on {serial}")
    elif args.command == "text":
        transport.type_text(serial, args.value)
        print(f"typed {len(args.value)} characters on {serial}")
    elif args.command == "log":
        print(log(transport, serial, args, package))
    else:
        transport.install(serial, args.app.resolve())
        print(f"installed {args.app.name} on {serial}")
    return 0


def main(argv: list[str] | None = None) -> int:
    utf8_console()
    args = build_parser().parse_args(argv)
    try:
        return act(args)
    except DeviceError as error:
        print(f"device:{args.command}: {error}", file=sys.stderr)
        return error.code
    except OSError as error:
        print(f"device:{args.command}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
