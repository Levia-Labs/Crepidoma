"""Upgrade one pillar to the newest Crepidoma in one call: submodule, model pins, plugin.

Usage: upgrade.py [PILLAR] [--tag vX.Y.Z] [--submodule DIR] [--no-plugin] [--everywhere] [--commit]

Steps, one receipt line each; a failed step does not stop the independent ones after it:
1. submodule: init when empty, fetch tags, pin the gitlink to --tag or the newest vX.Y.Z
   (pin_pillar.pin). The pinned release's own upgrade.py then runs the steps below, so a
   step added in a release applies on the upgrade to that release.
2. models: write the pinned template's model pins into .claude/settings.json (model_pins).
3. hooks: install the pre-commit, pre-push and commit-msg hooks when the pillar uses pre-commit.
4. required: setup_required.py --fix (caveman, rtk, graphify); what it cannot repair fails
   the step and is printed.
5. marketplace: pull --ff-only a directory marketplace that is a git clone, then
   `claude plugin marketplace update`.
6. plugin: `claude plugin update` for the user install and this pillar's project install;
   --everywhere also for every other project with one.
Never passes `--yes`: a marketplace-declared command stays the owner's call. The last lines name
the changed paths and whether Claude Code needs a restart. --commit then commits only those
paths, never pushes (upgrade_commit), and refuses up front when one already has other edits.
Exit 0 ok, 1 a step failed, 2 usage.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Callable
from pathlib import Path

import bump_pillars
import model_pins
import pin_pillar
import upgrade_commit

Runner = Callable[[list[str], Path], tuple[int, str]]
TAG = re.compile(r"v(\d+)\.(\d+)\.(\d+)")
PLUGIN = "crepidoma"
HOOK_FIXUP = Path(__file__).resolve().parents[1] / "plugins/crepidoma/scripts/hook_fixup.py"
# An npm install of claude is a .cmd file: cmd.exe reads its arguments.
SAFE_ID = re.compile(r"[\w.-]+@[\w.-]+")


def newest_tag(tags: list[str]) -> str | None:
    """Return the highest vX.Y.Z tag, compared numerically, or None."""
    found = [
        (tuple(int(n) for n in m.groups()), t) for t in tags if (m := TAG.fullmatch(t.strip()))
    ]
    return max(found)[1].strip() if found else None


def plugins_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "plugins"


def read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def installs(registry: dict) -> tuple[str | None, list[dict]]:
    """Return the plugin id (name@marketplace) and its install entries."""
    for key, entries in (registry.get("plugins") or {}).items():
        if key.split("@", 1)[0] == PLUGIN:
            return key, list(entries)
    return None, []


def targets(entries: list[dict], pillar: Path, everywhere: bool) -> list[tuple[str, Path]]:
    """Return (scope, cwd) pairs to update: user, this pillar, and with everywhere the rest."""
    here = pillar.resolve()
    out: list[tuple[str, Path]] = []
    for entry in entries:
        scope = entry.get("scope", "")
        if scope == "user":
            out.append(("user", here))
        elif scope == "project" and entry.get("projectPath"):
            path = Path(entry["projectPath"]).resolve()
            if (path == here or everywhere) and path.is_dir():
                out.append(("project", path))
    return out


def versions(entries: list[dict]) -> dict[str, str]:
    return {
        f"{e.get('scope')} {e.get('projectPath') or '-'}": e.get("version", "?") for e in entries
    }


def step_submodule(pillar: Path, submodule: str, tag: str | None, run: Runner) -> tuple[bool, str]:
    sub = pillar / submodule
    if not sub.is_dir():
        return True, f"submodule: none at {submodule}, skipped"
    if not (sub / ".git").exists():
        # Git run inside an empty submodule folder would act on the pillar itself.
        code, out = run(["git", "submodule", "update", "--init", "--", submodule], pillar)
        if code:
            return False, f"submodule: init failed: {bump_pillars.decisive(out)}"
    code, out = run(["git", "fetch", "--tags", "-q", "origin"], sub)
    if code:
        return False, f"submodule: fetch failed: {bump_pillars.decisive(out)}"
    if tag is None:
        _, listed = run(["git", "tag", "--list", "v*"], sub)
        tag = newest_tag(listed.splitlines())
        if tag is None:
            return False, f"submodule: no vX.Y.Z tag in {submodule}"
    try:
        return True, f"submodule: {pin_pillar.pin(pillar, tag, submodule)}"
    except pin_pillar.Refusal as e:
        return False, f"submodule: {e}"


def step_models(pillar: Path) -> tuple[bool, list[str]]:
    if not (pillar / model_pins.SETTINGS).is_file():
        return True, []
    try:
        return True, model_pins.sync(pillar, model_pins.template_pins(), write=True)
    except (OSError, ValueError) as e:
        return False, [f"error {e}"]


def step_hooks(pillar: Path, run: Runner) -> tuple[bool, str]:
    if not (pillar / ".pre-commit-config.yaml").is_file():
        return True, "hooks: no pre-commit config, skipped"
    # pre-commit refuses to install over core.hooksPath; such a pillar manages its own hooks.
    _, custom = run(["git", "config", "--get", "core.hooksPath"], pillar)
    if custom.strip():
        return True, f"hooks: core.hooksPath {custom.strip()}, skipped"
    install = ["uvx", "pre-commit", "install"]
    for kind in ("pre-commit", "pre-push", "commit-msg"):
        install += ["--hook-type", kind]
    for command in (install, [sys.executable, str(HOOK_FIXUP), "--root", str(pillar)]):
        code, out = run(command, pillar)
        if code:
            return False, f"hooks: {bump_pillars.decisive(out)}"
    return True, "hooks: installed"


def step_required(pillar: Path, run: Runner) -> tuple[bool, list[str], list[str]]:
    """Run the required-tools fix; return ok, its lines and the files it changed."""
    tool = Path(__file__).resolve().with_name("setup_required.py")
    files = [pillar / name for name in upgrade_commit.OWNED]
    before = [f.read_bytes() if f.is_file() else None for f in files]
    code, out = run([sys.executable, str(tool), str(pillar), "--fix"], pillar)
    after = [f.read_bytes() if f.is_file() else None for f in files]
    changed = [
        f.relative_to(pillar).as_posix()
        for f, old, new in zip(files, before, after, strict=True)
        if old != new
    ]
    return code == 0, [f"required: {line}" for line in out.splitlines()], changed


def hand_over(tool: Path, args: argparse.Namespace, pillar: Path, run: Runner) -> int:
    """Run the remaining steps with the pinned release's own code and template."""
    command = [sys.executable, str(tool), str(pillar), "--submodule", args.submodule, "--pinned"]
    command += ["--no-plugin"] if args.no_plugin else []
    command += ["--everywhere"] if args.everywhere else []
    code, out = run(command, pillar)
    print(out)
    return code


