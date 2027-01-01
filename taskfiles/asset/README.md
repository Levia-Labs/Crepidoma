# Asset

- Unity asset tools: `.meta` gate, GUID and reference lookups, asset moves, shader inventory, deletion candidates and install folder sync.
- Settings live in the `[asset]` table of the consumer repo's `crepidoma.toml`; a command-line argument wins.
- The Unity project is found by the Unity version file in its `ProjectSettings`, in any folder. With several, pass `--project DIR` or set `unity` under `[roots]`.
- Configured and argument paths are relative to the project root; `--report FILE` is relative to the current folder.
- Paths Unity never imports (names starting with `.` or ending in `~`, `cvs`, `.tmp`) are skipped everywhere.
- References are found in every text file, in any form; binary serialized assets are counted and named as not searched.
- A material is `dead` only when nothing can reach it; under `Resources`, in a bundle, embedded, or with binary files about, it is `unproven`.
- A shader is `used`, `unproven` or `unused` in the same sense; UsePass, Fallback and Dependency keep what a used shader needs, and a `Shader.Find` on a built name leaves the rest `unproven`.
- Submodules below the searched folders are named as not searched, and then nothing is called clean, unused or dead.
- `asset:unused` counts direct references only: delete, then run again. It does not see a folder that a script or build step reads by path; name such folders in `exclude`. Nothing is deleted.
- `asset:unused` also searches files git ignores, and reads names in model and material sources, `#include` targets and `.cs` literals holding part of a path. A model source it cannot read (`.max`, a Zstandard `.blend`, a Git LFS pointer) leaves the textures and materials Unity's search would find `unproven why=model`; a repository inside the project is named and leaves the rest `unproven`.
- UTF-16 files with a byte order mark are decoded and searched. Any other file git calls binary (`.dll`, `.bin`, `.zip`, an unfetched Git LFS pointer) is counted, named in `--report` and leaves the rest `unproven why=binary`; images, audio, video and fonts are exempt.
- The setting `no_references` (or `--no-references`, which replaces it) names endings such as `.bin`, or globs and folders, of files that hold no reference: they stop blocking, every run counts them, and without it the output ends with the unreadable kinds and the setting to use. Each unread file, declared or not, is still searched as bytes for asset GUIDs and names, and a hit leaves that asset `unproven why=binary-hit`.
- Reading never refreshes the git index: git runs with `GIT_OPTIONAL_LOCKS=0` and compares with `diff-files`.
- A move takes asset and `.meta` together or not at all; if putting them back fails, it prints the repair commands.
- A sync never writes or deletes through a link or junction, stops on a file/folder conflict and never reuses a backup folder.
- A sync refuses a backup folder inside the source or install folder, and names each file that failed after doing the rest.
- Git variables such as `GIT_DIR` are ignored; only `asset:meta --staged` reads `GIT_INDEX_FILE`, and only for an index of this repository.
- A path, folder or root that is not there, or a `.meta` gate path outside the roots, is a usage error.
- No default exists for `mods_source`, `mods_install` (sync and diff) and `mods_backups` (`--apply`).

Keys, all optional unless a default is none:

- Key `roots`, default `["Assets"]`: folders the `.meta` gate and the shader inventory judge.
- Key `exclude`, default `[]`: folders or globs below the roots to skip.
- Key `meta_roots`, default `["Assets", "Packages", "Library/PackageCache"]`: where GUIDs are declared.
- Key `third_party`, default `["Packages"]`: folder names or paths the inventory skips without `--all`.
- Key `own_content`, default `[]`: folders that count as own even inside a third-party one.
- Key `shader_words`, default `[]`: identifier words the inventory flags per shader.
- Key `no_references`, default `[]`: endings, globs or folders of files `asset:unused` may treat as holding no reference.
- Key `mods_source`, default none: folder to copy from.
- Key `mods_install`, default none: installed folder; `~` and variables expand.
- Key `mods_backups`, default none: backup folder inside the repository, or `--backups`.
- Key `mods_keep`, default `[]`: names, or paths from the top such as `ModA/Saves`, never read or written; one matching nothing is warned about and stops `--delete --apply` before any write (exit 2). Name an entry that may be absent with `--keep-missing-ok ENTRY...`.
- Key `mods_exclude`, default `["*.meta"]`: file names never read or written.

## Contents

<!-- contents:start -->

- [`Taskfile.yml`](Taskfile.yml) - Task namespace with 10 tasks.

<!-- contents:end -->
