# Csharp

- Task namespace for Unity C# projects: find, show, measure, format, compile without the editor and check domain-reload statics.
- The project is the Unity one (it has a ProjectVersion file), else the folder with a solution: `--project DIR`, then `[roots]` in `crepidoma.toml`, then found. Several projects need a choice.
- The dotnet host is `--dotnet`, then the DOTNET_HOST_PATH and DOTNET_ROOT variables, then PATH, then the Windows and per-user install folders.
- A generated solution that names two projects alike (an assembly and its player variant) is built from a copy in the per-user cache that keeps one of each; `--player` keeps the player variants.
- A build check leaves the repository's project files alone. Stale csproj files (their Compile items differ from disk) are synced in copies in the same cache, which read the sources from the project and keep obj and bin beside themselves; `--sync` updates the files in place instead.
- An asmref into a package's assembly keeps every item of that csproj whose file exists and adds the files found; an asmdef that is in neither the source roots, the package cache nor a `file:` package is named as `asmdef not found`. `--sync` writes nothing when a file still on disk would end up in no project.
- The receipt names asmdef assemblies that no csproj compiles as `not covered`; platform-limited ones legitimately have none.
- For statics, the nearest asmdef or asmref says whether a file is editor or test code; an `Editor` folder means that only in a Unity project, where no asmdef owns the file; in a plain .NET project its code is runtime code. Submodules and nested repositories under the source roots are searched too. Folder names are taken literally, `[` included, and a given or configured root without a `.cs` file is an error.
- Formatting hands CSharpier `.cs` files only, in as many calls as the command line needs, and counts those.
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
```

## Contents

<!-- contents:start -->

- [`Taskfile.yml`](Taskfile.yml) - Task namespace with 7 tasks.

<!-- contents:end -->
