# Changelog

## Unreleased

## v1.1.0 - 2027-01-02

- feat(setup): `task setup:upgrade -- --commit` (and `task crepidoma:upgrade -- <pillar path> --commit`) finishes an upgrade in one call. It commits only the submodule gitlink and the settings files the upgrade wrote, on a new `chore/crepidoma-<tag>` branch when the pillar is on its default branch. Other staged or changed files stay as they are, Git hooks run, nothing is pushed. It refuses before changing anything when one of those settings files already has other edits. A pillar still pinned to v1.0.0 gets the option by running `crepidoma:upgrade` from a Crepidoma checkout once.

## v1.0.0 - 2027-01-01

- fix(scrub): `scrub:hidden` passes a `.meta` file's own id (still blocked when a source holds it), the repo's own package ids and Unity's `Tests/Editor` and `Tests/Runtime` layout.
- fix(scrub): `scrub:hidden` also reads pushed branch and tag names, checks a tag with `--tag` (`task release` runs it), blocks token forms in every pushed line and message, and no longer passes dotted placeholders, private folders under `/srv` or `/tmp`, `.host` names or a whole `"repo":` line.
- feat(hooks): new `asset-meta` pre-commit hook; `harvest:imports` reports tasks that reach files by `TASKFILE_DIR`; the path guard and project discovery ignore inherited `GIT_*` variables.
- fix(git): deleting a remote branch of a SHA-256 repository no longer fails in the pre-push hook. pre-commit only knows the 40-zero id of SHA-1, so every hook install now adds a step that takes deletion lines out of what pre-commit reads; `pre-push.legacy` still gets all of them. Existing projects: `task setup:upgrade`. A bare `pre-commit install` rewrites the hook without the step; use `task setup:hooks`.
- fix(git): `task git:land` names a remote branch it could not delete, with the reason and the command to repeat it, and exits 3 (merged, branch left) instead of 0.
- fix(setup): `task setup:upgrade` starts an npm install of `claude` on Windows (`claude.cmd`)
  instead of crashing with WinError 2. The upgrade tools resolve programs from absolute `PATH`
  entries only; a missing `claude` prints the commands to run by hand.
- feat(asset): `task asset:unused` lists every asset as `used`, `unproven why=X` or `unused`, with sizes and the biggest folders; it never deletes. A JSON settings file no longer counts as an unsearched binary asset.
- feat(db): `task db:query` and `task db:tables` read a SQLite database through a private copy, with every write refused by SQLite's authorizer.
- feat(perf): `task perf:compare` compares two frame-time recordings, with optional limits per percentile.
- feat(store): `task store:portal:login|read|diff|fill|logout` let the account owner compare and fill their own listing drafts in a browser; off until `[store.portal] enabled = true`, fill needs CONFIRM=yes, leaves saving to the person unless `auto_save = true`, and is denied to agents.
- fix(claude): `claude:budget` no longer stops at a 429 from the usage endpoint: it then asks Claude Code (`claude -p "/usage"`, no model call, no saved session) and names the source. When both fail, `show` prints the last logged reading marked as old and exits 1.
- feat(claude): `task claude:budget:all` adds what contributes to the usage (behaviours, skills, subagents, plugins) for the last day and week, as Claude Code reports it.
- feat(template): `task template:list|apply|diff` write the starters in `templates/starters/`
  (`unity-game`, `unity-package`, `web-react`, `web-static`, `web-fullstack`) into a folder
  without overwriting, and compare a project with its starter.
