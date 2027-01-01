"""Print a clickable file link for each path, in the form the running OS opens.

Usage: file_link.py PATH [PATH ...]

Relative paths resolve against the current folder. Windows gives file:///C:/..., and a Git Bash
path (/c/...) is read as its drive path; a network path gives file://host/share/.... WSL gives
file://wsl.localhost/<distro>/..., which a Windows host opens. macOS and Linux give file:///....
Spaces and non-ASCII are percent-encoded.

The link is printed bare: some terminals and multiplexers are not known to Claude Code as
hyperlink-capable, and there only a visible URI can be detected and clicked, never a label.

Exit codes: 0 every path exists, 1 a path is missing (its link is still printed), 2 usage.
"""

from __future__ import annotations

import ntpath
import os
import posixpath
import re
import sys
from pathlib import Path
from urllib.parse import quote

MSYS_DRIVE = re.compile(r"^/([A-Za-z])(?=/|$)")


def windows_path(path: str) -> str:
    """Read a Git Bash drive path as a drive-letter one; leave any other path alone.

    `/c/dir` becomes `C:/dir`.  scrub:allow invented example
    """
    return MSYS_DRIVE.sub(lambda match: f"{match.group(1).upper()}:", path)


def file_link(path: str, *, system: str, base: str, wsl_distro: str | None = None) -> str:
    """Return the file URI for `path` on `system` ("nt" or "posix"); relative paths join `base`."""
    if system == "nt":
        full = ntpath.normpath(ntpath.join(base, windows_path(path))).replace("\\", "/")
        # A network path (//host/share) already carries the host slot of the URI.
        return ("file:" if full.startswith("//") else "file:///") + quote(full, safe="/:")
    full = posixpath.normpath(posixpath.join(base, path))
    host = f"wsl.localhost/{quote(wsl_distro)}" if wsl_distro else ""
    return f"file://{host}{quote(full)}"


def main(argv: list[str]) -> int:
    if not argv:
        print("usage: file_link.py PATH [PATH ...]", file=sys.stderr)
        return 2
    missing = 0
    distro = os.environ.get("WSL_DISTRO_NAME")
    for raw in argv:
        link = file_link(raw, system=os.name, base=str(Path.cwd()), wsl_distro=distro)
        exists = Path(windows_path(raw) if os.name == "nt" else raw).exists()
        missing += not exists
        print(link if exists else f"missing: {link}")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
