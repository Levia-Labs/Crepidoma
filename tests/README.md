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
- [`test_quality_jscpd.py`](test_quality_jscpd.py) - Tests for `quality_jscpd`.
- [`test_quality_nested.py`](test_quality_nested.py) - Tests for `quality_nested`.
- [`test_ratchet.py`](test_ratchet.py) - Tests for `ratchet`.
- [`test_ratchet_skip.py`](test_ratchet_skip.py) - Tests for `ratchet_skip`.
- [`test_read_range.py`](test_read_range.py) - Tests for `read_range`.
- [`test_release.py`](test_release.py) - Tests for `release`.
- [`test_review_files.py`](test_review_files.py) - Tests for `review_files`.
- [`test_scrub_check.py`](test_scrub_check.py) - Tests for `scrub_check`.
- [`test_scrub_hidden.py`](test_scrub_hidden.py) - End-to-end tests for `scrub_hidden` on invented repos; one folder name has a space.
- [`test_scrub_hidden_detect.py`](test_scrub_hidden_detect.py) - Tests for `scrub_hidden_detect`. Identifier-looking values are built from pieces.
- [`test_scrub_hidden_gaps.py`](test_scrub_hidden_gaps.py) - Gaps a review reproduced: names, pushed refs, the denylist, submodules and short listings.
- [`test_scrub_hidden_history.py`](test_scrub_hidden_history.py) - What a push carries: refs, merges, removed lines, tags, addresses and shallow clones.
- [`test_scrub_hidden_judge.py`](test_scrub_hidden_judge.py) - Judged words, allow markers tied to content, and source words that are not committed.
- [`test_scrub_hidden_misses.py`](test_scrub_hidden_misses.py) - Silent passes `scrub_hidden` must not have. Identifier-looking values are built from pieces.
- [`test_scrub_hidden_names.py`](test_scrub_hidden_names.py) - Names that block wherever they stand: matching, collection from a source, review split.
- [`test_scrub_hidden_paths.py`](test_scrub_hidden_paths.py) - Tests for `scrub_hidden_paths`. Real-looking absolute paths are built from pieces.
- [`test_scrub_hidden_source.py`](test_scrub_hidden_source.py) - Tests for `scrub_hidden_source` on invented repos.
- [`test_scrub_hidden_words.py`](test_scrub_hidden_words.py) - Tests for the blocking and review split of `scrub_hidden`, on invented repos.
- [`test_sdd_ledger.py`](test_sdd_ledger.py) - Tests for `sdd_ledger`.
- [`test_spend_reads.py`](test_spend_reads.py) - Tests for `spend_reads`.
- [`test_taskfiles.py`](test_taskfiles.py) - Tests for `taskfiles`.
- [`test_templates.py`](test_templates.py) - Tests for `templates`.
- [`test_upgrade.py`](test_upgrade.py) - Tests for `upgrade`.

<!-- contents:end -->
