"""Find the installed Unity editor for a project's version.

Usage:
    unity_editor.py [--project DIR] [--unity-version V] [--unity PATH]

Order: --unity, the editor variable, `[unity] editor`; a Unity on PATH that reports the wanted
version; Unity Hub's own settings files; the editor folders named by the editor root variable,
`[unity] editor_roots` and the Hub's secondary install path; the Hub's documented default folders.
The variables are UNITY_EDITOR and UNITY_EDITOR_ROOT unless `[unity] editor_env` and
`editor_root_env` name others. A named editor that does not exist is an error, never a reason to
pick another one.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import unity_common as common
import unity_layout as layout


def executable(root: Path, version: str, platform: str) -> Path:
    return root.joinpath(
        version, *layout.EDITOR_LAYOUT.get(platform, layout.EDITOR_LAYOUT["linux"])
    )


def version_of(argument: str | None, project: Path) -> str:
    return common.safe_name(argument) if argument else common.editor_version(project)


def variables(config: dict) -> tuple[str, str]:
    """The names of the editor and editor-root environment variables."""
    return (
        config.get("editor_env", "UNITY_EDITOR"),
        config.get("editor_root_env", "UNITY_EDITOR_ROOT"),
    )


def hub_settings(host: common.Host) -> Path | None:
    """Unity Hub's per-user data folder."""
    if host.platform == "win32":
        base = host.env.get("APPDATA")
        return Path(base) / layout.HUB_SETTINGS if base else None
    if host.platform == "darwin":
        return host.home / "Library" / "Application Support" / layout.HUB_SETTINGS
    base = host.env.get("XDG_CONFIG_HOME")
    return (Path(base) if base else host.home / ".config") / layout.HUB_SETTINGS


def read_setting(host: common.Host, name: str) -> object:
    folder = hub_settings(host)
    if folder is None:
        return None
    try:
        return json.loads((folder / name).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def listed(version: str, host: common.Host) -> list[Path]:
    """Executables the Hub has recorded for this version, installed anywhere."""
    found: list[Path] = []
    for name in ("editors-v2.json", "editors.json"):
        queue = [read_setting(host, name)]
        while queue:
            node = queue.pop()
            if isinstance(node, list):
                queue += node
            elif isinstance(node, dict):
                if node.get("version") == version and (location := node.get("location")):
                    places = location if isinstance(location, list) else [location]
                    found += [Path(p) for p in places if isinstance(p, str)]
                queue += node.values()
    return found


def default_roots(host: common.Host) -> list[Path]:
    """Unity Hub's documented default install folders, built from the system's own variables."""
    if host.platform == "win32":
        bases = [host.env.get(name) for name in ("ProgramFiles", "ProgramW6432")]
        return [Path(base).joinpath(*layout.HUB_EDITORS) for base in bases if base]
    if host.platform == "darwin":
        # macOS keeps applications in the Applications folder at the top of the startup volume.
        bases = [Path(host.home.anchor) / "Applications", host.home / "Applications"]
        return [base.joinpath(*layout.HUB_EDITORS) for base in bases]
    return [host.home.joinpath(*layout.HUB_EDITORS)]


def hub_roots(config: dict, host: common.Host) -> list[Path]:
    """Folders that hold one editor per version, most specific first, without repeats."""
    named = host.env.get(variables(config)[1], "")
    roots = [Path(p) for p in named.split(os.pathsep) if p]
    roots += [Path(p) for p in config.get("editor_roots", [])]
    second = read_setting(host, "secondaryInstallPath.json")
    if isinstance(second, str) and second:
        roots.append(Path(second))
    return list(dict.fromkeys(roots + default_roots(host)))


def on_path(version: str, host: common.Host) -> Path | None:
    """A Unity on PATH, only if it reports this version: another one would upgrade the project."""
    name = "Unity.exe" if host.platform == "win32" else "Unity"
    for part in host.env.get("PATH", "").split(os.pathsep):
        # Relative entries (the current folder) could run a file the repo planted.
        candidate = Path(part) / name
        if not part or not candidate.is_absolute() or not candidate.is_file():
            continue
        code, output = host.run([str(candidate), "-version"], timeout=60)
        if code == 0 and version in output.split():
            return candidate
    return None


def find_editor(
    version: str, config: dict, host: common.Host, flag: str | None = None, override: bool = True
) -> tuple[Path | None, list[Path]]:
    """(editor or None, every path looked at)."""
    forced = flag or host.env.get(variables(config)[0]) or config.get("editor")
    forced = forced if override else None
    if forced:
        path = Path(forced)
        return path if path.is_file() else None, [path]
    if found := on_path(version, host):
        return found, [found]
    candidates = listed(version, host)
    candidates += [executable(root, version, host.platform) for root in hub_roots(config, host)]
    return next((path for path in candidates if path.is_file()), None), candidates


def installed(config: dict, host: common.Host) -> list[str]:
    found: set[str] = set()
    for root in hub_roots(config, host):
        if root.is_dir():
            found.update(
                path.name
                for path in root.iterdir()
                if executable(root, path.name, host.platform).is_file()
            )
    return sorted(found)


def require(version: str, config: dict, host: common.Host, flag: str | None = None) -> Path:
    editor, looked = find_editor(version, config, host, flag)
    if editor is None:
        others = ", ".join(installed(config, host)) or "none"
        raise common.UnityError(
            f"editor=missing version={version} installed={others} looked={len(looked)}: "
            f"pass --unity PATH or set {variables(config)[0]}"
        )
    return editor


def main(argv: list[str] | None = None, host: common.Host | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project")
    parser.add_argument("--unity-version", help="instead of the project's version file")
    parser.add_argument("--unity", help="editor executable")
    args = parser.parse_args(argv)
    host = host or common.Host()

    def body() -> int:
        config = common.load_config()
        # A version and no project is enough to look for an editor.
        if args.unity_version:
            version = common.safe_name(args.unity_version)
        else:
            version = common.editor_version(common.find_project(args.project))
        print(f"version={version} editor={require(version, config, host, args.unity)}")
        return 0

    return common.entry(body)


if __name__ == "__main__":
    sys.exit(main())
