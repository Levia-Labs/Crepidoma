"""Open a private copy of a SQLite database that can only be read.

Usage: imported by ``db_query``; not run on its own.

The database itself is never opened by SQLite, so no lock is taken on it and nothing is written
beside it, even while a program uses it: its bytes, and those of its ``-wal`` or ``-journal``, are
copied to a private temporary folder, and read again to see that nothing moved meanwhile. Nothing
is copied while a writer holds its lock (``db_lock``): without a journal, a half-done write would
look like data. A copy
without side files is opened read-only and immutable. SQLite's authorizer refuses every action that
is not reading.
"""

from __future__ import annotations

import contextlib
import hashlib
import shutil
import sqlite3
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path

import db_lock

# The side files SQLite names after a database; -shm is only an index of the -wal and is rebuilt.
SIDE = ("-wal", "-journal")
ALL_SIDE = (*SIDE, "-shm")
ATTEMPTS = 3
PAUSE = 0.2
MAX_VALUE = 10_000_000  # bytes of one text or blob value
WRITING = "a program is writing to the database; try again when it has finished (--wait S)"
CHANGING = "the database keeps changing or is locked for reading; try again when it is quiet"
READING = frozenset(
    (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE)
)
# Pragmas that only report: these take the name of a table or index ...
ABOUT = frozenset(
    ("foreign_key_list", "index_info", "index_list", "index_xinfo", "table_info", "table_xinfo")
)
# ... and these only report while they get no value. FTS5 reads data_version by itself.
PLAIN = frozenset(
    (
        "application_id",
        "data_version",
        "encoding",
        "journal_mode",
        "page_count",
        "page_size",
        "schema_version",
        "user_version",
    )
)


class Busy(Exception):
    """The database would not hold still, or another program forbids reading it."""


def authorize(action: int, first: str | None, second: str | None, *_: object) -> int:
    """SQLite asks this before every action of a statement; only reading is let through."""
    if action == sqlite3.SQLITE_PRAGMA:
        name = (first or "").lower()
        allowed = name in ABOUT or (name in PLAIN and second is None)
    elif action == sqlite3.SQLITE_FUNCTION:
        allowed = (second or "").lower() != "load_extension"
    else:
        allowed = action in READING
    return sqlite3.SQLITE_OK if allowed else sqlite3.SQLITE_DENY


def beside(path: Path, suffix: str) -> Path:
    return path.with_name(f"{path.name}{suffix}")


def _digest(path: Path) -> str | None:
    try:
        with db_lock.shared_open(path) as handle:
            return hashlib.file_digest(handle, "sha256").hexdigest()
    except FileNotFoundError:
        return None


def copy_once(source: Path, target: Path) -> None:
    with db_lock.shared_open(source) as original, target.open("wb") as copy:
        shutil.copyfileobj(original, copy)


def _copy(source: Path, target: Path) -> list[tuple[Path, str | None]]:
    """Copy the database and its side files; (original, digest of what was taken) of each."""
    taken = []
    for suffix in ("", *SIDE):
        copy = beside(target, suffix)
        copy.unlink(missing_ok=True)
        with contextlib.suppress(FileNotFoundError):
            copy_once(beside(source, suffix), copy)
        taken.append((beside(source, suffix), _digest(copy)))
    return taken


def _snapshot(source: Path, folder: Path, wait: float) -> tuple[Path, bool]:
    """(a copy as things were at one moment, whether writers could be looked for); Busy otherwise.

    A writer is looked for before and after the copy, and the bytes are compared last.
    """
    target = folder / "copy.db"
    deadline = time.monotonic() + wait
    tries = 0
    while True:
        tries += 1
        reason = WRITING
        before = db_lock.writing(source)
        if not before:
            reason = CHANGING
            with contextlib.suppress(PermissionError):
                taken = _copy(source, target)
                after = db_lock.writing(source)
                if after:
                    reason = WRITING
                elif all(_digest(original) == digest for original, digest in taken):
                    return target, before is not None and after is not None
        if time.monotonic() >= deadline and (reason == WRITING or tries >= ATTEMPTS):
            raise Busy(reason)
        time.sleep(PAUSE)


def _connect_virtual(db: sqlite3.Connection) -> None:
    """Read the schema, which recovers a copy, and connect its virtual tables before the guard.

    A module such as R-Tree prepares its own write statements when it connects, which the
    authorizer would refuse; connected now, it only reads for the statements that follow.
    """
    listing = "SELECT name FROM sqlite_master WHERE sql LIKE 'CREATE VIRTUAL%'"
    for (name,) in db.execute(listing).fetchall():
        quoted = name.replace('"', '""')
        with contextlib.suppress(sqlite3.Error):  # a module this build lacks fails when asked for
            db.execute(f'SELECT * FROM "{quoted}" LIMIT 0').close()  # noqa: S608


@contextlib.contextmanager
def read_only(source: Path, wait: float) -> Iterator[tuple[sqlite3.Connection, bool]]:
    """(a connection to a copy of ``source`` that can only read, whether writers were looked for).

    A writer is waited for ``wait`` seconds. ValueError for no such file, Busy for one that will
    not hold still.
    """
    if not source.is_file():
        raise ValueError(f"no such database file: {source.name}")
    source = source.resolve()  # SQLite names the side files after a link's target
    with tempfile.TemporaryDirectory(prefix="db-read-") as folder:
        copy, looked = _snapshot(source, Path(folder), wait)
        pending = any(beside(copy, s).is_file() and beside(copy, s).stat().st_size for s in SIDE)
        # A copy with a -wal or a journal needs recovery, which writes: to the copy.
        query = "mode=rw" if pending else "mode=ro&immutable=1"
        db = sqlite3.connect(f"{copy.as_uri()}?{query}", uri=True, isolation_level=None)
        try:
            db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_VALUE)
            db.text_factory = lambda raw: raw.decode("utf-8", "replace")
            _connect_virtual(db)
            db.set_authorizer(authorize)
            yield db, looked
        finally:
            db.close()
