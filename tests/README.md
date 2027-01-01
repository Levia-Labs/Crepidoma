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
- [`test_asset_brackets.py`](test_asset_brackets.py) - Folder names holding glob characters, in every asset tool that takes a folder.
- [`test_asset_common.py`](test_asset_common.py) - Tests for `asset_common`.
- [`test_asset_git_env.py`](test_asset_git_env.py) - What a git hook exports must not redirect the asset tools to another repository or index.
- [`test_asset_index.py`](test_asset_index.py) - Tests for `asset_index`.
- [`test_asset_meta.py`](test_asset_meta.py) - Tests for `asset_meta`.
- [`test_asset_mods.py`](test_asset_mods.py) - Tests for `asset_mods`.
- [`test_asset_mods_sync.py`](test_asset_mods_sync.py) - Sync safety: kept paths, read-only and failing files, and where backups may lie.
- [`test_asset_move.py`](test_asset_move.py) - Tests for `asset_move`.
- [`test_asset_ref.py`](test_asset_ref.py) - Tests for `asset_ref`.
- [`test_asset_shader_parse.py`](test_asset_shader_parse.py) - Tests for `asset_shader_parse`.
- [`test_asset_shader_reach.py`](test_asset_shader_reach.py) - Tests for `asset_shader_reach`.
- [`test_asset_shaders.py`](test_asset_shaders.py) - Tests for `asset_shaders`.
- [`test_asset_submodules.py`](test_asset_submodules.py) - Tests for `asset_submodules`.
- [`test_asset_taskfile.py`](test_asset_taskfile.py) - Tests for `asset_taskfile`.
- [`test_asset_unsearched.py`](test_asset_unsearched.py) - Referrers git treats as binary are never silent, and reading never touches a git index.
- [`test_asset_unused.py`](test_asset_unused.py) - Tests for `asset_unused`.
- [`test_asset_unused_declared.py`](test_asset_unused_declared.py) - Kinds a project declares free of references, and the byte search that still looks into them.
- [`test_asset_unused_doubt.py`](test_asset_unused_doubt.py) - Ways an asset is reached that the GUID index does not show: never unused then.
- [`test_bump_pillars.py`](test_bump_pillars.py) - Tests for `bump_pillars`.
- [`test_code_refs.py`](test_code_refs.py) - Tests for `code_refs`.
- [`test_configs.py`](test_configs.py) - Tests for `configs`.
- [`test_db_lock.py`](test_db_lock.py) - Reading beside a second process that writes: it is noticed, and never gets in its way.
- [`test_db_query.py`](test_db_query.py) - Tests for `db_query`.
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
- [`test_perf_compare.py`](test_perf_compare.py) - Tests for `perf_compare`.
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