- feat(csharp): `csharp:unused:check`, `partials`, `graph` and `inspect`: guard a deletion, find scattered partial types, check assembly references, and hold InspectCode findings to a shrinking baseline.
- feat(unity): `unity:log` groups the errors of an editor, batch or player log, home folder and user name masked; `unity:coverage` holds per-assembly coverage against a baseline that only rises; `unity:matrix` compiles or tests with several installed editors on cached copies of the project and its `file:` packages; `--stall S` or `[unity] stall` ends a batch run with no log growth and no processor time (exit 4). A run that is timed out or stalled ends the editor and the processes it started.
- feat(brand): `brand:icons`, `brand:social` and `brand:check` write favicons, app and maskable icons and share images from one source, and check them against a folder's HTML and web manifest.
- feat(lint): opt-in `route-not-lazy` (React Router) and `raw-palette-class` (Tailwind) ast-grep rule sets.
- feat(setup)!: caveman, rtk and graphify are required (ADR-0011). `task setup:required` checks a project and `task setup:required:fix` repairs what it can carry; `setup:tools` requires rtk and graphify, `setup:upgrade` runs the fix and fails while something is missing, a caveman plugin from any marketplace counts, the new `crepidoma-required` pre-commit hook checks committed files, and a SessionStart hook names what is missing.
- feat(store): `task store:checksums`, `store:steam:check`, `store:steam:upload` (preview by default, CONFIRM=yes, never the default branch), `store:unity:check` and `store:release:draft` (draft only, CONFIRM=yes).
- feat(repos): `task repos:list|status|clone|pull|scan` work on many repos across machines from a per-user list that is never written into a repository; pull is fast-forward only and skips dirty or diverged repos by name.
- feat(claude): `task claude:batch` runs one prompt template over many inputs through `claude -p` or another command, with resume, parallel limit, cost cap, call limit, rate-limit retries and JSON-line results.
- feat(fetch): `task fetch:get|many` download politely with robots.txt, per-host delay, cache revalidation, resume, size limit, Retry-After and no private addresses unless allowed.
- feat(rust): `rust:` namespace (`check`, `test`, `clippy`, `fmt`, `fmt:check`, `build`) with counts and failing items; zero tests run fails.
- feat(go): `go:bench` compares benchmark medians with a saved result under a given limit; `go:build` builds one main package for named targets with version data.
- feat(pkg): `pkg:python`, `pkg:npm` and `pkg:check` list package contents and fail on tests, caches, secrets and oversized files; nothing is published.
- feat(docs): `docs:xlsx` reads sheets, headers and cell ranges read-only; `docs:schema` checks JSON and TOML files against a JSON Schema subset.
- feat(test): `js_run.run_js` calls JavaScript functions through node from pytest and skips with a reason when node is missing.
- feat(docker): `docker:up`, `down`, `logs`, `health` and `ps` run a found or given compose stack with bounded receipts and never remove volumes; `docker:image` tags a build only after a given check passes in it, and `docker:image:push` needs `CONFIRM=yes` and a named registry.
- feat(dev): `dev:wait`, `dev:smoke`, `dev:env`, `dev:env:check` and `dev:openapi` wait for a log line or status, check routes, complete a gitignored `.env` without printing values, and report OpenAPI operation drift.
- feat(i18n): `task i18n:check|todo|get|set|rm` check translation packs for equal key sets and placeholders and edit them by key; folder, pattern and base locale come from the files, flags or `[i18n]` in `crepidoma.toml`.
- feat(web): `task web:serve|size|shots|contrast|shrink|webp|test|types|build` serve and size-gate a build, screenshot routes, grade colour contrast, compress images and run package.json scripts with the lockfile's package manager.
- feat(csharp): `csharp:where`, `show`, `room`, `fmt`, `fmt:check`, `build` and `statics` for Unity C# projects. Project choices come from the `[csharp]` table of `crepidoma.toml` or command-line flags.
- feat(image): `image:crop`, `image:sheet`, `image:diff` and `image:colours` for PNG review; Pillow is fetched per run by `uv run` where needed.
- feat(device): `device:` tasks list, screenshot, tap, swipe, type, read the log of and install on an Android device through adb; `device:bundle` installs an .aab through bundletool.
- feat(unity): `unity:` namespace over `tools/unity_*.py`. Find the installed editor, check or wait for an open one without closing it, compile changed assemblies with dotnet and no editor, run compile, tests and editor methods in batch mode, report a results XML, and run only named fixtures or those mirroring changed files. Defaults come from `[unity]` in `crepidoma.toml`.
- feat(claude): `claude:harvest`, `claude:harvest:dupes` and `claude:harvest:imports` find reusable tools across local projects and their sessions; the `harvest-tools` skill runs the whole job on any machine, with audit prompts per technology and a verdict record.

## v0.9.1 - 2026-12-30

- feat(repo): `task repo:link -- PATH [PATH ...]` prints one bare, clickable file URI per path for Windows, WSL, macOS and Linux, and exits 1 when a path is missing. The communication directive cites it for files to open.

## v0.9.0 - 2026-12-29

## v0.8.10 - 2026-12-28

## v0.8.9 - 2026-12-26

## v0.8.8 - 2026-12-26

## v0.8.7 - 2026-12-26

## v0.8.6 - 2026-12-22

## v0.8.5 - 2026-12-20

## v0.8.4 - 2026-12-18

## v0.8.3 - 2026-12-02

- fix(release): `task release` turns the top `## Unreleased` section into the version entry and opens a fresh one, instead of prepending an empty version header.
- fix(git): `git:land` merges when no checks register within `--register-wait` (default 20s); the local gate decides. `--timeout` (default 3600s) bounds pending checks.
- feat(docs): `docs:` shared namespace (`docs:readmes`, `docs:readmes:check`, `docs:purpose`) and `crepidoma-folder-readmes` pre-commit hook bring per-folder READMEs to pillars.
- fix(artifact): treemap on touch shows the tooltip on first tap and zooms on the second.
- feat(artifact): interface words in de, es, fr, it, pt, ja, ko, zh and uk, one file per locale under `tools/artifact_kit/ui/`.

## v0.7.0 to v0.8.2 - 2026-11-18 to 2026-11-30

