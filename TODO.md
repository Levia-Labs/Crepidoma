# TODO

## 1 Ship folder README task to pillars

status: done
class: tooling

Directive 14 asks every project for per-folder READMEs, but tools/folder_readme.py and docs:readmes live only in the root Taskfile; expose them through a shared namespace and pre-commit hook.

## 2 git:land fails with 'checks: none registered' now that Actions is disabled org-wide

status: done
class: bug

Actions disabled on every Levia-Labs repo 2026-10-31. taskfiles/git/land.py:148 raises when no checks register; add a no-checks path (flag or treat none-registered as pass after local gate). templates/ci.yml and .github/workflows still ship CI to pillars.

## 3 artifact kit: treemap tap zooms at once on touch

status: done
class: bug

tools/artifact_kit/treemap.js: emulated hover and click arrive together on touch, so a tap zooms instead of showing the tooltip first.

## 4 artifact kit: graph leaves blank space under short columns

status: done
class: bug

tools/artifact_kit/graph.js: pages with one tall column (10 nodes) leave empty space below the shorter columns.

## 5 artifact kit: UI dictionary covers en and pl only

status: done
class: tooling

tools/artifact_kit/ui.json: any other lang falls back to en unless the spec supplies ui.

## 6 artifact kit: verify layout and touch on a real phone

status: open
class: tooling

Only checked at 400px through an iframe wrapper (headless Edge has a minimum window width); touch never tested on a device.

## 7 release.py leaves Unreleased entries behind

status: done
class: tooling

tools/release.py bump() prepends an empty '## vX.Y.Z' header above the whole CHANGELOG body instead of renaming the first '## Unreleased' section. Result: v0.6.5 to v0.8.1 headers are empty and two '## Unreleased' sections hold the real entries. Fix: rename the top Unreleased section to the version, open a fresh empty Unreleased; add a test in tests/test_release.py.

## 8 Agent cap counts stopped agents as running for four hours

status: done
class: hooks

scripts/hooks_pre_tool.py running_agents() counts every `subagents/*.meta.json` without `finished` and younger than RUNNING_SECONDS (4 h). An agent stopped with TaskStop never gets `finished` written, so it keeps counting. In one session five cancelled lanes plus one live agent hit MAX_AGENTS (6) and every dispatch was refused with "6 agents are already running or starting" while only one ran; the workaround was setting `finished: true` in the five meta files by hand. Fix: treat an agent as stopped when its transcript (`agent-<id>.jsonl` beside the meta file) has not changed for a short idle window, or when the harness records a stop, instead of relying on `finished` alone; add a test with a stopped-agent meta file.

## 9 pre-commit: fresh Windows installs of the prettier hook fail because nodeenv picks a Node alpha

status: open
class: bug

nodeenv 1.11.0 resolves 'latest' to 27.0.0-alpha.* and dies parsing it (ValueError '0-alpha'). Pin default_language_version.node in .pre-commit-config.yaml and templates/.pre-commit-config.yaml. Workaround: a temporary setup.cfg with [nodeenv] node = 22.23.4, then uv run pre-commit install-hooks.

## 10 lint:sg:test fails without rule sets under the newest ast-grep

status: open
class: tooling

With no rule set enabled, the run in taskfiles/lint/sg.yml stops with 'No test cases were run' because the ast-grep version is not pinned. Pin the version, or treat an empty shared test folder as skipped.

## 11 upgrade.py: plugin step crashes on Windows when claude is an npm shim

status: done
class: bug

tools/upgrade.py runs ['claude', ...] through subprocess, which cannot start claude.cmd: FileNotFoundError WinError 2 in step_marketplace, so task setup:upgrade exits 1 after the hooks step. Resolve the executable with shutil.which first (step_marketplace and step_plugin).
