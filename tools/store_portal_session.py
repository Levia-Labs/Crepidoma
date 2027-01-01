"""Who may run the store:portal tools, where the sign-in is kept, and the browser on it.

Usage: from store_portal_session import browser, profile, refuse_agent, remove, run

The browser profile holds the session cookies, worth as much as a password: it lives in a
per-user state folder outside any repository, private to the user, and logout removes it.
"""

import contextlib
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

from store_common import guarded, hide, say
from store_portal_barrier import check_blocked, install
from store_portal_config import Settings, Stop

MARKER = "crepidoma-portal-state"
INSTALL = 'uv run --with "playwright>=1.49" playwright install chromium'
# While writing: no new windows, no requests put off until the page is left, and no shared
# workers, whose requests the barrier would not see.
# Chromium names the FetchLater feature FetchLaterAPI; both spellings are given.
WRITING_ARGS = (
    "--block-new-web-contents",
    "--disable-features=FetchLater,FetchLaterAPI,SharedWorker",
)


class NotNow(Exception):
    """A gate is closed. Exit code 3."""


def refuse_agent(env: Mapping[str, str] | None = None) -> None:
    # Claude Code sets CLAUDECODE in the shells it runs commands in.
    if (os.environ if env is None else env).get("CLAUDECODE"):
        raise NotNow("only the account owner runs this, in their own terminal; never an agent")


def has_screen(env: Mapping[str, str], platform: str) -> bool:
    """Whether a browser window can be shown; Linux names its display in the environment."""
    return not platform.startswith("linux") or bool(
        env.get("DISPLAY") or env.get("WAYLAND_DISPLAY")
    )


def run(body: Callable[[], int]) -> int:
    """guarded, plus the portal exit codes; the home folder, which names the user, is masked."""
    home = Path.home()
    if len(home.parts) > 1:
        for spelling in (str(home), home.as_posix(), str(home).replace("\\", "\\\\")):
            hide(spelling)

    def caught() -> int:
        try:
            return body()
        except NotNow as error:
            say(f"refused: {error}", sys.stderr)
            return 3
        except Stop as error:
            say(f"stopped: {error}", sys.stderr)
            return 1

    return guarded(caught)


def state_dir(env: Mapping[str, str] | None = None) -> Path:
    """XDG_STATE_HOME, else the platform's per-user state folder, then crepidoma/portal."""
    env = os.environ if env is None else env
    base = env.get("XDG_STATE_HOME")
    if base and not Path(base).is_absolute():
        base = None
    if not base and os.name == "nt":
        base = env.get("LOCALAPPDATA")
    if not base:
        home = Path.home()
        if os.name == "nt":
            base = home / "AppData" / "Local"  # scrub:allow Windows folder
        elif sys.platform == "darwin":
            base = home / "Library" / "Application Support"
        else:
            base = home / ".local" / "state"  # scrub:allow XDG state folder
    return Path(base) / "crepidoma" / "portal"  # scrub:allow own cache folder


def _private(folder: Path) -> None:
    """Make folder readable by this user only; refuse one that cannot be made so."""
    if folder.is_symlink() or folder.is_junction():
        raise Stop("the portal state folder is a link; remove it")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name != "nt":
        if folder.stat().st_uid != os.getuid():
            raise Stop("the portal state folder belongs to another user")
        folder.chmod(0o700)
        return
    user = "\\".join(filter(None, (os.environ.get("USERDOMAIN"), os.environ.get("USERNAME"))))
    rights = ["icacls", str(folder), "/inheritance:r", "/grant:r", f"{user}:(OI)(CI)F"]
    if not user or subprocess.run(rights, capture_output=True, check=False).returncode:
        raise Stop("could not make the portal state folder private to this user")


def profile() -> Path:
    """The browser profile folder, created private."""
    folder = state_dir()
    if any((above / ".git").exists() for above in (folder, *folder.resolve().parents)):
        raise Stop("the state folder is inside a repository; set XDG_STATE_HOME outside it")
    if folder.is_dir() and not (folder / MARKER).is_file() and any(folder.iterdir()):
        raise Stop("the portal state folder was not created by this tool; move it away")
    _private(folder)
    (folder / MARKER).touch(mode=0o600)
    _private(folder / "profile")
    return folder / "profile"


def remove() -> bool:
    """Delete the saved sign-in; False when there is none."""
    folder = state_dir()
    if not folder.exists():
        return False
    if folder.is_symlink() or folder.is_junction() or not (folder / MARKER).is_file():
        raise Stop("the portal state folder was not created by this tool; not removed")
    had = (folder / "profile").exists()
    if had:  # first, so that a held file leaves the marker and logout can be run again
        shutil.rmtree(folder / "profile")
    shutil.rmtree(folder)
    return had


@contextlib.contextmanager
def browser(settings: Settings, headed: bool, writing: bool | None = None):
    """One page of one browser on the saved profile. With writing set (read False, fill True)
    the barrier limits what it may send; at login the person is left alone. Browser errors are
    reported by kind only: their text can hold page content and addresses with tokens."""
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError as error:
        raise Stop("playwright is missing; run the store:portal task, which fetches it") from error
    folder = profile()
    os.umask(0o077)
    with sync_playwright() as runner:
        try:
            context = runner.chromium.launch_persistent_context(
                str(folder),
                headless=not headed,
                accept_downloads=False,
                # A service worker would send requests past the barrier.
                service_workers="block",
                args=list(WRITING_ARGS) if writing else [],
            )
        except Error as error:
            raise Stop(
                f"the browser did not start; close other portal windows or run: {INSTALL}"
            ) from error
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.set_default_timeout(settings.timeout * 1000)
            if writing is not None:
                install(page, settings.hosts, writing, settings.refused)
            yield page
            check_blocked(page)
        except Error as error:
            check_blocked(page)
            raise Stop(f"browser step failed ({type(error).__name__})") from None
        finally:
            with contextlib.suppress(Error):
                context.close()