Entries for these releases were not split per version.

- `artifact:` namespace, `tools/artifact.py` and `tools/artifact_kit/`: build claude.ai artifact pages from a JSON spec, lint any page against the publish contract.
- `artifact-pages` skill.
- fix(quality): long-files ratchet and line-cap hook skip Unity serialized assets; `--exclude GLOB` and `QUALITY_LONG_FILES_EXCLUDE` skip other generated paths.
- fix(lint): shared `ruff.toml` excludes `.worktrees` lane directories, so nested lane checkouts are no longer linted by the parent repo.
- fix(quality): docs gate takes `--exclude GLOB`, fed by `QUALITY_DOCS_EXCLUDE`, to skip embedded third-party Markdown; consumers should drop those baseline entries.

## v0.5.0 to v0.6.5 - 2026-10-27 to 2026-11-07

Entries for these releases were not split per version.

- fix(eslint): shared config gives test files (`**/tests/**`, `*.test.*`, `*.spec.*`, `__tests__`) jest and node globals, so `describe`/`test`/`expect` no longer raise `no-undef`
- fix(ruff): shared config excludes `docs/superpowers` (plan docs carry unformatted snippets)
- fix(gate): `gate_runner` replaces characters the console encoding cannot encode (U+25CF on a Windows cp1250 console) instead of raising UnicodeEncodeError
- fix(security): `review:diff` rejects option-like BASE/HEAD/paths and verifies revisions; `edit:*` and `sdd:*` write only inside the git toplevel, never inside the git directory or `.claude/` (edit also refuses settings, hooks and pre-commit config files); `go:fuzz` passes FUZZTIME through `env:`
- feat(hooks): `pre-bash` refuses, for the main thread and subagents, stdin-reading interpreters (`python -`, heredocs into an interpreter), kill by name or image (`taskkill /IM`, `pkill`, `killall`, `Stop-Process -Name`) and raw `git commit` (use `task git:commit`); `git add -A/./--all` stays refused for subagents
- feat(digest): kind-aware default body (Markdown headings, code definitions, log failures, first and last 5 lines); new `task repo:digest`; the raw-read refusal names it

- feat(folder_readme): `[files]` purposes key on the repo-relative path first (basename fallback); `include` globs merge extra purposes files; `task docs:purpose -- <path> "<text>"` sets a purpose and refreshes READMEs

- fix(semgrep): include patterns match at the repo root and nested (`**/Taskfile.yml` etc.), so consumer runs no longer warn and exit 201
- feat(git): `git:commit` retries once when a hook only reformatted files, lists staged long files first and prints failed hook lines, commit id and push status; new `git:stage -- <path>...` stages exactly the given paths (subagent-safe in a shared checkout)
- feat(ci): `ci:failures -- <pr-number|run-id>` prints deduplicated failing test names, file:line and error lines of the latest failed run (at most 40)
- feat(quality): `quality:long-files:staged` lists staged files over the line cap

- feat(tasks): `edit` (`replace`, `insert-after`), `sdd` (`progress`, `defer`), `review` (`diff`, `relay`) and `code` (`refs`) namespaces and `repo:read`, replacing hand-written edit, ledger, review-relay and grep commands
- feat(go): `go` task namespace (check, fmt, fuzz, race) and pre-commit hooks `go-check` and `go-fmt`
- fix(lint): pre-commit eslint hook uses `npx --no-install` so `--config` is honoured; shared eslint config defines browser globals for web/static/public/`*.browser.js` and node globals for `*.mjs`/scripts
- fix(lint): complete browser and node globals; scope `.mjs` (browser dirs get browser globals) and `.cjs` (commonjs); add `CSS`; ignore `.venv`, `venv`, `.tox` and `.crepidoma`
- fix(quality): parse jscpd 5 JSON report and skip vendored .crepidoma and .worktrees lanes in bandit; consumer bandit baselines may drop and should be ratcheted down
- fix(settings): deny allowlist escape flags for task, pre-commit, git commit and git diff/log/show
- fix(settings): deny abbreviated `--no-v*` and `--ext*` flags (git rejects `--no-i`/`--no-in`/`--no-ind` for diff) and pin the `levia-labs` marketplace ref to a release tag; `release.py` now bumps that ref
- fix(settings): drop the `git commit *` allow so combined short flags (`-an`, `-nm`) cannot skip hooks; commit through `task git:commit` or approve the prompt. Consumers resync `.claude/settings.json` (see docs/migration.md)

## v0.4.3 - 2026-10-26

## v0.4.2 - 2026-10-22

## v0.4.1 - 2026-10-21

## v0.4.0 - 2026-10-21

## v0.3.2 - 2026-10-21

## v0.3.1 - 2026-10-21

## v0.3.0 - 2026-10-21

## v0.2.0 - 2026-10-21

## v0.1.1 - 2026-10-20

## v0.1.0 - 2026-10-20
