# /// script
# requires-python = ">=3.12"
# dependencies = ["playwright>=1.49"]
# ///
"""Sign in by hand, or save the draft texts of a store listing to a file; writes nothing there.

Usage: store_portal_browse.py login
       store_portal_browse.py read [--out FILE.json]

Both need [store.portal] enabled = true in crepidoma.toml and are refused inside an agent shell.
No password is ever asked for, read, typed or stored: the person types it into the browser.
"""

import sys
from pathlib import Path

import store_portal_config as config
import store_portal_page as engine
import store_portal_session as session
from store_common import Parser, StoreError, say


def login(_) -> int:
    settings = config.load(Path.cwd())
    with session.browser(settings, headed=True) as page:
        say("Sign in in the browser window, two-factor included. Waiting.")
        engine.wait_for_person(page, settings)
    say("signed in; the session is kept until task store:portal:logout")
    return 0


def read(options) -> int:
    cwd = Path.cwd()
    settings = config.load(cwd)
    out = config.chosen(cwd, options.out, settings.draft, "--out", "draft_file")
    if out.suffix != ".json" or out == settings.listing:
        raise StoreError("the draft file is a .json file of its own, never the listing file")
    with session.browser(settings, settings.headed is True, writing=False) as page:
        texts = engine.read_all(page, settings, settings.pages)
    config.write_texts(out, texts)
    say(f"saved {len(texts)} field(s) of the draft to {out.name}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = Parser(prog="store_portal_browse.py", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(required=True)
    commands.add_parser("login").set_defaults(run=login)
    reading = commands.add_parser("read")
    reading.add_argument("--out")
    reading.set_defaults(run=read)

    def body() -> int:
        options = parser.parse(argv)
        session.refuse_agent()
        return options.run(options)

    return session.run(body)


if __name__ == "__main__":
    sys.exit(main())
