"""Run a command, and on timeout end the whole process tree it started, and nothing else.

POSIX gives the command a process group of its own. Windows has no such group to kill, so the tree
is walked by parent id and start time: a process older than its parent-by-id belongs to an earlier
process that had the same id.
"""

import contextlib
import ctypes
import os
import signal
import subprocess
import sys
from collections.abc import Callable, Iterable

# PROCESS_TERMINATE, PROCESS_QUERY_LIMITED_INFORMATION and SYNCHRONIZE, as Windows defines them.
ACCESS = 0x0001 | 0x1000 | 0x00100000  # scrub:allow Win32 access
PROCESS_SNAPSHOT, STILL_RUNNING = 0x2, 0x102
# A process can start another while the list is read; a further pass picks it up.
PASSES = 5


class Entry(ctypes.Structure):
    """PROCESSENTRY32W."""

    _fields_ = [
        ("size", ctypes.c_uint32),
        ("usage", ctypes.c_uint32),
        ("pid", ctypes.c_uint32),
        ("heap", ctypes.c_size_t),
        ("module", ctypes.c_uint32),
        ("threads", ctypes.c_uint32),
        ("parent", ctypes.c_uint32),
        ("priority", ctypes.c_int32),
        ("flags", ctypes.c_uint32),
        ("name", ctypes.c_wchar * 260),
    ]


def kernel32() -> ctypes.CDLL:
    library = ctypes.WinDLL("kernel32", use_last_error=True)
    handle, number, flag = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int
    stamp, entry = ctypes.POINTER(ctypes.c_uint64), ctypes.POINTER(Entry)
    for name, result, arguments in (
        ("CreateToolhelp32Snapshot", handle, (number, number)),
        ("Process32FirstW", flag, (handle, entry)),
        ("Process32NextW", flag, (handle, entry)),
        ("OpenProcess", handle, (number, flag, number)),
        ("GetProcessTimes", flag, (handle, stamp, stamp, stamp, stamp)),
        ("TerminateProcess", flag, (handle, number)),
        ("WaitForSingleObject", number, (handle, number)),
        ("CloseHandle", flag, (handle,)),
    ):
        function = getattr(library, name)
        function.restype, function.argtypes = result, arguments
    return library


def snapshot(kernel: ctypes.CDLL) -> list[tuple[int, int]]:
    """(pid, parent pid) of every process."""
    listing = kernel.CreateToolhelp32Snapshot(PROCESS_SNAPSHOT, 0)
    entry, found = Entry(size=ctypes.sizeof(Entry)), []
    more = kernel.Process32FirstW(listing, ctypes.byref(entry))
    while more:
        found.append((entry.pid, entry.parent))
        more = kernel.Process32NextW(listing, ctypes.byref(entry))
    kernel.CloseHandle(listing)
    return found


def running(pid: int) -> bool:
    """Windows only: whether the process is there and has not ended."""
    kernel = kernel32()
    handle = kernel.OpenProcess(ACCESS, False, pid)
    if not handle:
        return False
    try:
        return kernel.WaitForSingleObject(handle, 0) == STILL_RUNNING
    finally:
        kernel.CloseHandle(handle)


def descendants(
    root: int, table: list[tuple[int, int]], born: Callable, known: Iterable[int] = ()
) -> set[int]:
    """root, those already known, and every process under them that is no older than its parent."""
    found = {pid: born(pid) for pid in (root, *known)}
    grown = True
    while grown:
        grown = False
        for pid, parent in table:
            if pid in found or found.get(parent) is None:
                continue
            started = born(pid)
            if started is not None and started >= found[parent]:
                found[pid], grown = started, True
    return set(found)


def end_windows(root: int) -> None:
    kernel = kernel32()
    # Held open to the end: an id that is held cannot be handed to another process.
    handles = {}

    def born(pid: int) -> int | None:
        if pid not in handles:
            handle = kernel.OpenProcess(ACCESS, False, pid)
            if not handle:
                return None
            handles[pid] = handle
        times = [ctypes.c_uint64() for _ in range(4)]
        read = kernel.GetProcessTimes(handles[pid], *map(ctypes.byref, times))
        return times[0].value if read else None

    try:
        ended: set[int] = set()
        for _ in range(PASSES):
            new = descendants(root, snapshot(kernel), born, ended) - ended
            if not new:
                break
            for pid in new & handles.keys():
                kernel.TerminateProcess(handles[pid], 1)
            ended |= new
    finally:
        for handle in handles.values():
            kernel.CloseHandle(handle)


def end(process: subprocess.Popen) -> None:
    with contextlib.suppress(OSError):
        if sys.platform == "win32":
            end_windows(process.pid)
        else:
            os.killpg(process.pid, signal.SIGKILL)
    process.kill()
    process.wait()


def run(command: list[str], *, timeout: float, **options: object) -> subprocess.CompletedProcess:
    """subprocess.run for output sent to files, leaving nothing behind when it does not finish."""
    own_group = sys.platform != "win32"
    process = subprocess.Popen(command, start_new_session=own_group, **options)
    try:
        process.wait(timeout)
    except BaseException:
        end(process)
        raise
    return subprocess.CompletedProcess(command, process.returncode)
