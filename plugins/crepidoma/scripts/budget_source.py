"""Where budget.py reads the windows: the usage endpoint, else Claude Code itself.

The endpoint is asked once, with the token from the Claude credentials; when it cannot be read,
`claude -p /usage` answers. Both fit inside the time the hook waits for budget.py.
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime

import budget_claude
import budget_usage
from budget_auth import token

USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
ENDPOINT_SECONDS = 8
# For both attempts together; hooks_budget waits BUDGET_TIMEOUT (30 s) for the whole run.
TOTAL_SECONDS = 26
SOURCES = {"endpoint": "usage endpoint", "claude": 'Claude Code (claude -p "/usage")'}


def endpoint(timeout: float = ENDPOINT_SECONDS) -> tuple[dict | None, str]:
    """The endpoint's payload, or None and the reason it could not be read."""
    # Before the credentials: tests, and hooks of the query budget.py runs, read neither.
    if os.environ.get(budget_claude.GUARD):
        return None, f"Usage reading is switched off ({budget_claude.GUARD} is set)."
    access = token()
    if access is None:
        where = (
            "credentials file or login Keychain" if sys.platform == "darwin" else "credentials file"
        )
        return None, f"No OAuth access token in the {where} (API-key auth, or not logged in)."
    request = urllib.request.Request(
        USAGE_URL,
        headers={"Authorization": "Bearer " + access, "Content-Type": "application/json"},
    )
    if not USAGE_URL.startswith("https://"):
        return None, "Usage URL must be https."
    try:
        # USAGE_URL is a module constant checked above; never a caller-supplied scheme.
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310  # nosemgrep
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        if error.code == 401:
            return None, "401: access token expired. Run any `claude` command, then retry."
        if error.code == 429:
            return None, "429: usage endpoint rate-limiting. Not an exhausted allowance."
        return None, f"HTTP {error.code} from the usage endpoint."
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as error:
        return None, f"Could not read the usage endpoint: {error}"
    if not isinstance(payload, dict):
        return None, "Usage endpoint returned an unexpected shape."
    return payload, ""


def from_claude(timeout: float) -> tuple[dict | None, str]:
    """Claude Code's parsed report; whether its windows can be trusted is budget_usage.problem."""
    text, reason = budget_claude.ask(timeout)
    if text is None:
        return None, reason
    return budget_usage.parse(text, datetime.now(UTC)), ""


def fetch() -> tuple[dict | None, str]:
    """The usage payload, or None and why neither source gave one."""
    started = time.monotonic()
    payload, reason = endpoint(ENDPOINT_SECONDS)
    if payload is not None:
        return payload, ""
    left = max(1.0, TOTAL_SECONDS - (time.monotonic() - started))
    report, failed = from_claude(left)
    if report is not None:
        # With unread lines the windows still go on, marked: budget.load refuses to judge them.
        if report["windows"]:
            return budget_usage.payload(report), ""
        failed = budget_usage.problem(report)
    return None, f"{reason}\nClaude Code: {failed}"
