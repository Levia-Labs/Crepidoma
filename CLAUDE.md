# Crepidoma

Foundation repo for Levia Labs pillars: plugin, task namespaces, configs, templates, ADRs.

- Public on GitHub: never commit local paths, emails, tokens or private repo names.
- Stack: Python 3.12+ stdlib, uv, pytest, Task, pre-commit.
- Every folder keeps a README (`task docs:readmes`).
- Ship through a PR, squash-merged; `main` is the only long-lived branch.
- Release: `task release -- X.Y.Z`. Upgrade a pillar in one call: `task setup:upgrade` inside it, or `task crepidoma:upgrade -- <pillar path>` from here (submodule tag, model pins, git hooks, marketplace, plugin); `--commit` also commits those paths on `chore/crepidoma-<tag>`, unpushed.
- `task validate` runs everything CI runs.
