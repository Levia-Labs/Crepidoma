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
- [`asset_common.py`](asset_common.py) - Shared base of the asset tools: project root, asset config table, git calls and capped output.
- [`asset_index.py`](asset_index.py) - The shared GUID index over Unity .meta files, and the search for references to GUIDs.
- [`asset_meta.py`](asset_meta.py) - Gate Unity .meta hygiene: missing, orphan, duplicate-GUID and GUID-less metadata.
- [`asset_mods.py`](asset_mods.py) - Compare and sync an installed folder with a source folder, such as a mod tree and its install.
- [`asset_mods_sync.py`](asset_mods_sync.py) - Which files of an install folder a sync may touch, and how it writes them.
- [`asset_move.py`](asset_move.py) - Move or rename Unity assets together with their .meta files through git; a dry run by default.
- [`asset_move_apply.py`](asset_move_apply.py) - Move files on disk and their git index entries as one step that is all or nothing.
- [`asset_ref.py`](asset_ref.py) - Resolve a Unity GUID to its asset and list who references an asset, in the tree or at a git ref.
- [`asset_search.py`](asset_search.py) - git listings and git grep over a Unity project, minus what Unity never imports.
- [`asset_shader_dups.py`](asset_shader_dups.py) - Materials that are the same material: .mat files identical but for their name.
- [`asset_shader_parse.py`](asset_shader_parse.py) - Pure parsers of ShaderLab and HLSL text, Shader Graph JSON and include chains.
- [`asset_shader_reach.py`](asset_shader_reach.py) - Whether anything can reach a shader or material: used, unproven or unused, and why.
- [`asset_shader_report.py`](asset_shader_report.py) - Merge candidates, the Markdown report and the summary lines of the shader inventory.
- [`asset_shader_scan.py`](asset_shader_scan.py) - The file-reading half of the shader tools: shaders, materials, code literals, Addressables.
- [`asset_shader_usage.py`](asset_shader_usage.py) - Who uses a shader: its materials, what references each one, and whether anything keeps it.
- [`asset_shaders.py`](asset_shaders.py) - Inventory of every shader, Shader Graph and include, with material counts and merge candidates.
- [`asset_unsearched.py`](asset_unsearched.py) - Files `git grep` passes over as binary: UTF-16 text is decoded to be searched, the rest named.
- [`asset_unused.py`](asset_unused.py) - List the assets nothing is seen to reach, as candidates for deletion; nothing is deleted.
- [`asset_unused_blind.py`](asset_unused_blind.py) - Referrers no search reads: what a project declares about them, and what their bytes still show.
- [`asset_unused_models.py`](asset_unused_models.py) - Which files a model or material source names, or could find by Unity's own search.
- [`asset_unused_text.py`](asset_unused_text.py) - What text files say about other files: `#include` targets and paths written in `.cs`.
- [`asset_unused_why.py`](asset_unused_why.py) - The state of one asset: used, unproven and why, or unused.
- [`bump_pillars.py`](bump_pillars.py) - Bump the Crepidoma submodule of several pillars to a release tag, one PR each.
- [`code_refs.py`](code_refs.py) - List references to a symbol in tracked source files.
- [`db_lock.py`](db_lock.py) - Read a live database's files without getting in its writer's way, and see whether one writes.
- [`db_open.py`](db_open.py) - Open a private copy of a SQLite database that can only be read.
- [`db_query.py`](db_query.py) - Read a SQLite database without locking or changing it: one SELECT, or the list of tables.
- [`denylist.py`](denylist.py) - Write the scrub denylist: names of private or remote-less repos under a pillars directory.
- [`drift_check.py`](drift_check.py) - Compare a pillar checkout with Crepidoma-owned files.
- [`drift_map.toml`](drift_map.toml) - Crepidoma files and where pillars kept copies.
- [`edit_file.py`](edit_file.py) - Exact text replacement and insertion in one file, with a one-line receipt.
- [`file_link.py`](file_link.py) - Print a clickable file link for each path, in the form the running OS opens.
- [`folder_readme.py`](folder_readme.py) - Keep a README.md in every tracked folder with a generated contents list.
- [`jscpd_pct.py`](jscpd_pct.py) - Print the total duplicated-lines percent from a jscpd JSON report.
- [`model_pins.py`](model_pins.py) - Check or set the model pins of pillars' .claude/settings.json from the template.
- [`path_guard.py`](path_guard.py) - Path guard shared by tools that write files named on the command line.
- [`perf_compare.py`](perf_compare.py) - Compare two frame-time recordings: mean, median, percentiles, worst frames, share over budget.
- [`perf_frames.py`](perf_frames.py) - Read one frame-time recording, a CSV or JSON file with a named column, as milliseconds.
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
