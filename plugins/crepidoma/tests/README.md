# Tests

- Pytest suite for the plugin scripts and manifests.

## Contents

<!-- contents:start -->

- [`budget_samples.py`](budget_samples.py) - Invented `/usage` reports and a fake `claude` runner for the budget tests.
- [`hook_repo.py`](hook_repo.py) - Throwaway repo with a bare remote and a really installed pre-push hook, for the hook tests.
- [`hooks_patch.py`](hooks_patch.py) - Patch a hooks name where the split hooks_* modules read it.
- [`test_agent_pool.py`](test_agent_pool.py) - Tests for `agent_pool`.
- [`test_agents.py`](test_agents.py) - Tests for `agents`.
- [`test_allow_tasks.py`](test_allow_tasks.py) - Tests for `allow_tasks`.
- [`test_api_agent.py`](test_api_agent.py) - Tests for `api_agent`.
- [`test_api_balance.py`](test_api_balance.py) - Tests for `api_balance`.
- [`test_attribution.py`](test_attribution.py) - Tests for `attribution`.
- [`test_bash_guards.py`](test_bash_guards.py) - Tests for `bash_guards`.
- [`test_bash_guards_attribution.py`](test_bash_guards_attribution.py) - Tests for `bash_guards_attribution`.
- [`test_budget.py`](test_budget.py) - Tests for `budget`.
- [`test_budget_all.py`](test_budget_all.py) - Tests for `budget_all`.
- [`test_budget_chart.py`](test_budget_chart.py) - Tests for `budget_chart`.
- [`test_budget_claude.py`](test_budget_claude.py) - Tests for `budget_claude`.
- [`test_budget_incomplete.py`](test_budget_incomplete.py) - A reading that may be missing a limit never passes for spare allowance.
- [`test_budget_offline.py`](test_budget_offline.py) - With the guard variable set: no usage request, no credentials read, here or in a child.
- [`test_budget_pace.py`](test_budget_pace.py) - Tests for `budget_pace`.
- [`test_budget_tree.py`](test_budget_tree.py) - A timed out claude leaves nothing of what it started behind, and nothing else is touched.
- [`test_budget_usage.py`](test_budget_usage.py) - Tests for `budget_usage`.
- [`test_budget_zone.py`](test_budget_zone.py) - Tests for `budget_zone`.
- [`test_ci_runs.py`](test_ci_runs.py) - Tests for `ci_runs`.
- [`test_claude_agents.py`](test_claude_agents.py) - Tests for `claude_agents`.
- [`test_claude_plugins.py`](test_claude_plugins.py) - Tests for `claude_plugins`.
- [`test_claude_vendor_plugins.py`](test_claude_vendor_plugins.py) - Tests for `claude_vendor_plugins`.
- [`test_digest.py`](test_digest.py) - Tests for `digest`.
- [`test_docs_gate.py`](test_docs_gate.py) - Tests for `docs_gate`.
- [`test_embedded_shell.py`](test_embedded_shell.py) - Tests for `embedded_shell`.
- [`test_gate_runner.py`](test_gate_runner.py) - Tests for `gate_runner`.
- [`test_git_after_merge.py`](test_git_after_merge.py) - Tests for `git_after_merge`.
- [`test_history.py`](test_history.py) - Tests for `history`.
- [`test_hook_fixup.py`](test_hook_fixup.py) - Pushes through the installed pre-push hook, in SHA-1 and SHA-256 repositories.
- [`test_hook_fixup_stdin.py`](test_hook_fixup_stdin.py) - What pre-commit receives from the patched hook: its stdin, arguments and exit code.
- [`test_hook_shebang.py`](test_hook_shebang.py) - Tests for `hook_shebang`.
- [`test_hooks_json.py`](test_hooks_json.py) - Tests for `hooks_json`.
- [`test_hooks_opt_in.py`](test_hooks_opt_in.py) - Opt-in: the plugin's hooks stay inert in a project that did not enable it.
- [`test_hooks_plain_module.py`](test_hooks_plain_module.py) - hooks.py is a plain module: patching a name there does not reach the split hooks_* parts.
- [`test_hooks_py.py`](test_hooks_py.py) - hooks.py: gates, the agent dispatch policy, the git guard and the CLI contract.
- [`test_hooks_required.py`](test_hooks_required.py) - Tests for `hooks_required`.
- [`test_hooks_running_idle.py`](test_hooks_running_idle.py) - TaskStop never writes `finished` for an agent; an idle transcript frees its slot.
- [`test_hooks_stop_background.py`](test_hooks_stop_background.py) - Stop never waits: a busy editor defers the gate, the graph refreshes detached.
- [`test_hooks_stop_gate.py`](test_hooks_stop_gate.py) - CREPIDOMA_STOP_GATE=off switches the plugin Stop gate off; any other value keeps it.
- [`test_hooks_stop_quick.py`](test_hooks_stop_quick.py) - Stop skips a tree that already passed, runs the quick gate and falls back to the full one.
- [`test_inject_directives.py`](test_inject_directives.py) - Tests for `inject_directives`.
- [`test_lanes.py`](test_lanes.py) - Tests for `lanes`.
- [`test_line_cap.py`](test_line_cap.py) - Tests for `line_cap`.
- [`test_program_path.py`](test_program_path.py) - Tests for `program_path`.
- [`test_push_guard.py`](test_push_guard.py) - Pushing is main-thread only: settings no longer deny it, so the subagent Bash hook must.
- [`test_raw_read_guard.py`](test_raw_read_guard.py) - Tests for `raw_read_guard`.
- [`test_repo_nav.py`](test_repo_nav.py) - Tests for `repo_nav`.
- [`test_rtk_route.py`](test_rtk_route.py) - Tests for `rtk_route`.
- [`test_shipped_directives.py`](test_shipped_directives.py) - Tests for `shipped_directives`.
- [`test_skills.py`](test_skills.py) - Tests for `skills`.
- [`test_spend.py`](test_spend.py) - Tests for `spend`.
- [`test_spend_calls.py`](test_spend_calls.py) - Tests for `spend_calls`.
- [`test_spend_startup.py`](test_spend_startup.py) - Tests for `spend_startup`.
- [`test_taskfile_lint.py`](test_taskfile_lint.py) - Tests for `taskfile_lint`.
- [`test_todo.py`](test_todo.py) - Tests for todo.py: list, show, add, set and drop over a TODO.md in tmp_path.
- [`test_usage_rate.py`](test_usage_rate.py) - Tests for `usage_rate`.

<!-- contents:end -->
