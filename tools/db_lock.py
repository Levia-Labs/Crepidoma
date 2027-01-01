"""Read a live database's files without getting in its writer's way, and see whether one writes.

Usage: imported by ``db_open``; not run on its own.

Nothing here takes a lock. A writer is seen by the lock bytes SQLite documents (the file format's
"lock-byte page"): on POSIX ``F_GETLK`` asks who holds them, on Windows a read of a byte another
process has locked for itself fails. A WAL writer locks none of these, and needs no refusal:
recovery takes only committed frames.
"""

from __future__ import annotations

import os
import struct
import sys
from pathlib import Path
from typing import BinaryIO

PENDING = 0x40000000  # then one RESERVED byte and the 510 bytes of the SHARED range
SHARED_FIRST = PENDING + 2
SPAN = 512
# Windows: CreateFileW access, sharing (read, write, delete), disposition and attribute values.
GENERIC_READ = 0x80000000
SHARE_ALL = 0x00000001 | 0x00000002 | 0x00000004
OPEN_EXISTING = 3
ATTRIBUTE_NORMAL = 0x80


def _windows_open(path: Path) -> BinaryIO:
    import ctypes
    import msvcrt
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.restype = wintypes.HANDLE
    create.argtypes = (
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    )
    handle = create(str(path), GENERIC_READ, SHARE_ALL, None, OPEN_EXISTING, ATTRIBUTE_NORMAL, None)
    if handle == wintypes.HANDLE(-1).value:
        error = ctypes.WinError(ctypes.get_last_error())
        error.filename = str(path)
        raise error
    return os.fdopen(msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY), "rb", buffering=0)


def shared_open(path: Path) -> BinaryIO:
    """The file for reading, while others may still read, write, rename or delete it."""
    return _windows_open(path) if sys.platform == "win32" else path.open("rb", buffering=0)


def _windows_writing(path: Path) -> bool:
    # PENDING and RESERVED together, then one byte of the range an exclusive writer holds.
    with shared_open(path) as handle:
        for at, size in ((PENDING, 2), (SHARED_FIRST, 1)):
            handle.seek(at)
            try:
                handle.read(size)
            except PermissionError:
                return True
    return False


def _posix_writing(path: Path) -> bool | None:
    import fcntl

    # struct flock differs by system; elsewhere the question is not asked.
    if sys.platform == "linux" and sys.maxsize > 2**32:
        asked = struct.pack("hhqqi", fcntl.F_RDLCK, os.SEEK_SET, PENDING, SPAN, 0)
        kind_at = 0
    elif sys.platform == "darwin":
        asked = struct.pack("qqihh", PENDING, SPAN, 0, fcntl.F_RDLCK, os.SEEK_SET)
        kind_at = struct.calcsize("qqi")
    else:
        return None
    with shared_open(path) as handle:
        # Asks only: a read lock here would be refused by a writer's lock, never by a reader's.
        answer = fcntl.fcntl(handle.fileno(), fcntl.F_GETLK, asked)
    return struct.unpack_from("h", answer, kind_at)[0] != fcntl.F_UNLCK


def writing(path: Path) -> bool | None:
    """Whether a program holds a writer's lock on the database; None when that cannot be asked."""
    try:
        return _windows_writing(path) if sys.platform == "win32" else _posix_writing(path)
    except OSError:
        return None
