"""What a project lacks of the three tools Crepidoma requires: caveman, rtk and graphify (stdlib).

Shared by `task setup:required` (tools/setup_required.py) and the SessionStart hook
(hooks_required.py). Reads files, looks programs up on PATH and asks git for one commit time;
writes nothing. The installed plugin ships without templates/, so the caveman ids are constants
here; a test holds them equal to templates/settings.json. tomllib and subprocess are imported
where used: the session hook pays for every import.
"""

from __future__ import annotations

import json
import os
import re
from collections import namedtuple
from pathlib import Path

MARKETPLACE = "caveman"
PLUGIN = "caveman@caveman"  # the template's; a caveman plugin from any marketplace counts
OBJECT_KEYS = ("enabledPlugins", "extraKnownMarketplaces")
SETTINGS = ".claude/settings.json"
LOCAL = ".claude/settings.local.json"
FILTERS = ".rtk/filters.toml"
# graphify's own output folder, as taskfiles/graph fills it; manifest.json is rewritten by
# every update, graph.json only when the graph changed.
INDEX = "graphify-out"
GRAPH_COMMAND = ("graphify", "update", ".", "--force")  # the command of task graph:update
# Source suffixes graphify's AST pass extracts; data and prose files do not age the index.
CODE = [
    *("c", "cc", "cpp", "cs", "cjs", "dart", "go", "h", "hpp", "java", "js", "jsx", "kt"),
    *("lua", "mjs", "php", "ps1", "py", "rb", "rs", "scala", "sh", "sql", "svelte"),
    *("swift", "ts", "tsx", "vue", "zig"),
]
# Task's own lookup order.
TASKFILES = [
    f"{name}{dist}.{ext}"
    for dist in ("", ".dist")
    for ext in ("yml", "yaml")
    for name in ("Taskfile", "taskfile")
]
RTK_HOOK = re.compile(r"""\brtk(\.exe)?["']?\s+hook\s+claude\b|\brtk-rewrite\b""")
FIX = "task setup:required:fix"
SKILLS_SETUP = "task claude:skills:setup"  # installs every enabled plugin
RTK_INSTALL = "cargo install --git https://github.com/rtk-ai/rtk"
GRAPHIFY_INSTALL = "uv tool install graphifyy"
# The suffixes a Windows installer gives a command; PATHEXT names a dozen, each one more stat.
SUFFIXES = (".exe", ".cmd", ".bat") if os.name == "nt" else ("",)


class Unreadable(Exception):
    """The project itself cannot be read, so no verdict on it is possible."""


Problem = namedtuple("Problem", "part repair")


def on_path(name: str) -> bool:
    files = (Path(folder, name + end) for folder in os.get_exec_path() for end in SUFFIXES)
    return any(file.is_file() and os.access(file, os.X_OK) for file in files)


def project_root(start: Path) -> Path | None:
    """The git top folder holding start, found by its `.git` entry; None outside a repository."""
    start = start.resolve()
    return next((d for d in (start, *start.parents) if (d / ".git").exists()), None)


def read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise Unreadable(f"{path}: {error}") from error


def read_settings(path: Path) -> dict:
    text = read_text(path)
    if text is None:
        return {}
    try:
        data = json.loads(text)
    except ValueError as error:
        raise Unreadable(f"{path}: {error}") from error
    if not isinstance(data, dict):
        raise Unreadable(f"{path}: not a JSON object")
    return data


def table(data: dict, key: str) -> dict:
    value = data.get(key)
    return value if isinstance(value, dict) else {}


def line_of(path: Path, pattern: str) -> int:
    text = read_text(path) or ""
    found = re.search(pattern, text)
    return text.count("\n", 0, found.start()) + 1 if found else 1


def where(root: Path, name: str, key: str) -> str:
    return f"{name}:{line_of(root / name, re.escape(json.dumps(key)) + r'\s*:')}"


def project_settings(root: Path, name: str) -> dict:
    """A project settings file; a plugin table that is no object is an error, not an empty one."""
    data = read_settings(root / name)
    for key in OBJECT_KEYS:
        if key in data and not isinstance(data[key], dict):
            raise Unreadable(f"{root / where(root, name, key)}: {key} is not an object")
    return data


def caveman_plugins(data: dict) -> dict:
    plugins = table(data, "enabledPlugins")
    return {k: v for k, v in plugins.items() if k.split("@", 1)[0] == MARKETPLACE}


def enabled_caveman(root: Path, ci: bool) -> list[str]:
    """Caveman plugins the committed settings enable and, on a machine, local settings keep on."""
    committed = caveman_plugins(project_settings(root, SETTINGS))
    local = {} if ci else table(project_settings(root, LOCAL), "enabledPlugins")
    return [k for k, on in committed.items() if on is True and local.get(k, True) is True]


def claude_home() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def installed_plugins() -> set[str] | None:
    """Plugin ids Claude lists as installed; None when its list has an unknown shape."""
    try:
        text = (claude_home() / "plugins" / "installed_plugins.json").read_text(encoding="utf-8")
        plugins = json.loads(text)["plugins"]
    except FileNotFoundError:
        return set()
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return set(plugins) if isinstance(plugins, dict) else None


