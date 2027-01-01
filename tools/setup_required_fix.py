"""Repair what a project can carry of the required tools; the repair half of setup_required.py.

Enables caveman in .claude/settings.json when no caveman plugin is enabled, copies the rtk
filters template when the file is absent and builds the graph index (AST only, no model call).
Installs no program, edits no user-level file and no Taskfile: the check that follows prints
those commands. Writes nothing outside the project, even through a link.
"""

from __future__ import annotations

import json
import os
import stat
import tempfile
from collections.abc import Callable
from pathlib import Path

import bump_pillars
import required_tools as req
import setup_required_edit

Runner = Callable[[list[str], Path], tuple[int, str]]
TEMPLATES = Path(__file__).resolve().parents[1] / "templates"


def wanted() -> dict:
    """The caveman keys exactly as templates/settings.json ships them."""
    template = json.loads((TEMPLATES / "settings.json").read_text(encoding="utf-8"))
    entry = template["extraKnownMarketplaces"][req.MARKETPLACE]
    return {
        "extraKnownMarketplaces": {req.MARKETPLACE: entry},
        "enabledPlugins": {req.PLUGIN: True},
    }


def inside(root: Path, path: Path) -> Path | None:
    """Where a write to path lands, links followed; None outside the project."""
    real = path.resolve()
    return real if real.is_relative_to(root.resolve()) else None


def replace_file(path: Path, data: bytes) -> None:
    """Write beside the file and rename over it, so no reader sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f"{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
        Path(name).chmod(stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644)
        Path(name).replace(path)
    finally:
        Path(name).unlink(missing_ok=True)


def additions_for(data: dict) -> list[tuple[list[str], object]]:
    """Keys that enable the template's caveman; an existing marketplace entry is left as it is."""
    want = wanted()
    out: list[tuple[list[str], object]] = []
    for table, name in (
        ("enabledPlugins", req.PLUGIN),
        ("extraKnownMarketplaces", req.MARKETPLACE),
    ):
        if table not in data:
            out.append(([table], want[table]))
        elif name not in data[table]:
            out.append(([table, name], want[table][name]))
    return out


def fix_settings(root: Path, dry_run: bool) -> list[str]:
    if req.enabled_caveman(root, ci=True):
        return []
    data = req.project_settings(root, req.SETTINGS)
    if req.PLUGIN in req.table(data, "enabledPlugins"):
        at = req.where(root, req.SETTINGS, req.PLUGIN)
        return [f"refused: {at} does not set {req.PLUGIN} to true; the file is unchanged"]
    path = inside(root, root / req.SETTINGS)
    if path is None:
        return [f"refused: {req.SETTINGS} links outside the project; the file is unchanged"]
    additions = additions_for(data)
    names = ", ".join(".".join(keys) for keys, _ in additions)
    if dry_run:
        return [f"would add to {req.SETTINGS}: {names}"]
    if path.exists():
        text = path.read_bytes().decode("utf-8")
        bom = "\ufeff" if text.startswith("\ufeff") else ""
        text = text.removeprefix("\ufeff")
        for keys, value in additions:
            text = setup_required_edit.add(text, keys, value)
        replace_file(path, (bom + text).encode("utf-8"))
    else:
        replace_file(path, (json.dumps(wanted(), indent=2) + "\n").encode("utf-8"))
    return [f"added to {req.SETTINGS}: {names}"]


def fix_filters(root: Path, dry_run: bool) -> list[str]:
    if (root / req.FILTERS).exists():
        return []
    path = inside(root, root / req.FILTERS)
    if path is None:
        return [f"refused: {req.FILTERS} links outside the project"]
    if dry_run:
        return [f"would copy the template to {req.FILTERS}"]
    replace_file(path, (TEMPLATES / "rtk-filters.toml").read_bytes())
    return [f"copied the template to {req.FILTERS}; run `rtk trust` once per machine"]


def fix_index(root: Path, dry_run: bool, run: Runner) -> list[str]:
    if not req.on_path("graphify") or req.index_problem(root, 30.0) is None:
        return []
    command = " ".join(req.GRAPH_COMMAND)
    if dry_run:
        return [f"would run: {command}"]
    code, out = run(list(req.GRAPH_COMMAND), root)
    if code:
        return [f"failed: {command}: {bump_pillars.decisive(out)}"]
    return [f"ran: {command}"]


def fix(root: Path, *, dry_run: bool, run: Runner = bump_pillars.run_command) -> list[str]:
    """Apply (or with dry_run list) every repair; return one line per action."""
    for name in (req.SETTINGS, req.LOCAL):
        req.project_settings(root, name)  # raises before anything is written
    return [
        *fix_settings(root, dry_run),
        *fix_filters(root, dry_run),
        *fix_index(root, dry_run, run),
    ]
