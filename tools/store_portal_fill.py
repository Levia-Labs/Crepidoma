# /// script
# requires-python = ">=3.12"
# dependencies = ["playwright>=1.49"]
# ///
"""Write the listing texts that differ into the draft; you save it, the tool reads it back.

Usage: CONFIRM=yes store_portal_fill.py [--listing FILE]

Needs [store.portal] enabled = true in crepidoma.toml and is refused inside an agent shell.
The full diff is printed before anything is typed. By default you press the portal's save
button yourself; with auto_save = true the tool clicks the configured save-draft button.
"""

import os
import queue
import sys
import threading
from collections.abc import Callable
from pathlib import Path

import store_portal_config as config
import store_portal_page as engine
import store_portal_session as session
from store_common import Parser, say


def _key() -> bytes:
    # The raw descriptor: a thread blocked in sys.stdin would hold its lock at exit.
    return os.read(sys.stdin.fileno(), 1024)


def waiter(settings, key: Callable[[], object] = _key):
    """ask(page config) for apply: tell the person what to do, answer once they press Enter."""
    answers: queue.Queue = queue.Queue()

    def listen() -> None:
        while key():
            answers.put(True)

    listener = threading.Thread(target=listen, daemon=True)

    def ask(page) -> Callable[[], bool]:
        while not answers.empty():
            answers.get_nowait()
        if not listener.is_alive():
            listener.start()
        say(
            f"page {page.name}: check the fields in the browser window, press the portal's own "
            f"save button yourself, then press Enter here. Waiting {settings.save_wait} s at most."
        )
        sys.stdout.flush()
        return lambda: not answers.empty()

    return ask


def fill(options, env) -> int:
    session.refuse_agent(env)
    if env.get("CONFIRM") != "yes":
        raise session.NotNow("fill writes into the draft and needs CONFIRM=yes")
    cwd = Path.cwd()
    settings = config.load(cwd)
    listing = config.chosen(cwd, options.listing, settings.listing, "--listing", "listing")
    wanted = config.load_texts(listing, settings.names())
    pages = [page for page in settings.pages if page.fields.keys() & wanted.keys()]
    ask, headed = None, settings.headed is True
    if not settings.auto_save:
        if settings.headed is False or not session.has_screen(env, sys.platform):
            raise session.NotNow(
                "saving by hand needs a visible browser; drop headed = false or set auto_save"
            )
        ask, headed = waiter(settings), True
    with session.browser(settings, headed, writing=True) as page:
        draft = engine.read_all(page, settings, pages, wanted)
        changed = config.differences(draft, wanted)
        if not changed:
            say("the draft matches the listing; nothing written")
            return 0
        for line in config.diff_lines(draft, wanted):
            say(line)
        say(f"writing {len(changed)} field(s): {', '.join(changed)}")
        saved: list[str] = []
        for target in pages:
            new = {name: wanted[name] for name in target.fields if name in changed}
            if not new:
                continue
            try:
                engine.apply(page, settings, target, draft, new, ask)
            except session.Stop:
                if saved:
                    say(f"saved and verified before the stop: page {', '.join(saved)}")
                raise
            saved.append(target.name)
    say(f"{len(changed)} field(s) saved and verified by reading the reloaded draft")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = Parser(prog="store_portal_fill.py", description=__doc__.splitlines()[0])
    parser.add_argument("--listing")
    return session.run(lambda: fill(parser.parse(argv), os.environ))


if __name__ == "__main__":
    sys.exit(main())
