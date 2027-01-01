# Tests

- Pytest suite for tools, configs, templates, Taskfiles and ADRs.

## Contents

<!-- contents:start -->

- [`fixtures/`](fixtures/README.md) - Folder.
- [`test_adrs.py`](test_adrs.py) - Tests for `adrs`.
- [`test_artifact.py`](test_artifact.py) - Tests for `artifact`.
- [`test_artifact_check.py`](test_artifact_check.py) - Tests for `artifact_check`.
- [`test_artifact_guards.py`](test_artifact_guards.py) - Tests for `artifact_guards`.
- [`test_artifact_shot.py`](test_artifact_shot.py) - Tests for `artifact_shot`.
- [`test_artifact_ui.py`](test_artifact_ui.py) - Tests for `artifact_ui`.
- [`test_artifact_widgets.py`](test_artifact_widgets.py) - Tests for `artifact_widgets`.
- [`test_bump_pillars.py`](test_bump_pillars.py) - Tests for `bump_pillars`.
- [`test_code_refs.py`](test_code_refs.py) - Tests for `code_refs`.
- [`test_configs.py`](test_configs.py) - Tests for `configs`.
- [`test_csharp_build.py`](test_csharp_build.py) - Tests for `csharp_build`.
- [`test_csharp_checked.py`](test_csharp_checked.py) - A run that checked nothing, or only part of what it claims, must never read as a pass.
- [`test_csharp_csproj.py`](test_csharp_csproj.py) - Tests for `csharp_csproj`.
- [`test_csharp_fmt.py`](test_csharp_fmt.py) - Tests for `csharp_fmt`.
- [`test_csharp_graph.py`](test_csharp_graph.py) - csharp:graph over asmdef and csproj files: cycles, layers and rules.
- [`test_csharp_graph_msbuild.py`](test_csharp_graph_msbuild.py) - csharp:graph over MSBuild files beyond the csproj: props, targets, imports and properties.
- [`test_csharp_graph_refs.py`](test_csharp_graph_refs.py) - csharp:graph: DLL references, overrideReferences, asmref and forbidding a DLL.
- [`test_csharp_inspect.py`](test_csharp_inspect.py) - csharp:inspect: reports that prove nothing fail, and the baseline only shrinks.
- [`test_csharp_layouts.py`](test_csharp_layouts.py) - Every csharp tool on invented layouts: at the repo root, nested with spaces, and plain .NET.
- [`test_csharp_lookup.py`](test_csharp_lookup.py) - Declarations, references and bounded output: what show and where answer.
- [`test_csharp_mirror.py`](test_csharp_mirror.py) - Stale projects build from synced copies in the user cache; the repository is not touched.
- [`test_csharp_partials.py`](test_csharp_partials.py) - csharp:partials: scattered parts and limits, in a Unity project and a plain .NET one.
- [`test_csharp_room.py`](test_csharp_room.py) - Tests for `csharp_room`.
- [`test_csharp_show.py`](test_csharp_show.py) - Tests for `csharp_show`.
- [`test_csharp_solution.py`](test_csharp_solution.py) - Tests for `csharp_solution`.
- [`test_csharp_source.py`](test_csharp_source.py) - Tests for `csharp_source`.
- [`test_csharp_statics.py`](test_csharp_statics.py) - Tests for `csharp_statics`.
- [`test_csharp_unused.py`](test_csharp_unused.py) - csharp:unused:check: staged deletions, strings, asset references and what cannot be judged.
- [`test_csharp_unused_cases.py`](test_csharp_unused_cases.py) - csharp:unused:check, one row per way a use can hide: nothing a text search can see is dropped.
- [`test_csharp_unused_repo.py`](test_csharp_unused_repo.py) - csharp:unused:check over the repository: assets, the index, renames and long answers.
- [`test_csharp_unused_second.py`](test_csharp_unused_second.py) - csharp:unused:check, second table: declarations and text shapes that once read as no use.
- [`test_csharp_unused_unread.py`](test_csharp_unused_unread.py) - csharp:unused:check: encodings, asset shapes, and everything that is named when not searched.
- [`test_csharp_where.py`](test_csharp_where.py) - Tests for `csharp_where`.
- [`test_denylist.py`](test_denylist.py) - Tests for `denylist`.
- [`test_drift_check.py`](test_drift_check.py) - Tests for `drift_check`.
- [`test_edit_file.py`](test_edit_file.py) - Tests for `edit_file`.
- [`test_file_link.py`](test_file_link.py) - repo:link prints one bare file URI per path, in the form the running OS opens.
- [`test_folder_readme.py`](test_folder_readme.py) - Tests for `folder_readme`.
- [`test_git_commit_retry.py`](test_git_commit_retry.py) - Tests for `git_commit_retry`.
- [`test_git_env_isolation.py`](test_git_env_isolation.py) - Tests for `git_env_isolation`.
- [`test_git_land.py`](test_git_land.py) - Tests for `git_land`.
- [`test_git_task_guards.py`](test_git_task_guards.py) - Tests for `git_task_guards`.
- [`test_history.py`](test_history.py) - Tests for `history`.
- [`test_mine.py`](test_mine.py) - Tests for `mine`.
- [`test_model_pins.py`](test_model_pins.py) - Tests for `model_pins`.
- [`test_pin_pillar.py`](test_pin_pillar.py) - Tests for `pin_pillar`.
- [`test_precommit_hooks.py`](test_precommit_hooks.py) - Tests for `precommit_hooks`.
- [`test_project_root.py`](test_project_root.py) - Project discovery works for any folder layout and refuses to guess.
- [`test_quality_jscpd.py`](test_quality_jscpd.py) - Tests for `quality_jscpd`.
- [`test_quality_nested.py`](test_quality_nested.py) - Tests for `quality_nested`.
- [`test_ratchet.py`](test_ratchet.py) - Tests for `ratchet`.
- [`test_ratchet_skip.py`](test_ratchet_skip.py) - Tests for `ratchet_skip`.
- [`test_read_range.py`](test_read_range.py) - Tests for `read_range`.
- [`test_release.py`](test_release.py) - Tests for `release`.
- [`test_review_files.py`](test_review_files.py) - Tests for `review_files`.
- [`test_scrub_check.py`](test_scrub_check.py) - Tests for `scrub_check`.
- [`test_sdd_ledger.py`](test_sdd_ledger.py) - Tests for `sdd_ledger`.
- [`test_spend_reads.py`](test_spend_reads.py) - Tests for `spend_reads`.
- [`test_taskfiles.py`](test_taskfiles.py) - Tests for `taskfiles`.
- [`test_templates.py`](test_templates.py) - Tests for `templates`.
- [`test_upgrade.py`](test_upgrade.py) - Tests for `upgrade`.

<!-- contents:end -->
