"""Files `git grep` passes over as binary: UTF-16 text is decoded to be searched, the rest named.

Usage: imported by ``asset_unused``; not run on its own.
"""

from __future__ import annotations

import tempfile
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

import asset_index as ai
import asset_unused_models as models

# Images, audio, video and fonts never hold a reference to another asset. Model sources do name
# files, and are read by their own rule.
MEDIA = frozenset(
    (
        *(".png", ".jpg", ".jpeg", ".tga", ".tif", ".tiff", ".psd", ".psb", ".bmp", ".gif"),
        *(".exr", ".hdr", ".dds", ".iff", ".pict", ".pct", ".ktx", ".ktx2", ".astc", ".webp"),
        *(".ico", ".icns", ".cur", ".xcf"),
        *(".wav", ".mp3", ".ogg", ".aif", ".aiff", ".flac", ".m4a", ".aac", ".wma", ".opus"),
        *(".mod", ".it", ".s3m", ".xm"),
        *(".mp4", ".mov", ".avi", ".webm", ".ogv", ".mpg", ".mpeg", ".m4v", ".wmv", ".asf"),
        *(".ttf", ".otf", ".ttc", ".dfont", ".fon", ".woff", ".woff2"),
    )
)
EXEMPT = MEDIA | models.SEARCHABLE | models.OPAQUE
HEAD = 8000  # bytes git looks at for a NUL before calling a file binary


def _look(path: Path) -> tuple[str | None, bool]:
    """(the text of a UTF-16 file, whether no search can read the file)."""
    try:
        with path.open("rb") as handle:
            head = handle.read(HEAD)
            # FF FE 00 00 opens UTF-32, which is left unread.
            if head.startswith((b"\xff\xfe", b"\xfe\xff")) and head[:4] != b"\xff\xfe\0\0":
                return (head + handle.read()).decode("utf-16", "replace"), False
    except OSError:
        return None, True
    # A pointer whose content Git LFS has not fetched says nothing about what the file holds.
    return None, b"\0" in head or head.startswith(models.LFS_POINTER)


@contextmanager
def decoded(root: Path, files: list[str]) -> Iterator[list[str]]:
    """Inside, searches also read the UTF-16 files among ``files``; yields the unreadable ones."""
    wanted = [
        f for f in files if PurePosixPath(f).suffix.lower() not in EXEMPT and (root / f).is_file()
    ]
    with ThreadPoolExecutor(32) as pool:
        looked = list(zip(wanted, pool.map(_look, [root / f for f in wanted]), strict=True))
    with tempfile.TemporaryDirectory(prefix="asset-utf16-") as folder:
        mirror = None
        for path, (text, _) in looked:
            if text is not None:
                mirror = Path(folder)
                (mirror / path).parent.mkdir(parents=True, exist_ok=True)
                (mirror / path).write_text(text, encoding="utf-8", newline="")
        with ai.also_searched(mirror):
            yield sorted(path for path, (_, blind) in looked if blind)
