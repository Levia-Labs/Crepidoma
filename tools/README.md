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
- [`csharp_clauses.py`](csharp_clauses.py) - What one declaration of a type states about it: base list, constraints, attributes, modifiers.
- [`csharp_csproj.py`](csharp_csproj.py) - Rewrite the Compile items of generated Unity csproj files from the .cs files on disk.
- [`csharp_decls.py`](csharp_decls.py) - The types and members each C# file declares, with namespaces, and git for a named project.
- [`csharp_fmt.py`](csharp_fmt.py) - Format or check C# with the CSharpier pinned in the repository's dotnet tool manifest.
- [`csharp_graph.py`](csharp_graph.py) - The assembly graph of a Unity or .NET project: references, cycles, layers, forbidden edges.
- [`csharp_inspect.py`](csharp_inspect.py) - Run JetBrains InspectCode and hold its findings per rule against a baseline that only shrinks.
- [`csharp_inspect_report.py`](csharp_inspect_report.py) - Read InspectCode reports (XML or SARIF), tell whether one proves anything, and the baseline.
- [`csharp_layout.py`](csharp_layout.py) - Where things are: vendor-fixed names, the project, its source roots, assemblies and dotnet.
- [`csharp_members.py`](csharp_members.py) - Which type a masked line belongs to, and the members a primary constructor declares.
- [`csharp_mirror.py`](csharp_mirror.py) - Copies of generated csproj files in the per-user cache, reading their sources from the project.
- [`csharp_msbuild.py`](csharp_msbuild.py) - What one csproj references, props, targets and imports included; what cannot be read is said.
- [`csharp_names.py`](csharp_names.py) - Shapes of C# text where a name hides: calls without it, `#if` branches, `this`, namespaces.
- [`csharp_parse.py`](csharp_parse.py) - C# text analysis without a compiler: masking, declarations and member extents.
- [`csharp_partials.py`](csharp_partials.py) - Partial types whose parts are scattered or grew past a limit.
- [`csharp_room.py`](csharp_room.py) - Lines left under the file cap, and the partial file to split next.
- [`csharp_show.py`](csharp_show.py) - Print one C# type or member, a line range, the matches or the outline of a file, bounded.
- [`csharp_solution.py`](csharp_solution.py) - Derive a buildable solution when a generated one lists two projects under one name.
- [`csharp_source.py`](csharp_source.py) - Shared C# reading for the csharp tools: config, search, declarations and member extents.
- [`csharp_statics.py`](csharp_statics.py) - Static state that survives entering Play Mode with domain reload off.
- [`csharp_statics_parse.py`](csharp_statics_parse.py) - Read C# text into the types it declares: their static members, static methods and reset hooks.
- [`csharp_text.py`](csharp_text.py) - One way to turn a source or asset file into text, and one spelling per C# identifier.
- [`csharp_unused.py`](csharp_unused.py) - Text search for uses of C# about to be deleted: no proof of none, only csharp:build is.
- [`csharp_unused_assets.py`](csharp_unused_assets.py) - Where scenes, prefabs, views and data files still point at C# that is going away.
- [`csharp_unused_search.py`](csharp_unused_search.py) - Which C# names go away with the removed files, and every place a staying file writes one.
- [`csharp_unused_tree.py`](csharp_unused_tree.py) - The repository as csharp:unused:check reads it: the index for staged deletions, else the disk.
- [`csharp_where.py`](csharp_where.py) - Where a C# symbol is declared, used, tested and documented, in one short answer.
- [`denylist.py`](denylist.py) - Write the scrub denylist: names of private or remote-less repos under a pillars directory.
- [`drift_check.py`](drift_check.py) - Compare a pillar checkout with Crepidoma-owned files.
- [`drift_map.toml`](drift_map.toml) - Crepidoma files and where pillars kept copies.
- [`edit_file.py`](edit_file.py) - Exact text replacement and insertion in one file, with a one-line receipt.
- [`file_link.py`](file_link.py) - Print a clickable file link for each path, in the form the running OS opens.
- [`folder_readme.py`](folder_readme.py) - Keep a README.md in every tracked folder with a generated contents list.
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
- [`upgrade.py`](upgrade.py) - Upgrade one pillar to the newest Crepidoma in one call: submodule, model pins, plugin.

<!-- contents:end -->