def step_marketplace(market: str, known: dict, run: Runner, cwd: Path) -> tuple[bool, str]:
    source = (known.get(market) or {}).get("source") or {}
    notes: list[str] = []
    ok = True
    if source.get("source") == "directory" and (Path(source.get("path", "")) / ".git").exists():
        clone = Path(source["path"])
        _, dirty = run(["git", "status", "--porcelain"], clone)
        if dirty:
            ok = False
            notes.append(f"{clone} dirty, pull skipped")
        else:
            code, out = run(["git", "pull", "--ff-only", "-q"], clone)
            ok = ok and code == 0
            notes.append(f"pull {'ok' if code == 0 else bump_pillars.decisive(out)}")
    code, out = run(["claude", "plugin", "marketplace", "update", market], cwd)
    ok = ok and code == 0
    notes.append(f"update {'ok' if code == 0 else bump_pillars.decisive(out)}")
    return ok, f"marketplace {market}: " + ", ".join(notes)


def by_hand(plugin: str, todo: list[tuple[str, Path]]) -> list[str]:
    lines = ["plugin: claude not found on PATH; run by hand:"]
    lines.append(f"  claude plugin marketplace update {plugin.split('@', 1)[1]}")
    for scope, cwd in todo:
        where = f"  (in {cwd})" if scope == "project" else ""
        lines.append(f"  claude plugin update {plugin} --scope {scope}{where}")
    return lines


