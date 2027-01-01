"""Which tasks a shell command runs, and in which directory.

Usage: imported by harvest.py.

A small shell reader, not a shell: it knows quotes, comments, heredocs, command separators,
subshells, `cd` and the directory flags of `task`. A directory it cannot know is UNKNOWN.
"""

from __future__ import annotations

import os
import re
from pathlib import Path, PurePosixPath

UNKNOWN = "?"
TOKEN = re.compile(
    r"(?P<continuation>\\\r?\n)"
    r"|(?P<escape>\\[\"'\\ $;&|()<>#`])"
    r"|(?P<newline>\n)"
    r"|(?P<space>[ \t\r]+)"
    r"|(?P<herestring>@'\r?\n.*?\n'@|@\"\r?\n.*?\n\"@)"
    r"|(?P<single>'[^']*'?)"
    r'|(?P<double>"(?:\\.|[^"\\])*"?)'
    r"|(?P<heredoc>(?<!<)<<(?!<)-?[ \t]*(?:'[^'\n]+'|\"[^\"\n]+\"|\\?[A-Za-z_]\w*))"
    r"|(?P<redirect>\d*(?:>>|>&|<&|>|<<<|<)|&>>?)"
    r"|(?P<operator>&&|\|\||;;|[;&|()`])"
    r"|(?P<text>[^\s;&|()<>`'\"\\#@]+|.)",
    re.DOTALL,
)
SUBSTITUTION = re.compile(r"\$\(([^()]*)\)")
ASSIGNMENT = re.compile(r"[A-Za-z_]\w*=")
DURATION = re.compile(r"\d+(?:\.\d+)?[smhd]?")
TASK_NAME = re.compile(r"[a-z_][\w:.-]*")
ABSOLUTE = re.compile(r"[A-Za-z]:|[\\/]|~")
# Git Bash (/c/...) and WSL (/mnt/c/...) spellings of a Windows drive
POSIX_DRIVE = re.compile(r"^(?:/mnt)?/([A-Za-z])(?:/|$)")
KEYWORDS = {"if", "then", "elif", "else", "while", "until", "do", "!", "{", "}"}
KEYWORDS |= {"time", "exec", "command", "nohup", "env"}
# shell and PowerShell spellings, compared in lower case
CHANGE_DIRECTORY = {"cd", "chdir", "sl", "set-location"}
PUSH_DIRECTORY = {"pushd", "push-location"}
POP_DIRECTORY = {"popd", "pop-location"}
# flags of `task` that take the next word as their value
VALUE_FLAGS = {"-o", "--output", "-C", "--concurrency", "--interval", "--sort"}
VALUE_FLAGS |= {"--output-group-begin", "--output-group-end"}
NOT_A_RUN = {"--summary", "--status", "--list", "-l", "--list-all", "-a"}

Call = tuple[str | None, str]


def join(cwd: str | None, target: str) -> str:
    """The directory after moving from cwd (None: where the session started) to target."""
    if target == "-" or "$" in target or "%" in target:
        return UNKNOWN
    if ABSOLUTE.match(target):
        return target
    if cwd == UNKNOWN:
        return UNKNOWN
    return target if cwd is None else str(PurePosixPath(cwd) / target)


def task_arguments(args: list[str], cwd: str | None, found: list[Call]) -> None:
    where: str | None = None
    taskfile: str | None = None
    names: list[str] = []
    runs = True
    words = iter(args)
    for word in words:
        if word == "--":
            break
        flag, has_value, value = word.partition("=") if word.startswith("-") else (word, "", "")
        if flag in ("-d", "--dir"):
            where = value if has_value else next(words, None)
        elif flag in ("-t", "--taskfile"):
            taskfile = value if has_value else next(words, None)
        elif flag in ("-g", "--global"):
            where = UNKNOWN
        elif flag in VALUE_FLAGS and not has_value:
            next(words, None)
        elif flag in NOT_A_RUN:
            runs = False
        elif TASK_NAME.fullmatch(word):
            names.append(word)
    if where is None and taskfile:
        parent = str(PurePosixPath(taskfile.replace("\\", "/")).parent)
        where = None if parent == "." else parent
    target = cwd if where is None else UNKNOWN if where == UNKNOWN else join(cwd, where)
    if runs:
        found.extend((target, name) for name in names)


