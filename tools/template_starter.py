"""Load a starter from templates/starters/<name>/ and render its files in memory.

Usage: from template_starter import StarterError, collect, load, names, render

starter.toml declares the inputs, the destination of every file and the CLAUDE.md sections.
`@@input@@` is replaced in file contents and destination paths. Files shared with pillars are
read from templates/ at render time, never copied into a starter.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from template_inputs import check

TEMPLATES = Path(__file__).resolve().parents[1] / "templates"
STARTERS = TEMPLATES / "starters"
SHARED = (".pre-commit-config.yaml", ".prettierignore")
PLACEHOLDER = re.compile(r"@@(\w+)@@")
PRE_COMMIT = ".pre-commit-config.yaml"
README_HOOK = "crepidoma-folder-readmes"
PLUGIN_STEP = (
    "for the Claude plugin: read which permissions .crepidoma/templates/settings.json grants,"
    " then copy it to .claude/settings.json"
)
SECTIONS = {"Project": "purpose", "Stack": "stack", "Repo-specific rules": "rules"}


class StarterError(ValueError):
    """An unknown starter, or inputs that are missing or wrong."""


@dataclass(frozen=True)
class Input:
    name: str
    kind: str
    help: str
    default: str | None = None


@dataclass(frozen=True)
class Starter:
    name: str
    folder: Path
    description: str
    inputs: tuple[Input, ...]
    files: dict[str, str]
    claude: dict
    next: tuple[str, ...]
    settings: dict[str, dict[str, str]]
    without_hooks: tuple[str, ...]
    fixed_ports: tuple[str, ...]


def names() -> list[str]:
    return sorted(path.parent.name for path in STARTERS.glob("*/starter.toml"))


def load(name: str) -> Starter:
    if name not in names():
        raise StarterError(f"unknown starter {name!r}; one of: {', '.join(names())}")
    folder = STARTERS / name
    data = tomllib.loads((folder / "starter.toml").read_text(encoding="utf-8"))
    inputs = tuple(Input(key, **spec) for key, spec in data["inputs"].items())
    return Starter(
        name,
        folder,
        data["description"],
        inputs,
        data["files"],
        data["claude"],
        tuple(data.get("next", ())),
        data.get("settings", {}),
        tuple(data.get("without_hooks", ())),
        tuple(data.get("fixed_ports", ())),
    )


def collect(starter: Starter, given: dict[str, str]) -> dict[str, str]:
    """Every declared input, checked; one StarterError names all that is wrong."""
    wrong = []
    declared = [item.name for item in starter.inputs]
    unknown = sorted(set(given) - set(declared))
    if unknown:
        wrong.append(f"unknown inputs: {', '.join(unknown)} (takes {', '.join(declared)})")
    values, missing = {}, []
    for item in starter.inputs:
        raw = given.get(item.name, item.default)
        if raw is None:
            missing.append(f"{item.name} ({item.help})")
            continue
        try:
            values[item.name] = check(item.kind, raw)
        except ValueError as error:
            wrong.append(f"{item.name}={raw!r} {error}")
    if missing:
        wrong.append(f"missing inputs: {'; '.join(missing)}; pass --set NAME=VALUE")
    ports = [values[i.name] for i in starter.inputs if i.kind == "port" and i.name in values]
    if len(set(ports)) < len(ports):
        wrong.append("port inputs must differ from each other")
    taken = sorted(set(ports) & set(starter.fixed_ports))
    if taken:
        wrong.append(f"port {', '.join(taken)} is already used by the starter itself")
    if wrong:
        raise StarterError("\n".join(wrong))
    return values


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _fill(text: str, values: dict[str, str], where: str) -> str:
    def value(match: re.Match) -> str:
        if match[1] not in values:
            raise StarterError(f"{where} uses an undeclared input {match[1]!r}")
        return values[match[1]]

    return PLACEHOLDER.sub(value, text)


def _claude(claude: dict) -> str:
    """templates/CLAUDE.md with its example lines replaced by the starter's own."""
    head, *sections = re.split(r"(?m)^## ", _read(TEMPLATES / "CLAUDE.md"))
    head = head.replace("# Project name", "# @@title@@")
    parts = [head]
    filled = set()
    for section in sections:
        title, body = section.split("\n", 1)
        if title in SECTIONS:
            lines = claude[SECTIONS[title]]
            body = "\n" + "".join(f"{n}. {line}\n" for n, line in enumerate(lines, 1)) + "\n"
        elif title == "Commands":
            lines = claude.get("commands", [])
            body = body.rstrip("\n") + "\n"
            body += "".join(f"{n}. {line}\n" for n, line in enumerate(lines, 2))
        else:
            continue
        filled.add(title)
        parts.append(f"## {title}\n{body}")
    if filled != {*SECTIONS, "Commands"}:
        raise StarterError("templates/CLAUDE.md no longer has the sections a starter fills")
    return "".join(parts)


def _taskfile(starter: Starter) -> str:
    """The shared includes block, then the starter's own tasks when it has any."""
    lines = _read(TEMPLATES / "Taskfile.includes.yml").splitlines()
    block = []
    for line in lines[lines.index("includes:") :]:
        if line.startswith("#"):
            break
        block.append(line)
    text = 'version: "3"\n\n' + "\n".join(block) + "\n"
    own = starter.folder / "tasks.yml.tmpl"
    return text + ("\n" + _read(own) if own.is_file() else "")


def _record(starter: Starter, values: dict[str, str]) -> str:
    lines = ["# Written by template:apply; template:diff reads it.", "[template]"]
    lines += [f'starter = "{starter.name}"']
    lines += [f'{key} = "{value}"' for key, value in values.items()]
    for table, entries in starter.settings.items():
        lines += ["", f"[{table}]", *(f'{key} = "{value}"' for key, value in entries.items())]
    return "\n".join(lines) + "\n"


def _shared(starter: Starter, name: str) -> str:
    """A file from templates/, less the pre-commit hooks the starter cannot satisfy."""
    text = _read(TEMPLATES / name)
    if name == PRE_COMMIT:
        for hook in starter.without_hooks:
            line = f"      - id: {hook}\n"
            if line not in text:
                raise StarterError(f"templates/{name} has no hook {hook!r}")
            text = text.replace(line, "")
    return text


def render(starter: Starter, values: dict[str, str]) -> dict[str, bytes]:
    """Destination path (posix, relative) to file content with LF line ends."""
    sources = {dest: _read(starter.folder / source) for dest, source in starter.files.items()}
    sources.update({name: _shared(starter, name) for name in SHARED})
    sources["CLAUDE.md"] = _claude(starter.claude)
    sources["Taskfile.yml"] = _taskfile(starter)
    outputs = {
        _fill(dest, values, dest): _fill(text, values, dest).encode("utf-8")
        for dest, text in sources.items()
    }
    outputs["crepidoma.toml"] = _record(starter, values).encode("utf-8")
    return dict(sorted(outputs.items()))


def next_steps(starter: Starter, values: dict[str, str]) -> list[str]:
    """How to link Crepidoma, then the starter's own first commands."""
    link = _read(TEMPLATES / "gitmodules.txt").splitlines()
    steps = ["git init", *link]
    if README_HOOK not in starter.without_hooks:
        # The hook reads tracked files and wants a README in every folder.
        steps.append("git add the files, then: task docs:readmes")
    steps += (_fill(line, values, "next") for line in starter.next)
    return [*steps, PLUGIN_STEP]