def caveman(root: Path, ci: bool) -> list[Problem]:
    enabled = enabled_caveman(root, ci)
    if enabled:
        installed = None if ci else installed_plugins()
        if installed is None or installed.intersection(enabled):
            return []
        return [Problem(f"{', '.join(enabled)} enabled but not installed", SKILLS_SETUP)]
    committed = caveman_plugins(project_settings(root, SETTINGS))
    on = [k for k, value in committed.items() if value is True]
    if on:  # only local settings can have switched these off
        at = where(root, LOCAL, on[0])
        return [Problem(f"switched off at {at}", f"delete {at}")]
    if PLUGIN in committed:
        at = where(root, SETTINGS, PLUGIN)
        return [Problem(f"switched off at {at}", f"set {at} to true by hand")]
    return [Problem(f"no caveman plugin enabled in {SETTINGS}", FIX)]


def rtk_hooked(data: dict) -> bool:
    groups = table(data, "hooks").get("PreToolUse")
    for group in groups if isinstance(groups, list) else []:
        if not isinstance(group, dict):
            continue
        matcher = str(group.get("matcher") or "")
        if matcher not in ("", "*") and "Bash" not in matcher:
            continue
        hooks = group.get("hooks")
        for hook in hooks if isinstance(hooks, list) else []:
            if isinstance(hook, dict) and RTK_HOOK.search(str(hook.get("command"))):
                return True
    return False


def user_settings() -> dict:
    try:
        return read_settings(claude_home() / "settings.json")
    except Unreadable:  # not the project's fault: it only means no hook was found there
        return {}


def rtk(root: Path, ci: bool) -> list[Problem]:
    problems = []
    if not ci and not on_path("rtk"):
        problems.append(Problem("not on PATH", RTK_INSTALL))
    text = read_text(root / FILTERS)
    if text is None:
        problems.append(Problem(f"no {FILTERS}", FIX))
    else:
        import tomllib

        try:
            tomllib.loads(text)
        except tomllib.TOMLDecodeError as error:
            problems.append(Problem(f"{FILTERS} does not parse: {error}", f"edit {FILTERS}"))
    if not ci:
        sources = [user_settings(), *(project_settings(root, n) for n in (SETTINGS, LOCAL))]
        if not any(rtk_hooked(data) for data in sources):
            problems.append(Problem("Claude hook not active", "rtk init -g"))
    return problems


def graph_included(text: str) -> bool:
    """True when the Taskfile's top-level `includes:` has a `graph` key."""
    inside, indent = False, None
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not line[0].isspace():
            inside, indent = line.split("#")[0].rstrip() == "includes:", None
        elif inside:
            indent = indent if indent is not None else line[: -len(line.lstrip())]
            if re.match(rf"""{indent}["']?graph["']?\s*:""", line):
                return True
    return False


def last_code_commit(root: Path, timeout: float) -> int | None:
    """Commit time of the last commit touching code under root; None without git or in time."""
    import subprocess

    command = ["git", "log", "-1", "--no-show-signature", "--format=%ct", "--"]
    command += [f"*.{suffix}" for suffix in CODE]
    try:
        done = subprocess.run(
            command, cwd=root, capture_output=True, text=True, timeout=timeout, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    out = done.stdout.strip()
    return int(out) if done.returncode == 0 and out.isdigit() else None


def head_moved(root: Path) -> float | None:
    """When HEAD last moved, from its log: a commit, checkout, merge or reset."""
    top = project_root(root)
    if top is None:
        return None
    gitdir = top / ".git"
    try:
        if gitdir.is_file():  # a linked worktree or submodule
            text = gitdir.read_text(encoding="utf-8").strip()
            gitdir = top / text.removeprefix("gitdir:").strip()
        return (gitdir / "logs" / "HEAD").stat().st_mtime  # scrub:allow git reflog
    except (OSError, ValueError):
        return None


def index_problem(root: Path, timeout: float) -> str | None:
    graph = root / INDEX / "graph.json"
    if not graph.is_file():
        return "no graph index"
    stamps = [p.stat().st_mtime for p in (graph, graph.with_name("manifest.json")) if p.is_file()]
    moved = head_moved(root)
    # No commit is newer than the move that brought it: an index written since needs no git.
    if moved is not None and max(stamps) >= moved:
        return None
    committed = last_code_commit(root, timeout)
    if committed is not None and max(stamps) < committed:
        return "graph index older than the last code commit"
    return None


def graphify(root: Path, ci: bool, timeout: float) -> list[Problem]:
    problems = []
    if not ci and not on_path("graphify"):
        problems.append(Problem("not on PATH", GRAPHIFY_INSTALL))
    taskfile = next((root / name for name in TASKFILES if (root / name).is_file()), None)
    if not graph_included((read_text(taskfile) or "") if taskfile else ""):
        where = ".crepidoma/" if (root / ".crepidoma").is_dir() else "./"
        line = f"graph: {where}taskfiles/graph"
        problems.append(
            Problem("graph include missing", f"add `{line}` under includes: in the Taskfile")
        )
    stale = None if ci else index_problem(root, timeout)
    if stale:
        problems.append(Problem(stale, FIX))
    return problems


def check(root: Path, *, ci: bool = False, timeout: float = 30.0) -> dict[str, list[Problem]]:
    """Problems per tool; `ci` looks at committed project files only."""
    if not root.is_dir():
        raise Unreadable(f"{root}: not a directory")
    try:
        return {
            "caveman": caveman(root, ci),
            "rtk": rtk(root, ci),
            "graphify": graphify(root, ci, timeout),
        }
    except OSError as error:
        raise Unreadable(str(error)) from error
