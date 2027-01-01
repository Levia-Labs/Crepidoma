"""Install an Android app bundle (.aab) on a connected device through bundletool.

Usage: device_bundle.py APP.aab [--serial S] [--adb PATH] [--bundletool PATH] [--java PATH]
       [--local-testing] [--apks OUT.apks] [--report FILE]
       [--keystore FILE --key-alias NAME --ks-pass-env VAR [--key-pass-env VAR]]

Without signing inputs bundletool signs with the Android debug key. `[device]` keys `keystore`,
`key_alias`, `ks_pass_env` and `key_pass_env` stand in for the arguments. Passwords are read only
from the named environment variables and handed to bundletool in private temporary files.
--local-testing makes on-demand asset packs install from the device. bundletool is found, never
downloaded: --bundletool (jar or launcher), then BUNDLETOOL_JAR, then PATH. Nothing is
uninstalled. Exit 0 ok, 1 a step failed, 2 usage or a tool not found, 3 no usable device.
"""

import argparse
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

from device_adb import AdbTransport, find_adb
from device_transport import (
    DeviceError,
    execute,
    output,
    select,
    settings,
    utf8_console,
    write_report,
)
from project_root import repo_top

VARIABLE_RE = re.compile(r"[A-Za-z_]\w*", re.ASCII)
Key = tuple[Path, str, list[str]]  # keystore, alias, passwords (keystore first, then key)


def build_parser() -> argparse.ArgumentParser:
    # No abbreviations: `--ks-pass SECRET` must not be read as `--ks-pass-env`.
    parser = argparse.ArgumentParser(description="Install an .aab.", allow_abbrev=False)
    parser.add_argument("aab", type=Path)
    for name in ("--serial", "--adb", "--bundletool", "--java", "--key-alias"):
        parser.add_argument(name)
    parser.add_argument("--ks-pass-env", help="NAME of the variable with the keystore password")
    parser.add_argument("--key-pass-env", help="NAME of the variable with the key password")
    parser.add_argument("--keystore", type=Path)
    parser.add_argument("--apks", type=Path, help="keep the built split APKs here")
    parser.add_argument("--local-testing", action="store_true")
    parser.add_argument("--report", type=Path)
    return parser


def find_java(given: str | None) -> str:
    if given:
        if not Path(given).is_file():
            raise DeviceError(f"--java: no file {given}", 2)
        return str(Path(given).resolve())
    if home := os.environ.get("JAVA_HOME"):
        tool = Path(
            home, "bin", "java.exe" if sys.platform == "win32" else "java"
        )  # scrub:allow JDK layout
        if tool.is_file():
            return str(tool)
    if found := shutil.which("java"):
        return found
    raise DeviceError("java not found: pass --java or set JAVA_HOME", 2)


def find_bundletool(given: str | None, java: str | None) -> list[str]:
    """The command that starts bundletool: a jar needs java, a launcher on PATH does not."""
    source = given or os.environ.get("BUNDLETOOL_JAR")
    if source:
        if not Path(source).is_file():
            raise DeviceError(f"--bundletool / BUNDLETOOL_JAR: no file {source}", 2)
        tool = str(Path(source).resolve())
    else:
        tool = shutil.which("bundletool")
        if not tool:
            raise DeviceError("bundletool not found: pass --bundletool or set BUNDLETOOL_JAR", 2)
    return [find_java(java), "-jar", tool] if tool.lower().endswith(".jar") else [tool]


def password(variable: str, flag: str) -> str:
    """The value is never echoed, and neither is a "name" that may be a pasted password."""
    if not VARIABLE_RE.fullmatch(variable):
        raise DeviceError(f"{flag} takes the NAME of an environment variable", 2)
    value = os.environ.get(variable)
    if not value:
        raise DeviceError(f"the variable named by {flag} is not set", 2)
    return value


