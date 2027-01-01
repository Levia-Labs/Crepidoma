# Csharp

- Task namespace for Unity C# projects: find, show, measure, format, compile without the editor, check domain-reload statics, deletions, partial types, assembly references and InspectCode findings.
- The project is the Unity one (it has a ProjectVersion file), else the folder with a solution: `--project DIR`, then `[roots]` in `crepidoma.toml`, then found. Several projects need a choice.
- The dotnet host is `--dotnet`, then the DOTNET_HOST_PATH and DOTNET_ROOT variables, then PATH, then the Windows and per-user install folders.
- A generated solution that names two projects alike (an assembly and its player variant) is built from a copy in the per-user cache that keeps one of each; `--player` keeps the player variants.
- A build check leaves the repository's project files alone. Stale csproj files (their Compile items differ from disk) are synced in copies in the same cache, which read the sources from the project and keep obj and bin beside themselves; `--sync` updates the files in place instead.
- An asmref into a package's assembly keeps every item of that csproj whose file exists and adds the files found; an asmdef that is in neither the source roots, the package cache nor a `file:` package is named as `asmdef not found`. `--sync` writes nothing when a file still on disk would end up in no project.
- The receipt names asmdef assemblies that no csproj compiles as `not covered`; platform-limited ones legitimately have none.
- For statics, the nearest asmdef or asmref says whether a file is editor or test code; an `Editor` folder means that only in a Unity project, where no asmdef owns the file; in a plain .NET project its code is runtime code. Submodules and nested repositories under the source roots are searched too. Folder names are taken literally, `[` included, and a given or configured root without a `.cs` file is an error.
- Formatting hands CSharpier `.cs` files only, in as many calls as the command line needs, and counts those.
- The deletion check is a text search and finding nothing is no proof: only `csharp:build` is. It reads the `.cs` files staged for deletion, and what stays, from the git index; named files are checked against the disk. A move git detects with the `.meta` GUID unchanged is not a deletion. It is a text search: every whole-word occurrence of a removed name is a possible use, comments and strings included, unless that token is the name another declaration gives itself. For a removed type that is its name, its extension methods and nested types (members only as exact strings and Unity events); for a removed part of a partial type, every member declared there. Scenes, prefabs and assets are searched across the repository and local packages for the script GUID, as are XAML, Razor, UXML, link.xml, XML and JSON for names. More than 15 uses are listed per file with counts; `--report` keeps every line.
- It exits 1 on a possible use; 3 with nothing to check, or with something it could not search or judge, all named as `not judged`. Judged by a compile only: operators, constructors, indexers, members a base type or framework may call unseen, query-pattern methods (`Select`, `Where`, `Add`, `Dispose` and the like), the base list, constraints and attributes that only a removed partial part states, and files without a type. Not searched: submodules not checked out or removed, files outside a sparse checkout, ignored C#, binary, unreadable or undecodable files. A namespace no staying file declares any more counts as a use wherever a `using` or qualified name keeps it. Exit 0 means only that the search found no use.
- The assembly graph reads asmdef, asmref and DLL settings (`overrideReferences` off references every automatic DLL) in a Unity project; else csproj files with the nearest Directory.Build.props and .targets and their resolvable imports. It does not evaluate MSBuild: conditions are ignored, and a reference that needs more than a `$(Name)` set in those files is unresolved. A rule that names no assembly or DLL the project can see exits 2; an unresolved reference exits 3, rules or not.
- The inspection needs InspectCode (`--inspectcode`, INSPECTCODE, PATH, `~/.dotnet/tools/jb` or a tool manifest) and a baseline file of `COUNT RULE` lines. `--update-baseline` creates it or lowers it, never raises it. It fails on a report that is missing, of another solution, or shows no inspected project; a clean report given with `--input` shows none, so a clean pass needs a run. `--arg=--no-build` and other flags go to InspectCode.
- Every setting below is optional and a flag wins over it. Folders are relative to the project; statics_baseline is relative to the config file.

```toml
[csharp]
roots = []              # source folders (--root); default: Unity's two script folders, else the project
test_markers = []       # where: extra path fragments; files with a test attribute are tests anyway
max_lines = 300         # room, show (--cap); default: the plugin's line cap
room_warn = 0           # room (--warn): also list files this close to the cap
show_max = 80           # show (--max); default: the repo:section limit
fmt_paths = []          # fmt; default: Unity's Assets, else the project
solution = ""           # build; default: the solution found in the project
projects = []           # build: these csproj files instead of a solution
sync = false            # build (--sync): update stale csproj files in place, not in cache copies
statics_baseline = ""   # statics (--baseline): accepted findings; no default
statics_skip = []       # statics: extra folders; editor and test code, by its asmdef, always is
reset_attributes = ["RuntimeInitializeOnLoadMethod", "InitializeOnEnterPlayMode"]
reset_methods = []      # statics: method names that are reset hooks whatever their attributes
reset_load_types = ["SubsystemRegistration"]  # [] accepts any load type
lifetime_marker = ""    # statics: comment text that accepts a member with a reason; off when empty
statics_immutable = []  # statics: extra types a readonly reference cannot hold state in
max_parts = 0           # partials (--max-parts): most parts of one type; 0 is no limit
max_part_lines = 0      # partials (--max-lines): most lines of all parts together; 0 is no limit
inspect_baseline = ""   # inspect (--baseline): required, here or as a flag
inspect_include = []    # inspect (--include): count findings in these folders only

[[csharp.graph.forbid]] # graph: one table per rule; names take * and ?
from = "Game.Core*"
to = "Game.UI*"
why = "optional reason"
```

## Contents

<!-- contents:start -->

- [`Taskfile.yml`](Taskfile.yml) - Task namespace with 11 tasks.

<!-- contents:end -->
