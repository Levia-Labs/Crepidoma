"""Compare the saved draft texts with the listing file, or sign out; opens no browser.

Usage: store_portal.py diff [--draft FILE] [--listing FILE] [--report FILE]
       store_portal.py logout

diff needs [store.portal] enabled = true in crepidoma.toml and exits 1 on a difference.
logout removes the saved browser profile and needs no config.
"""

import sys
from pathlib import Path

import store_portal_config as config
import store_portal_session as session
from store_common import Parser, StoreError, emit, say


def diff(options) -> int:
    cwd = Path.cwd()
    settings = config.load(cwd)
    draft_file = config.chosen(cwd, options.draft, settings.draft, "--draft", "draft_file")
    listing = config.chosen(cwd, options.listing, settings.listing, "--listing", "listing")
    if not draft_file.is_file():
        raise StoreError("no draft file yet; the account owner runs task store:portal:read")
    draft = config.load_texts(draft_file, settings.names(), allow_empty=True)
    wanted = config.load_texts(listing, settings.names())
    missing = ", ".join(name for name in wanted if name not in draft)
    if missing:
        raise StoreError(f"the draft file lacks {missing}; run task store:portal:read again")
    changed = config.differences(draft, wanted)
    verdict = f"{len(changed)} field(s) differ" if changed else "the draft matches the listing"
    emit(config.diff_lines(draft, wanted), verdict, options.report)
    return 1 if changed else 0


def logout(_) -> int:
    say("signed out; the browser profile is removed" if session.remove() else "no saved sign-in")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = Parser(prog="store_portal.py", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(required=True)
    compare = commands.add_parser("diff")
    compare.add_argument("--draft")
    compare.add_argument("--listing")
    compare.add_argument("--report")
    compare.set_defaults(run=diff)
    commands.add_parser("logout").set_defaults(run=logout)

    def body() -> int:
        options = parser.parse(argv)
        return options.run(options)

    return session.run(body)


if __name__ == "__main__":
    sys.exit(main())