def step_plugin(plugin: str, todo: list[tuple[str, Path]], run: Runner) -> tuple[bool, list[str]]:
    ok, lines = True, []
    for scope, cwd in todo:
        code, out = run(["claude", "plugin", "update", plugin, "--scope", scope], cwd)
        ok = ok and code == 0
        if code == bump_pillars.NOT_FOUND:
            return ok, by_hand(plugin, todo)
        if code:
            lines.append(f"plugin {scope} {cwd.name}: {bump_pillars.decisive(out)}")
    return ok, lines


def upgrade(args: argparse.Namespace, run: Runner = bump_pillars.run_command) -> int:
    pillar = Path(args.pillar).resolve()
    if args.pinned:
        return remaining(args, pillar, run)
    if args.commit and (why := upgrade_commit.refusal(pillar, args.submodule, run)):
        print(f"commit: refused, nothing changed: {why}")
        return 1
    ok, line = step_submodule(pillar, args.submodule, args.tag, run)
    print(line, flush=True)
    if args.commit and not ok:
        return 1  # files written now would make the next run refuse
    tool = pillar / args.submodule / "tools" / "upgrade.py"
    code = hand_over(tool, args, pillar, run) if tool.is_file() else remaining(args, pillar, run)
    if args.commit:
        # A missing tool on this machine fails the run, yet the pins are still worth a commit.
        committed, line = upgrade_commit.commit(pillar, args.submodule, run)
        print(line)
        code = max(code, 0 if committed else 1)
    return max(code, 0 if ok else 1)


def remaining(args: argparse.Namespace, pillar: Path, run: Runner) -> int:
    """Run every step after the submodule pin."""
    models_ok, stale = step_models(pillar)
    hooks_ok, line = step_hooks(pillar, run)
    print(line)
    print("models: " + ("; ".join(stale) if stale else "match the template"))
    required_ok, lines, fixed = step_required(pillar, run)
    for line in lines:
        print(line)
    ok = models_ok and hooks_ok and required_ok
    changed_versions: list[str] = []
    if not args.no_plugin:
        registry_path = plugins_dir() / "installed_plugins.json"
        plugin, entries = installs(read_json(registry_path))
        if plugin is None:
            ok = False
            print(f"plugin: {PLUGIN} not installed; install it first")
        elif not SAFE_ID.fullmatch(plugin):
            ok = False
            print(f"plugin: unsafe id {plugin!r}, nothing run")
        else:
            known = read_json(plugins_dir() / "known_marketplaces.json")
            market_ok, line = step_marketplace(plugin.split("@", 1)[1], known, run, pillar)
            print(line)
            before = versions(entries)
            plugin_ok, failures = step_plugin(
                plugin, targets(entries, pillar, args.everywhere), run
            )
            ok = ok and market_ok and plugin_ok
            for failure in failures:
                print(failure)
            after = versions(installs(read_json(registry_path))[1])
            changed_versions = [
                f"{k} {before.get(k, '-')} -> {v}" for k, v in after.items() if before.get(k) != v
            ]
            unchanged = "already current" if plugin_ok else "not updated"
            print("plugin: " + ("; ".join(changed_versions) or unchanged))
    _, moved = run(["git", "status", "--porcelain", "--", args.submodule], pillar)
    paths = [args.submodule] if moved.strip() else []
    paths += [model_pins.SETTINGS.as_posix()] if stale and models_ok else []
    paths += [name for name in fixed if name not in paths]
    print(f"commit: {' '.join(paths)}" if paths else "commit: nothing")
    if stale or changed_versions or model_pins.SETTINGS.as_posix() in fixed:
        print("restart Claude Code (or /model) to load the new plugin and model pins")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "pillar", nargs="?", default=".", help="pillar checkout, default: current directory"
    )
    parser.add_argument("--tag", help="release tag vX.Y.Z, default: the newest")
    parser.add_argument("--submodule", default=".crepidoma")
    parser.add_argument(
        "--no-plugin", action="store_true", help="skip the marketplace and plugin steps"
    )
    parser.add_argument(
        "--everywhere", action="store_true", help="also update every other project's install"
    )
    parser.add_argument("--commit", action="store_true", help="commit only the changed paths")
    parser.add_argument("--pinned", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.tag and not TAG.fullmatch(args.tag):
        print(f"refusing: tag {args.tag!r} does not match vX.Y.Z", file=sys.stderr)
        return 2
    return upgrade(args)


if __name__ == "__main__":
    sys.exit(main())
