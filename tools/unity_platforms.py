"""Player test runs of unity_run.py: build targets, test settings and the build line in the log.

Usage:
    imported by unity_run.py; it has no command line of its own.
"""

from __future__ import annotations

import json
from pathlib import Path

# Unity's test platform names and the -buildTarget value of each.
BUILD_TARGETS = {
    "StandaloneWindows64": "Win64",
    "StandaloneLinux64": "Linux64",
    "StandaloneOSX": "OSX",
    "Android": "Android",
    "WebGL": "WebGL",
    "iOS": "iOS",
}
HOSTS = {"win32": "StandaloneWindows64", "darwin": "StandaloneOSX", "linux": "StandaloneLinux64"}
# Unity's ScriptingImplementation names.
BACKENDS = ("Mono2x", "IL2CPP")
# Lines the editor itself writes to its log about a player build.
FATAL_MARKERS = ("Error building Player", "BuildFailedException")
BUILT_MARKER = "Build completed with a result of"


def build_target(platform: str) -> str:
    return BUILD_TARGETS.get(platform, platform)


def host_platform(system: str) -> str:
    return HOSTS.get(system, "StandaloneLinux64")


def write_settings(log: Path, backend: str | None, heartbeat: int | None = None) -> Path | None:
    """A -testSettingsFile beside the log, or None when nothing needs setting."""
    data: dict[str, str | int] = {}
    if backend:
        data["scriptingBackend"] = backend
    if heartbeat is not None:
        data["playerHeartbeatTimeout"] = heartbeat
    if not data:
        return None
    path = log.with_name(log.stem + "-settings.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def command(platform: str, results: Path, settings: Path | None) -> list[str]:
    args = ["-runTests", "-testPlatform", platform, "-testResults", str(results)]
    args += ["-buildTarget", build_target(platform)]
    if settings is not None:
        args += ["-testSettingsFile", str(settings)]
    return args


def build_line(log: Path) -> str | None:
    """The last build result line of the log."""
    if not log.is_file():
        return None
    lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    found = [line.strip() for line in lines if BUILT_MARKER in line]
    return found[-1] if found else None
