"""The per-user list of repos: where it lives, how it is read and written, what it may hold.

Usage: from repos_list import list_path, load, save
The list is JSON, `{"repos": [{"path": ..., "url": ..., "name": ...}]}`. It is per user, lies
outside any repository and is never written into one. `~` and variables are expanded in paths, so
one file can serve several machines.
"""

import json
import os
import re
import sys
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

ENV = "CREPIDOMA_REPOS_FILE"
NEVER = "the repo list is per user and is never written into a tracked file or any repository"
SCHEMES = ("https", "http", "ssh", "git", "file")


class ListError(ValueError):
    """The list file cannot be read or must not be written. Exit code 2."""


@dataclass
class Repo:
    name: str
    path: Path
    url: str = ""
    problem: str = ""


def list_path(
    argument: str | None, env: Mapping[str, str] = os.environ, platform: str = sys.platform
) -> Path:
    """Argument, then CREPIDOMA_REPOS_FILE, then the per-user config folder of the platform."""
    chosen = argument or env.get(ENV)
    if chosen:
        return Path(chosen).expanduser().absolute()
    if platform == "win32":
        base = Path(
            env.get("APPDATA")
            or Path.home() / "AppData" / "Roaming"  # scrub:allow Windows profile folder
        )
    elif platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(env.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "crepidoma" / "repos.json"  # scrub:allow own config file


def url_problem(url: str) -> str:
    """Why this remote must not be handed to `git clone`, else the empty string."""
    if not url or not url.isprintable():
        return "url is empty or holds control characters"
    if url.startswith("-"):
        return "url starts with '-'"
    if "::" in url.split("/", 3)[0]:
        return "url names a remote helper"
    scheme, separator, rest = url.partition("://")
    if not separator:
        if "::" in url:
            return "url names a remote helper"
        # Neither `host:path` nor rooted: it would resolve against whatever folder runs it.
        relative = ":" not in url.split("/")[0] and not url.startswith(("/", "\\", "~"))
        return "url is a relative path" if relative else ""
    if scheme.lower() not in SCHEMES:
        return "url scheme is not one of " + ", ".join(SCHEMES)
    authority = rest.split("/", 1)[0]
    if authority.startswith("-") or authority.rpartition("@")[2].startswith("-"):
        return "url host starts with '-'"
    return "url names a remote helper" if "::" in url and "[" not in authority else ""


def strip_credentials(url: str) -> str:
    """Drop a password or token from a URL so it is neither stored nor printed."""
    if "://" not in url:
        return url
    try:
        parts = urlsplit(url)
    except ValueError:
        return re.sub(r"//[^/]*@", "//", url)
    if "@" not in parts.netloc:
        return url
    userinfo, _, host = parts.netloc.rpartition("@")
    user = userinfo.split(":", 1)[0]
    if parts.scheme.lower() == "ssh" and user:
        host = f"{user}@{host}"
    return urlunsplit(parts._replace(netloc=host))


def portable(path: Path, home: Path | None = None) -> str:
    """`~/...` for a path under the home folder, so the same line works for another user name."""
    home = (home or Path.home()).resolve()
    try:
        return "~/" + path.resolve().relative_to(home).as_posix()
    except ValueError:
        return str(path.resolve())


def _read(path: Path) -> dict:
    if not path.is_file():
        return {"repos": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        entries = data["repos"]
        if any(not isinstance((item or {}).get("path"), str) for item in entries):
            raise ValueError("every entry needs a 'path' string")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise ListError(f"cannot read {path}: {error}") from error
    return data


def _repo(item: dict) -> Repo:
    path = Path(os.path.expandvars(item["path"])).expanduser()
    url = str(item.get("url") or "")
    problem = "" if path.is_absolute() else f"path is not absolute: {item['path']}"
    if url and not problem:
        problem = url_problem(url)
    return Repo(str(item.get("name") or path.name or item["path"]), path, url, problem)


def load(path: Path) -> list[Repo]:
    repos = [_repo(item) for item in _read(path)["repos"]]
    names = [repo.name for repo in repos]
    for repo in repos:
        if names.count(repo.name) > 1:
            repo.name = str(repo.path)
    return repos


def check_writable(path: Path) -> None:
    """Refuse a target inside a git work tree or a git folder."""
    resolved = path.resolve()
    if ".git" in resolved.parts or any((up / ".git").exists() for up in resolved.parents):
        raise ListError(f"refused: {path} is inside a git repository; {NEVER}")


def save(path: Path, added: list[dict]) -> None:
    """Append entries, keeping what is there; the write is atomic."""
    check_writable(path)
    data = _read(path)
    data["repos"] = [*data["repos"], *added]
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", newline="\n", dir=path.parent, suffix=".tmp", delete=False
    ) as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    Path(handle.name).replace(path)
