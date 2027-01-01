# Tools

- Repo tools: scrub, ratchet, drift, denylist, release, pin, folder READMEs.
- Folder README purposes: `[files]` keys in the purposes TOML may be repo-relative paths (forward slashes on every OS) with the basename as fallback; `include = ["docs/folder-purposes.d/*.toml"]` merges more files (duplicate keys are an error); `task docs:purpose -- <path> "<text>" [--replace]` sets one and refreshes the READMEs.

## Contents

<!-- contents:start -->

- [`artifact_kit/`](artifact_kit/README.md) - Stylesheet and scripts the artifact builder inlines into a page.
- [`artifact.py`](artifact.py) - Build self-contained claude.ai artifact pages from a JSON spec.
- [`artifact_budget.py`](artifact_budget.py) - Text budget of an artifact page: warnings when prose outweighs the widgets.
- [`artifact_check.py`](artifact_check.py) - Lint claude.ai artifact HTML pages against the publish rules.
- [`artifact_check_css.py`](artifact_check_css.py) - CSS-side rules of artifact_check: stylesheet parsing, theme tokens and literal colours.
- [`artifact_examples.py`](artifact_examples.py) - Small working example specs, one per kind, for `artifact.py new`.
- [`artifact_shapes.py`](artifact_shapes.py) - Field shapes of each artifact section type, and the whole-graph checks.
- [`artifact_shot.py`](artifact_shot.py) - Screenshot an artifact page with a headless browser, in a forced colour theme.
- [`artifact_spec.py`](artifact_spec.py) - Validation of an artifact page spec; see artifact_kit/SPEC.md for the schema.
- [`artifact_widgets.py`](artifact_widgets.py) - Shapes and cross-checks of the correlation widgets: layers, pivot, treemap, sankey, heatmap.
- [`bump_pillars.py`](bump_pillars.py) - Bump the Crepidoma submodule of several pillars to a release tag, one PR each.
- [`code_refs.py`](code_refs.py) - List references to a symbol in tracked source files.
- [`csharp_assemblies.py`](csharp_assemblies.py) - Which assembly every C# file of a Unity project compiles into.
- [`csharp_build.py`](csharp_build.py) - Compile the generated C# solution without the editor; errors as `path(line): code message`.
- [`csharp_csproj.py`](csharp_csproj.py) - Rewrite the Compile items of generated Unity csproj files from the .cs files on disk.
- [`csharp_fmt.py`](csharp_fmt.py) - Format or check C# with the CSharpier pinned in the repository's dotnet tool manifest.
- [`csharp_layout.py`](csharp_layout.py) - Where things are: vendor-fixed names, the project, its source roots, assemblies and dotnet.
- [`csharp_members.py`](csharp_members.py) - Which type a masked line belongs to, and the members a primary constructor declares.
- [`csharp_mirror.py`](csharp_mirror.py) - Copies of generated csproj files in the per-user cache, reading their sources from the project.
- [`csharp_parse.py`](csharp_parse.py) - C# text analysis without a compiler: masking, declarations and member extents.
- [`csharp_room.py`](csharp_room.py) - Lines left under the file cap, and the partial file to split next.
- [`csharp_show.py`](csharp_show.py) - Print one C# type or member, a line range, the matches or the outline of a file, bounded.
- [`csharp_solution.py`](csharp_solution.py) - Derive a buildable solution when a generated one lists two projects under one name.
- [`csharp_source.py`](csharp_source.py) - Shared C# reading for the csharp tools: config, search, declarations and member extents.
- [`csharp_statics.py`](csharp_statics.py) - Static state that survives entering Play Mode with domain reload off.
- [`csharp_statics_parse.py`](csharp_statics_parse.py) - Read C# text into the types it declares: their static members, static methods and reset hooks.
- [`csharp_where.py`](csharp_where.py) - Where a C# symbol is declared, used, tested and documented, in one short answer.
- [`denylist.py`](denylist.py) - Write the scrub denylist: names of private or remote-less repos under a pillars directory.
- [`device_adb.py`](device_adb.py) - Android transport over adb: finding adb, parsing its device list, the device commands.
- [`device_bundle.py`](device_bundle.py) - Install an Android app bundle (.aab) on a connected device through bundletool.
- [`device_cli.py`](device_cli.py) - Screenshot, touch, type, read the log of and install on a connected Android device.
- [`device_transport.py`](device_transport.py) - What every device platform shares: the transport interface, device choice, checks and errors.
- [`drift_check.py`](drift_check.py) - Compare a pillar checkout with Crepidoma-owned files.
- [`drift_map.toml`](drift_map.toml) - Crepidoma files and where pillars kept copies.
- [`edit_file.py`](edit_file.py) - Exact text replacement and insertion in one file, with a one-line receipt.
- [`file_link.py`](file_link.py) - Print a clickable file link for each path, in the form the running OS opens.
- [`folder_readme.py`](folder_readme.py) - Keep a README.md in every tracked folder with a generated contents list.
- [`harvest.py`](harvest.py) - Find the reusable tools of every project with Claude sessions on this machine.
- [`harvest_calls.py`](harvest_calls.py) - Which tasks a shell command runs, and in which directory.
- [`harvest_common.py`](harvest_common.py) - Shared pieces of the harvest tools: repo lookup, report location, tracked files, capped output.
- [`harvest_dupes.py`](harvest_dupes.py) - Script files that are identical or near-identical across projects.
- [`harvest_imports.py`](harvest_imports.py) - How tied a file is to its project, before porting it.
- [`harvest_projects.py`](harvest_projects.py) - Which projects have Claude sessions here, where their Taskfiles sit, what they are made of.
- [`harvest_tasks.py`](harvest_tasks.py) - List a project's own tasks from every Taskfile it has, and join their use counts.
- [`harvest_uses.py`](harvest_uses.py) - Read each project folder's transcripts and join every task call to the Taskfile it ran.
- [`image_colours.py`](image_colours.py) - Share of given colours in PNG files, for example the magenta of a broken shader.
- [`image_common.py`](image_common.py) - Shared pieces of the image tools: boxes, colours, input sets, safe outputs and config.
- [`image_crop.py`](image_crop.py) - Crop a box from an image and upscale it with nearest-neighbour, so single pixels stay visible.
- [`image_diff.py`](image_diff.py) - Changed area and score between two images, or between same-named PNGs of two folders.
- [`image_png.py`](image_png.py) - Decode 8-bit RGB and RGBA non-interlaced PNG files with the standard library only.
- [`image_sheet.py`](image_sheet.py) - Labelled contact sheet of PNG folders: rows are file names, columns are folders.
- [`jscpd_pct.py`](jscpd_pct.py) - Print the total duplicated-lines percent from a jscpd JSON report.
- [`model_pins.py`](model_pins.py) - Check or set the model pins of pillars' .claude/settings.json from the template.
- [`path_guard.py`](path_guard.py) - Path guard shared by tools that write files named on the command line.
- [`pin_pillar.py`](pin_pillar.py) - Pin a pillar's Crepidoma submodule to a release tag without discarding changes.
- [`project_root.py`](project_root.py) - Find a project inside a repo by its vendor marker file, never by an assumed folder layout.
- [`ratchet.py`](ratchet.py) - Ratchet quality metrics so they never get worse.
- [`read_range.py`](read_range.py) - Print numbered line ranges of one or more files, at most 60 lines per call.
- [`release.py`](release.py) - Bump the plugin version, prepend a CHANGELOG entry, commit and tag. Never pushes.
- [`review_files.py`](review_files.py) - Review helpers that keep big text out of the chat: write it to a file, print the path.
- [`scrub_check.py`](scrub_check.py) - Fail when files carry local paths, emails, tokens or denylisted names.
- [`sdd_ledger.py`](sdd_ledger.py) - SDD ledger helpers: append a progress line, defer Low/Minor review findings as TODO entries.
- [`unity_asmdef.py`](unity_asmdef.py) - Which assembly owns which source, read from asmdef and asmref files as Unity reads them.
- [`unity_assembly.py`](unity_assembly.py) - One asmdef as Unity reads it.
- [`unity_common.py`](unity_common.py) - Shared parts of the unity tools: config, project, injected process access and receipts.
- [`unity_compile.py`](unity_compile.py) - Compile check of the changed assemblies without opening the editor.
- [`unity_csharp.py`](unity_csharp.py) - The test fixtures a C# source declares, read without a compiler.
- [`unity_csproj.py`](unity_csproj.py) - Text handling of the .csproj files Unity writes; no process runs here.
- [`unity_defines.py`](unity_defines.py) - Which asmdefs the editor compiles now, from the asmdef and what the project defines.
- [`unity_editor.py`](unity_editor.py) - Find the installed Unity editor for a project's version.
- [`unity_filter.py`](unity_filter.py) - Run only some tests: by fixture name, or the ones that mirror the changed files.
- [`unity_layout.py`](unity_layout.py) - Every file and folder name Unity itself fixes, each relative to a found project or install.
- [`unity_packages.py`](unity_packages.py) - Reading a project's source trees and packages as the Unity Package Manager resolves them.
- [`unity_platforms.py`](unity_platforms.py) - Player test runs of unity_run.py: build targets, test settings and the build line in the log.
- [`unity_procs.py`](unity_procs.py) - Whether an editor is open on a project, and waiting until it is free. Nothing is ever killed.
- [`unity_report.py`](unity_report.py) - Verdict of a finished test run, read from the NUnit results XML Unity writes.
- [`unity_run.py`](unity_run.py) - Run the Unity editor in batch mode and print a short receipt.
- [`unity_stamp.py`](unity_stamp.py) - The record of the last successful compile, and the digest that keeps it valid.
- [`upgrade.py`](upgrade.py) - Upgrade one pillar to the newest Crepidoma in one call: submodule, model pins, plugin.

<!-- contents:end -->
