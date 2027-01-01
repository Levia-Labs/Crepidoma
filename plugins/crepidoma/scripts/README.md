# Scripts

- Stdlib tools behind hooks and task namespaces; contract in docs/contributing-tools.md.

## Contents

<!-- contents:start -->

- [`claude/`](claude/README.md) - Folder.
- [`lint/`](lint/README.md) - Folder.
- [`agent_pool.py`](agent_pool.py) - Subagent pool: list finished agents of the current session and steer dispatch to reuse them.
- [`allow_tasks.py`](allow_tasks.py) - Keep .claude/settings.json permissions consistent with the Taskfile interface.
- [`api_agent.py`](api_agent.py) - Run one plugin agent on API credits through the Claude Agent SDK.
- [`api_balance.py`](api_balance.py) - Estimate the API credit left this billing cycle.
- [`attribution.py`](attribution.py) - Flag AI attribution (Claude co-author trailers, "Generated with Claude Code") in commit messages.
- [`budget.py`](budget.py) - Claude usage windows against a ceiling: show, gate, wait.
- [`budget_all.py`](budget_all.py) - `budget.py all`: the windows, then what Claude Code says contributes to them.
- [`budget_auth.py`](budget_auth.py) - OAuth token for budget.py: the Claude credentials file, or the macOS login Keychain.
- [`budget_chart.py`](budget_chart.py) - Burnout table for budget.py: logged usage per day, then a forecast up to the window's reset.
- [`budget_claude.py`](budget_claude.py) - Ask Claude Code itself for `/usage`: a local command, no model call and no cost.
- [`budget_log.py`](budget_log.py) - Reading log for budget.py: one JSON line per usage window and run, shared by every project.
- [`budget_old.py`](budget_old.py) - The last logged reading, shown as old when neither source can be read.
- [`budget_rows.py`](budget_rows.py) - The rows budget.py judges: one per window a usage reading reports.
- [`budget_source.py`](budget_source.py) - Where budget.py reads the windows: the usage endpoint, else Claude Code itself.
- [`budget_tree.py`](budget_tree.py) - Run a command, and on timeout end the whole process tree it started, and nothing else.
- [`budget_usage.py`](budget_usage.py) - The text of Claude Code's `/usage`: the windows, then what contributes to them.
- [`budget_view.py`](budget_view.py) - Rendering for budget.py: spans, labels, pacing and the usage table.
- [`budget_zone.py`](budget_zone.py) - Reset times as Claude Code prints them: "Jan 6, 6am (Europe/Paris)", with no year.
- [`ci_runs.py`](ci_runs.py) - Watch a CI run and read its failing-job errors, for this or another GitHub repo.
- [`digest.py`](digest.py) - Qualify long text before it reaches the main thread (stdlib only).
- [`digest_kinds.py`](digest_kinds.py) - Kind-aware digest bodies: Markdown headings, code definitions, log failures, head and tail.
- [`docs_gate.py`](docs_gate.py) - Docs consistency gate: broken links and README file lists, with a ratchet baseline.
- [`gate_runner.py`](gate_runner.py) - Run gates quietly: one line per task, failure excerpt only on failure.
- [`git_after_merge.py`](git_after_merge.py) - Reset a repo to its default branch after a PR merge and print one receipt line.
- [`history.py`](history.py) - Find repeated ad-hoc work in Claude Code history that should become a tool (stdlib only).
- [`hook_fixup.py`](hook_fixup.py) - Repair the git hooks that `pre-commit install` wrote. Run after every install; idempotent.
- [`hook_shebang.py`](hook_shebang.py) - Rewrite `#!/bin/sh` to `#!/usr/bin/env sh` in .git/hooks/*.legacy.
- [`hooks.py`](hooks.py) - Claude Code hooks: quality gates at the end of a turn and the agent dispatch policy.
- [`hooks_bash.py`](hooks_bash.py) - The git guard: refuses a subagent's push, working-tree discard or sweeping stage.
- [`hooks_bash_guards.py`](hooks_bash_guards.py) - Bash guards for every caller: stdin-reading interpreters, kill-by-name, raw commit.
- [`hooks_budget.py`](hooks_budget.py) - The usage allowance: a cached reading and the refusal when a window is at the ceiling.
- [`hooks_common.py`](hooks_common.py) - Shared by every hook module: the project root, hook state, the payload and a refusal.
- [`hooks_green.py`](hooks_green.py) - The green-tree record: the Stop gate skips a tree that already passed.
- [`hooks_line_cap.py`](hooks_line_cap.py) - The 300-line source cap, enforced at edit time: PreToolUse refuses, PostToolUse warns.
- [`hooks_pre_tool.py`](hooks_pre_tool.py) - Agent dispatch policy and the lane ledger: PreToolUse, SubagentStart, SubagentStop.
- [`hooks_required.py`](hooks_required.py) - SessionStart hook: one line naming what the required tools lack, nothing when all is fine.
- [`hooks_stop.py`](hooks_stop.py) - Quality gates: PostToolUse marks a gate dirty, Stop runs the dirty gates' tasks.
- [`inject_directives.py`](inject_directives.py) - SessionStart and SubagentStart hook: emit Crepidoma directives as additional context.
- [`lanes.py`](lanes.py) - List and reset subagent lanes, and write a save-state note for a later session.
- [`mine.py`](mine.py) - Mine every Claude Code project folder in one call (stdlib only).
- [`program_path.py`](program_path.py) - Find a program on PATH: absolute entries only, never the folder the caller stands in.
- [`raw_read_guard.py`](raw_read_guard.py) - PreToolUse hook: keep raw file content out of the main Claude thread (stdlib only).
- [`repo_nav.py`](repo_nav.py) - Locate code without reading whole files: outline, section, tasks, diff.
- [`required_tools.py`](required_tools.py) - What a project lacks of the three tools Crepidoma requires: caveman, rtk and graphify (stdlib).
- [`rtk_route.py`](rtk_route.py) - PreToolUse hook: route a command through `rtk` when a project filter matches it (stdlib only).
- [`spend.py`](spend.py) - Audit where Claude Code session transcripts spent tokens and money (stdlib only).
- [`spend_parse.py`](spend_parse.py) - Transcript parsing for spend.py (stdlib only): tool calls, result sizes, usage per run.
- [`spend_startup.py`](spend_startup.py) - `spend.py startup`: per-subagent startup cost (stdlib only). Not a command by itself.
- [`taskfile_lint.py`](taskfile_lint.py) - Lint Taskfiles against the taskfile-shell directive without a YAML library.
- [`todo.py`](todo.py) - List, show, add, update and drop entries of a repo-root TODO.md.
- [`usage_rate.py`](usage_rate.py) - Project allowance burn rate from recorded usage samples.

<!-- contents:end -->
