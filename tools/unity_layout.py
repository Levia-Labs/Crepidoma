"""Every file and folder name Unity itself fixes, each relative to a found project or install.

Usage:
    imported by the other unity_*.py tools; it has no command line of its own.

Nothing else in these tools names a folder: projects are found by marker file, test assemblies by
their asmdef, and log and cache folders are arguments or the per-user cache.
"""

from __future__ import annotations

# A project always holds these; `Assets` and `Packages` are the only compiled trees.
ASSETS = "Assets"
PACKAGES = "Packages"
SOURCE_ROOTS = (ASSETS, PACKAGES)
VERSION_FILE = "ProjectSettings/ProjectVersion.txt"
# The Package Manager's manifest, its local-folder dependencies and its unpacked packages.
MANIFEST = "Packages/manifest.json"
LOCAL_PACKAGE = "file:"
PACKAGE_CACHE = "Library/PackageCache"
PACKAGES_LOCK = "Packages/packages-lock.json"
# What the compiler reads inside a source tree or package.
COMPILER_INPUTS = (".cs", ".asmdef", ".asmref", ".rsp", ".dll", ".dll.meta")
# Files outside the source trees that change what the compiler produces.
COMPILER_SETTINGS = (
    MANIFEST,
    PACKAGES_LOCK,
    "ProjectSettings/ProjectSettings.asset",
    VERSION_FILE,
)
# The editor's last compile, and the lock it holds while a project is open.
SCRIPT_ASSEMBLIES = "Library/ScriptAssemblies"  # scrub:allow Unity layout
LOCK_FILE = "Temp/UnityLockfile"  # scrub:allow Unity layout
# The test runner assemblies Unity adds to an asmdef with the TestAssemblies option.
TEST_RUNNERS = ("UnityEngine.TestRunner", "UnityEditor.TestRunner")
# Special folders of the predefined assemblies.
EDITOR_FOLDER = "Editor"
FIRSTPASS = (("Assets", "Plugins"), ("Assets", "Standard Assets"))
# The executable inside one version's install folder, per platform.
EDITOR_LAYOUT = {
    "win32": ("Editor", "Unity.exe"),
    "darwin": ("Unity.app", "Contents", "MacOS", "Unity"),
    "linux": ("Editor", "Unity"),
}
# Unity Hub's default editor folder, below the platform's program folder.
HUB_EDITORS = ("Unity", "Hub", "Editor")
HUB_SETTINGS = "UnityHub"
