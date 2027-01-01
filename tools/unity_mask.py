"""Keep the home folder and the user name out of lines that are printed or written.

Usage:
    imported by unity_log.py; it has no command line of its own.

A project's folder is cut away, so its files read relative to it; a home folder, this machine's
or the one of the machine that wrote a log, and the user name become `~`. Where the end of a
folder name with spaces cannot be told, the rest of the line up to a separator goes with it.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from urllib.parse import unquote

# Users' folders as Windows (also through shares, WSL, Cygwin and Git Bash), macOS and Linux lay
# them out.
FOLDERS = r"(?:Users|home|Documents and Settings)"
SHARE = (
    r"(?:(?:(?<![\w:])|(?<=-[IL]))(?:\\\\|//)|(?<=file:)//)[^\\/\r\n\"']+(?:[\\/]+[^\\/\r\n\"']+)*?"
)
MOUNTED = r"(?:/(?:mnt|cygdrive|media|Volumes)(?:/[^\\/\r\n\"']+)*?|/[a-z](?=/Users))"
USERS_FOLDER = rf"(?:{SHARE}|{MOUNTED}|[a-z]:)?[\\/]+{FOLDERS}[\\/]+"
# A name may hold spaces, commas, brackets and quotes: it ends only at what no name can hold.
NAME = r"[^\\/\r\n\t\"<>|:*?]+"
# In a single-quoted path the last quote that no letter follows closes it.
QUOTED_HOME = re.compile(rf"(?i)(?<='){USERS_FOLDER}{NAME}(?='(?!\w))")
ANY_HOME = re.compile(rf"(?i)(?:(?<![\w.\-~])|(?<=-[IL])){USERS_FOLDER}{NAME}")
FILE_URL = re.compile(r"(?i)\bfile:[^\s\"<>]+")
USER_VARIABLES = ("USERNAME", "USER", "LOGNAME")
# A shorter user name is a common word or letter: it is masked only as a folder of a path.
WORD_LENGTH = 3


def folder_pattern(path: str) -> str | None:
    """A regex for this folder with either slash; None for a root or drive, which hides all."""
    parts = [part for part in re.split(r"[\\/]+", path) if part]
    if not parts or (len(parts) == 1 and parts[0].endswith(":")):
        return None
    lead = r"[\\/]+" if path[0] in "\\/" else ""
    return r"(?<![\w.\-])" + lead + r"[\\/]+".join(map(re.escape, parts))


def masker(home: Path, env: Mapping[str, str], projects: Iterable[str]) -> Callable[[str], str]:
    """A function that masks one line."""
    rules: list[tuple[re.Pattern, str]] = []
    # Projects first and longest first: they mostly lie inside the home folder.
    for project in sorted(set(projects), key=len, reverse=True):
        absolute = re.match(r"(?:[A-Za-z]:)?[\\/]", project)
        if absolute and (pattern := folder_pattern(project)):
            rules.append((re.compile(rf"(?i){pattern}[\\/]+"), ""))
            rules.append((re.compile(rf"(?i){pattern}(?![\w.\-])"), "."))
    homes = {str(home), env.get("HOME", ""), env.get("USERPROFILE", "")}
    known = [folder_pattern(f) for f in sorted(filter(None, homes), key=len, reverse=True)]
    rules.append((QUOTED_HOME, "~"))
    # This user's own folder where it clearly ends; a space after it may continue another name.
    rules += [(re.compile(rf"(?i){p}(?=$|[\\/\":\r\n])"), "~") for p in known if p]
    rules.append((ANY_HOME, "~"))
    # A home that lies in none of the usual folders.
    rules += [(re.compile(rf"(?i){p}(?![\w.\-])"), "~") for p in known if p]
    names = {home.name, *(env.get(variable, "") for variable in USER_VARIABLES)}
    for name in sorted(filter(None, names), key=len, reverse=True):
        exact = re.escape(name)
        if len(name) >= WORD_LENGTH:
            rules.append((re.compile(rf"(?i)(?<![^\W_]){exact}(?![^\W_])"), "~"))
        else:
            rules.append((re.compile(rf"(?i)(?<=[\\/]){exact}(?![^\\/\s\"'])"), "~"))

    def decoded(url: re.Match) -> str:
        return re.sub(r"[\x00-\x1f]", " ", unquote(url[0]))

    def mask(line: str) -> str:
        # A file URL is read as the path it names: its spaces and slashes may be percent-encoded.
        line = FILE_URL.sub(decoded, line)
        for pattern, replacement in rules:
            line = pattern.sub(replacement, line)
        return line

    return mask
