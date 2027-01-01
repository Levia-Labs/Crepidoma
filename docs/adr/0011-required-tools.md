# 0011. caveman, rtk and graphify are required

## Status

Accepted, 2027-01-01.

## Context

The settings template enabled caveman, `setup:tools` listed rtk and graphify as optional, and
nothing checked any of the three. A project could run for weeks without terse replies, filtered
command output or a code graph, and nobody saw it: the only symptom was the token bill.

## Decision

1. Every project that uses Crepidoma uses caveman (Claude plugin), rtk (command output filter)
   and graphify (code graph).
2. `task setup:required` checks per project; without a folder argument the project is the git top
   folder, and outside a repository nothing is checked or written:
   1. caveman: `.claude/settings.json` enables a caveman plugin from any marketplace (a vendored
      one counts and is named), `settings.local.json` does not switch it off, and Claude's
      installed plugin list has it (`task claude:skills:setup` installs what is enabled).
   2. rtk: on PATH, `.rtk/filters.toml` parses, and rtk's Claude hook (`rtk hook claude`) is in the
      user or project settings.
   3. graphify: on PATH, the `graph` namespace is included, and `graphify-out/` holds an index
      whose `graph.json` or `manifest.json` is not older than the last commit that touched code.
3. `task setup:required:fix` enables the template's caveman only when none is enabled, never
   merges into an existing `caveman` marketplace entry, copies the filters template when the file
   is absent and builds the AST index. It installs nothing, edits no user-level file and no
   Taskfile, writes nothing outside the project, and refuses to override a plugin set to false.
   A plugin table that is no object is an error and nothing is written.
4. `setup:tools` requires rtk and graphify; `setup:upgrade` runs the fix and fails while something
   stays missing; the `crepidoma-required` pre-commit hook and `--ci` read committed settings and
   files only, and say so; a SessionStart hook prints one line when something is missing and
   never blocks.

## Consequences

1. Buys: a missing tool is reported at session start, commit and upgrade, with its repair.
2. Costs: each developer machine needs two programs and one user-level hook. `setup:upgrade` and
   the commit hook now fail in projects that passed before, including ones that switched caveman
   off. The caveman version and marketplace are the project's choice and are not checked.
3. A commit that touches code makes the index stale until the next `graph:update`; the session
   line says so.
4. A new pre-commit hook: a project gets it with the release that ships it.
