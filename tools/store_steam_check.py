"""Validate a Steam app and its depot folders before an upload; uploads nothing.

Usage: store_steam_check.py [--app ID] [--depot ID=DIR ...] [--desc TEXT] [--report FILE]
Missing values come from crepidoma.toml: [store.steam] app and description,
and [store.steam.depots] ID = "DIR".
"""

import re
import sys
from dataclasses import dataclass
from pathlib import Path

from store_common import Parser, StoreError, emit, guarded, located, section, size_text, walk

ID = re.compile(r"[0-9]{1,10}")
# Folder names Unity itself writes into a player build and marks as not to be shipped.
NOT_TO_SHIP = ("_backupthisfolder_butdontshipit", "_donotship")
# Debug symbol formats of the Microsoft, Mono, Apple and ELF toolchains.
SYMBOL_SUFFIXES = (".pdb", ".mdb", ".dsym", ".dbg", ".debug", ".sym")
# Key stores and Unity license files.
SECRET_SUFFIXES = (".pfx", ".p12", ".jks", ".keystore", ".ppk", ".ulf")
SECRET_NAMES = ("id_rsa", "id_ed25519", "id_ecdsa")  # scrub:allow OpenSSH key name
# Valve's names: the steamcmd program and the files of its cached login (also ssfn*).
STEAM_NAMES = ("steamcmd", "steamcmd.exe", "steamcmd.sh", "config.vdf", "loginusers.vdf")
KEY_SUFFIXES = (".pem", ".key")  # often public certificates: refused only with a private key inside
SECRET_CONFIG = ("password", "passwd", "guard", "token", "secret")


@dataclass(frozen=True)
class Plan:
    app: str
    depots: list[tuple[str, Path]]
    description: str


def add_arguments(parser: Parser) -> None:
    parser.add_argument("--app", help="Steam app id ([store.steam] app)")
    parser.add_argument("--depot", action="append", metavar="ID=DIR", help="depot id and folder")
    parser.add_argument("--desc", help="build description ([store.steam] description)")
    parser.add_argument("--report", help="write every finding and size to this file")


def number(value: object, what: str) -> str:
    text = str(value if value is not None else "").strip()
    if not ID.fullmatch(text) or not int(text):
        raise StoreError(f"{what} is required and must be a non-zero number")
    return text


def load_plan(args, cwd: Path) -> Plan:
    config = section(cwd, "steam")
    stored = [key for key in config if any(word in key.lower() for word in SECRET_CONFIG)]
    if stored:
        raise StoreError(f"remove {', '.join(stored)} from [store.steam]: never store a credential")
    app = number(args.app or config.get("app"), "--app or [store.steam] app")
    table = config.get("depots") or {}
    if not isinstance(table, dict):
        raise StoreError('[store.steam.depots] must be a table of ID = "DIR"')
    if args.depot:
        pairs = [(item.partition("=")[0], item.partition("=")[2], True) for item in args.depot]
    else:
        pairs = [(key, value, False) for key, value in table.items()]
    if not pairs:
        raise StoreError("--depot ID=DIR or [store.steam.depots] is required")
    depots: list[tuple[str, Path]] = []
    for key, folder, given in pairs:
        depot = number(key, "the depot id in --depot ID=DIR or [store.steam.depots]")
        path = located(cwd, str(folder) if given else None, None if given else folder)
        if path is None:
            raise StoreError(f"depot {depot}: a folder is required (--depot ID=DIR)")
        if depot in dict(depots):
            raise StoreError(f"depot {depot} is listed twice")
        depots.append((depot, path))
    description = str(args.desc or config.get("description") or "").strip()
    if not description:
        raise StoreError("--desc or [store.steam] description is required")
    if not description.isprintable() or '"' in description or "\\" in description:
        raise StoreError("the description must be one line without quotes or backslashes")
    return Plan(app, depots, description)


def refusal(relative: str, is_folder: bool, path: Path) -> str:
    """Why this entry must not be uploaded, or an empty string."""
    name = relative.rsplit("/", 1)[-1].lower()
    if is_folder and any(mark in name for mark in NOT_TO_SHIP):
        return "a folder Unity marks as not to ship"
    if name == ".git":
        return "a git folder or link"
    if name.endswith(SYMBOL_SUFFIXES):
        return "debug symbols"
    if is_folder:
        return ""
    if name == "steam_appid.txt":
        return "a development file"
    if name in STEAM_NAMES or name.startswith("ssfn"):
        return "steamcmd or its cached login"
    if name in SECRET_NAMES or name.endswith(SECRET_SUFFIXES):
        return "a secret"
    if name == ".env" or name.startswith(".env."):
        return "a secret environment file"
    if name.endswith(KEY_SUFFIXES):
        with path.open("rb") as handle:
            if b"PRIVATE KEY" in handle.read(1_000_000):
                return "a private key"
    return ""


def check(plan: Plan) -> tuple[list[str], list[str], list[str]]:
    """Problems, one size line per depot and one size line per file."""
    problems: list[str] = []
    sizes: list[str] = []
    listing: list[str] = []
    for depot, folder in plan.depots:
        if not folder.is_dir():
            problems.append(f"depot {depot}: folder {folder} does not exist")
            continue
        files, folders, links = walk(folder)
        total = 0
        for relative in files:
            size = (folder / relative).stat().st_size
            total += size
            listing.append(f"{depot} {size} {relative}")
        sizes.append(f"depot {depot}: {len(files)} file(s), {size_text(total)}, {folder.name}")
        if not total:
            problems.append(f"depot {depot}: {folder} is empty")
        problems += [f"depot {depot}: link, not checked: {link}" for link in links]
        for relative, is_folder in [*((f, True) for f in folders), *((f, False) for f in files)]:
            why = refusal(relative, is_folder, folder / relative)
            if why:
                problems.append(f"depot {depot}: forbidden, {why}: {relative}")
    return problems, sizes, listing


def main(argv: list[str] | None = None) -> int:
    parser = Parser(description=__doc__.splitlines()[0])
    add_arguments(parser)

    def body() -> int:
        args = parser.parse(argv)
        plan = load_plan(args, Path.cwd())
        problems, sizes, listing = check(plan)
        verdict = (
            f"FAIL steam check: {len(problems)} problem(s)"
            if problems
            else f"ok steam check: app {plan.app}, {len(plan.depots)} depot(s)"
        )
        if args.report:
            emit([*sizes, *problems, *listing], verdict, args.report)
        else:
            emit([*sizes, *problems], verdict)
        return 1 if problems else 0

    return guarded(body)


if __name__ == "__main__":
    sys.exit(main())
