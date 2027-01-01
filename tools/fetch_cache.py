"""Per-user cache of fetched bodies, their validators and unfinished downloads.

Usage: from fetch_cache import cache_dir, prepare, Entry
"""

import hashlib
import json
import os
import sys
from collections.abc import Mapping
from pathlib import Path

ENV = "CREPIDOMA_FETCH_CACHE"


def cache_dir(
    argument: str | None, env: Mapping[str, str] = os.environ, platform: str = sys.platform
) -> Path:
    """Argument, then CREPIDOMA_FETCH_CACHE, then the per-user cache folder of the platform."""
    chosen = argument or env.get(ENV)
    if chosen:
        return Path(chosen).expanduser().absolute()
    if env.get("XDG_CACHE_HOME"):
        base = Path(env["XDG_CACHE_HOME"])
    elif platform == "win32" and env.get("LOCALAPPDATA"):
        base = Path(env["LOCALAPPDATA"])
    elif platform == "darwin":
        base = Path.home() / "Library" / "Caches"  # scrub:allow macOS cache folder
    else:
        base = Path.home() / ".cache"
    return base / "crepidoma" / "fetch"  # scrub:allow own cache folder


def prepare(folder: Path) -> Path:
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if hasattr(os, "getuid") and folder.stat().st_uid != os.getuid():
        raise PermissionError(f"cache folder {folder} belongs to another user")
    return folder


class Entry:
    """The files of one URL: `body` when complete, `part` while not."""

    def __init__(self, folder: Path, url: str):
        key = hashlib.sha256(url.encode("utf-8")).hexdigest()
        self.body = folder / f"{key}.body"
        self.part = folder / f"{key}.part"
        self.meta = folder / f"{key}.json"
        self.part_meta = folder / f"{key}.part.json"

    @staticmethod
    def read(path: Path) -> dict[str, str]:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return value if isinstance(value, dict) else {}

    def conditions(self) -> dict[str, str]:
        """Headers that resume the partial file, else ask only for a changed resource."""
        validator = self.read(self.part_meta).get("validator")
        if validator and self.part.is_file() and self.part.stat().st_size:
            return {"Range": f"bytes={self.part.stat().st_size}-", "If-Range": validator}
        if not self.body.is_file():
            return {}
        meta = self.read(self.meta)
        headers = {"If-None-Match": meta.get("etag"), "If-Modified-Since": meta.get("modified")}
        return {key: value for key, value in headers.items() if value}

    def start_part(self, etag: str, modified: str) -> None:
        """Remember what the partial file is a part of; without a validator it cannot resume."""
        validator = etag if etag and not etag.startswith("W/") else modified
        self.part_meta.write_text(
            json.dumps({"validator": validator, "etag": etag, "modified": modified}),
            encoding="utf-8",
        )

    def finish(self) -> None:
        self.part.replace(self.body)
        self.part_meta.replace(self.meta)

    def drop_part(self) -> None:
        self.part.unlink(missing_ok=True)
        self.part_meta.unlink(missing_ok=True)
