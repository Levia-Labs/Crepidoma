"""Run one command and, on a timeout or interrupt, stop every process it started.

Usage: import docker_proc
A process group on POSIX, a job object on Windows; only this command's own tree is touched.
"""

import contextlib
import ctypes
import os
import signal
import subprocess
from ctypes import wintypes
from pathlib import Path

DRAIN = 10.0


def windows_job(process: subprocess.Popen):
    """(kernel32, job holding the child), or (kernel32, None) when Windows refuses."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    job = kernel32.CreateJobObjectW(None, None)
    if job and kernel32.AssignProcessToJobObject(job, int(process._handle)):
        return kernel32, job
    if job:
        kernel32.CloseHandle(job)
    return kernel32, None


class Tree:
    """The child and its descendants."""

    def __init__(self, process: subprocess.Popen):
        self.process = process
        self.kernel32, self.job = windows_job(process) if os.name == "nt" else (None, None)

    def kill(self) -> None:
        if os.name != "nt":
            with contextlib.suppress(ProcessLookupError):  # the group has already ended
                os.killpg(self.process.pid, signal.SIGKILL)
        elif self.job:
            self.kernel32.TerminateJobObject(self.job, 1)
        elif self.process.poll() is None:
            command = ["taskkill", "/T", "/F", "/PID", str(self.process.pid)]
            subprocess.run(command, capture_output=True, check=False)

    def close(self) -> None:
        if self.job:
            self.kernel32.CloseHandle(self.job)


def run(argv: list[str], cwd: Path | None, timeout: float | None) -> tuple[int, str, str]:
    """(exit code, stdout, stderr); raises TimeoutExpired after the tree is gone."""
    process = subprocess.Popen(
        argv,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        errors="replace",
        start_new_session=os.name != "nt",
    )
    tree = Tree(process)
    try:
        out, err = process.communicate(timeout=timeout)
    except BaseException:
        tree.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.communicate(timeout=DRAIN)
        raise
    finally:
        tree.close()
    return process.returncode, out, err