def directory_argument(args: list[str]) -> str | None:
    words = iter(args)
    for word in words:
        if word.lower() == "-stackname":
            next(words, None)
        elif word == "-" or not word.startswith("-"):
            return word
    return None


def simple_command(
    words: list[str], cwd: str | None, found: list[Call], pushed: list[str | None]
) -> str | None:
    """Record the calls of one command; return the directory the next command starts in."""
    i = 0
    while i < len(words):
        if words[i] in KEYWORDS or ASSIGNMENT.match(words[i]):
            i += 1
        elif words[i] == "rtk":
            i += 2 if words[i + 1 : i + 2] == ["proxy"] else 1
        elif words[i] == "timeout":
            i += 1
            while i < len(words) and (words[i].startswith("-") or DURATION.fullmatch(words[i])):
                i += 1
        else:
            break
    if i >= len(words):
        return cwd
    head, args = words[i], words[i + 1 :]
    name = head.lower()
    if name in CHANGE_DIRECTORY:
        return join(cwd, directory_argument(args) or "~")
    if name in PUSH_DIRECTORY:
        target = directory_argument(args)
        pushed.append(cwd)
        return cwd if target is None else join(cwd, target)
    if name in POP_DIRECTORY:
        return pushed.pop() if pushed else cwd
    if re.split(r"[\\/]", head)[-1] in ("task", "task.exe"):
        task_arguments(args, cwd, found)
    return cwd


def calls(command: str, cwd: str | None = None) -> list[Call]:
    """(directory, task name) for every `task` run in command; directory None means unchanged."""
    if "task" not in command:
        return []
    found: list[Call] = []
    words: list[str] = []
    word: str | None = None
    redirected = False
    pushed: list[str | None] = []
    outer: list[tuple[str | None, list[str | None]]] = []
    heredocs: list[str] = []
    position = 0

    def end_word() -> None:
        nonlocal word, redirected
        if word is not None:
            if not redirected:
                words.append(word)
            word, redirected = None, False

    def end_command() -> None:
        nonlocal cwd, redirected
        end_word()
        cwd = simple_command(words, cwd, found, pushed)
        words.clear()
        redirected = False

    while position < len(command):
        match = TOKEN.match(command, position)
        kind, text, position = match.lastgroup, match[0], match.end()
        if kind == "space":
            end_word()
        elif kind == "newline":
            end_command()
            for delimiter in heredocs:
                closing = re.compile(rf"^[ \t]*{re.escape(delimiter)}[ \t]*\r?$", re.MULTILINE)
                end = closing.search(command, position)
                position = end.end() if end else len(command)
            heredocs.clear()
        elif kind == "operator":
            end_command()
            if text == "(":
                outer.append((cwd, pushed.copy()))
            elif text == ")" and outer:
                cwd, pushed[:] = outer.pop()
        elif kind == "redirect":
            end_word()
            redirected = True
        elif kind == "heredoc":
            end_word()
            heredocs.append(re.sub(r"^<<-?[ \t]*|[\"'\\]", "", text))
        elif kind == "text" and text == "#" and word is None:
            newline = command.find("\n", position)
            position = len(command) if newline < 0 else newline
        elif kind != "continuation":
            if kind == "escape":
                text = text[1]
            elif kind == "single":
                text = text[1:].removesuffix("'")
            elif kind == "double":
                text = text[1:].removesuffix('"')
                for inner in SUBSTITUTION.findall(text):
                    found.extend(calls(inner, cwd))
            word = (word or "") + text
    end_command()
    return found


def directory(spec: str | None, base: Path) -> Path | None:
    """The directory a call ran in, whether it still exists or not; None when it cannot be told."""
    if spec == UNKNOWN:
        return None
    path = "." if spec is None else spec
    if path.startswith("~"):
        path = str(Path(path).expanduser())
    if os.name == "nt" and (drive := POSIX_DRIVE.match(path)):
        path = f"{drive[1]}:/{path[drive.end() :]}"
    try:
        return (base / path).resolve()
    except (OSError, ValueError):
        return None
