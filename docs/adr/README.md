# Architecture decision records

Process decisions shared by every pillar project. Product decisions stay in each pillar.
New records copy [template.md](template.md) and take the next number.

| ADR                                                                            | Title                                                                 | Status   |
| ------------------------------------------------------------------------------ | --------------------------------------------------------------------- | -------- |
| [0001-tool-first-loop.md](0001-tool-first-loop.md)                             | The model calls tools; tools return only what the next decision needs | Accepted |
| [0002-two-tier-local-gates.md](0002-two-tier-local-gates.md)                   | Local quality gates run in two tiers                                  | Accepted |
| [0003-uv-python-tooling.md](0003-uv-python-tooling.md)                         | Python dependencies and dev tools are locked with uv                  | Accepted |
| [0004-taskfile-as-the-interface.md](0004-taskfile-as-the-interface.md)         | Taskfile as the interface                                             | Accepted |
| [0005-ratcheting-baselines.md](0005-ratcheting-baselines.md)                   | Ratcheting baselines                                                  | Accepted |
| [0006-testing-strategy.md](0006-testing-strategy.md)                           | Testing strategy                                                      | Accepted |
| [0007-crepidoma-as-foundation.md](0007-crepidoma-as-foundation.md)             | Crepidoma as the foundation for pillar projects                       | Accepted |
| [0008-security-scans-stay-local.md](0008-security-scans-stay-local.md)         | Security scans stay local                                             | Accepted |
| [0009-model-tiers-shell-and-harness.md](0009-model-tiers-shell-and-harness.md) | Model tiers, shell policy and subagent harness                        | Accepted |
| [0010-vendor-selected-files.md](0010-vendor-selected-files.md)                 | Vendor selected third-party files, do not enable whole marketplaces   | Accepted |
| [0011-required-tools.md](0011-required-tools.md)                               | caveman, rtk and graphify are required                                | Accepted |