def signing(args: argparse.Namespace, cwd: Path) -> Key | None:
    """What signs the APKs; None leaves it to bundletool's debug key."""
    config = settings(cwd)
    keystore = args.keystore
    if not keystore and config.get("keystore"):
        keystore = repo_top(cwd) / str(config["keystore"])
    alias = args.key_alias or config.get("key_alias")
    store_var = args.ks_pass_env or config.get("ks_pass_env")
    key_var = args.key_pass_env or config.get("key_pass_env")
    if not any((keystore, alias, store_var, key_var)):
        return None
    needed = (("keystore", keystore), ("key-alias", alias), ("ks-pass-env", store_var))
    missing = [f"--{n} / [device] {n.replace('-', '_')}" for n, value in needed if not value]
    if missing:
        raise DeviceError(f"signing also needs {', '.join(missing)}", 2)
    passwords = [password(str(store_var), "--ks-pass-env")]
    if key_var:
        passwords.append(password(str(key_var), "--key-pass-env"))
    if not Path(keystore).is_file():
        raise DeviceError(f"no keystore file: {keystore}")
    return Path(keystore).resolve(), str(alias), passwords


def signing_flags(key: Key, scratch: Path) -> list[str]:
    """bundletool's `file:` form keeps passwords out of the process list."""
    keystore, alias, passwords = key
    flags = [f"--ks={keystore}", f"--ks-key-alias={alias}"]
    for option, value in zip(("--ks-pass", "--key-pass"), passwords, strict=False):
        path = scratch / f"{option.strip('-')}.txt"
        path.write_text(value, encoding="utf-8")
        flags.append(f"{option}=file:{path}")
    return flags


def build_and_install(args: argparse.Namespace, key: Key | None, adb: str, serial: str) -> None:
    tool = find_bundletool(args.bundletool, args.java)
    inputs = [args.aab, *([key[0]] if key else [])]
    with tempfile.TemporaryDirectory() as folder:  # private to this user, removed with the secrets
        scratch = Path(folder)
        apks = args.apks.resolve() if args.apks else scratch / "app.apks"
        apks.parent.mkdir(parents=True, exist_ok=True)
        target = [f"--adb={adb}", f"--device-id={serial}"]
        build = [*tool, "build-apks", f"--bundle={args.aab.resolve()}", f"--output={apks}"]
        build += ["--overwrite", "--connected-device", *target]
        build += ["--local-testing"] if args.local_testing else []
        build += signing_flags(key, scratch) if key else []
        installing = [*tool, "install-apks", f"--apks={apks}", *target]
        log = ""
        for step, command in (("build-apks", build), ("install-apks", installing)):
            done = execute(command, timeout=900)
            said = output(done)
            for secret in key[2] if key else []:
                said = said.replace(secret, "***")
            log += said
            write_report(args.report, log, inputs)
            if done.returncode:
                last = "\n".join(said.strip().splitlines()[-5:])[-800:]
                raise DeviceError(f"{step} failed (nothing was uninstalled):\n{last}")


def install(args: argparse.Namespace) -> str:
    apks = args.apks
    if apks and (apks.suffix.lower() != ".apks" or apks.resolve() == args.aab.resolve()):
        raise DeviceError(f"--apks must be a new .apks file, not {apks}", 2)
    if args.aab.suffix.lower() != ".aab":
        raise DeviceError(f"not an .aab file: {args.aab}", 2)
    key = signing(args, Path.cwd())
    if not args.aab.is_file():
        raise DeviceError(f"no file: {args.aab}")
    find_bundletool(args.bundletool, args.java)  # missing tools are reported before the device
    adb = find_adb(args.adb)
    named = args.serial or os.environ.get("ANDROID_SERIAL")
    serial = select(AdbTransport(adb).devices(), named).serial
    build_and_install(args, key, adb, serial)
    mode = " with local testing" if args.local_testing else ""
    return f"installed {args.aab.name} on {serial}{mode}"


def main(argv: list[str] | None = None) -> int:
    utf8_console()
    args, unknown = build_parser().parse_known_args(argv)
    try:
        if unknown:  # option names only: a value may be a password typed by mistake
            names = " ".join(w.partition("=")[0] for w in unknown if w.startswith("--"))
            raise DeviceError(f"unknown arguments {names}; passwords go through --ks-pass-env", 2)
        print(install(args))
        return 0
    except DeviceError as error:
        print(f"device:bundle: {error}", file=sys.stderr)
        return error.code
    except OSError as error:
        print(f"device:bundle: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
