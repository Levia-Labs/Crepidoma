---
name: harvest-tools
description: Use when asked to collect reusable tools from other projects and their Claude sessions into Crepidoma, on any machine - finds project-owned tasks, ranks them by real session use, audits them per technology, plans with the user, then ports the approved ones.
---

# Harvest tools

Run from a Crepidoma checkout. Arguments name projects or a technology; none means every project with sessions on this machine. The main thread orchestrates; `auditor` and `implementer` agents (Sonnet) do the reading and porting, at most 6 at once.

Source projects are read-only throughout. Crepidoma is public and most sources are private: project names, product names, paths and ids stay out of every file, commit and PR.

1. **Check.** `task claude:budget:check`; stop at the ceiling. `git fetch` and start from the current `origin/main`.
2. **Harvest.** `task claude:harvest` (add `-- --project PATH` for a project without sessions here). Keep the printed report folder; never commit it.
3. **Compare.** `task claude:harvest:dupes -- PROJECT PROJECT...` for projects sharing a technology. A tool copied into two projects has already proved its reuse.
4. **Audit.** One `auditor` per technology present, from [`prompts.md`](prompts.md), all in one message. Skip capabilities already listed in [`verdicts.md`](verdicts.md), unless this machine has a better version or a skip reason no longer holds.
5. **Merge.** One ranked list: capability, best base, coupling to remove, size, verdict. Use counts rank; missing counts mean unknown, not unused. Judge portability with `task claude:harvest:imports -- FILE...`, not from names.
6. **Plan.** Show the list and a plan in waves, one namespace per PR. Ask only what changes the work: third-party packages, what may become public, whether sources migrate afterwards. Wait for approval.
7. **Scrub list.** `task scrub:denylist` covers one folder of repos. Check that `.scrub-denylist` names every source project plus its code prefixes and namespaces; add the missing ones by hand before any port.
8. **Port.** One worktree and branch per namespace from `origin/main`; copy `.scrub-denylist` into each. One `implementer` per worktree with the port rules from [`prompts.md`](prompts.md).
9. **Review.** For each lane: `task scrub:hidden -- --source PROJECT...` against every source project, `task validate`, then a `diff-reviewer`. A literal shared with a source blocks the PR until it is a parameter or has a written reason. Add the outcome to `verdicts.md` in the same PR.
10. **Ship.** `task git:commit`, then one PR per namespace listing what it adds, without naming private sources. Merging and releasing stay with the user.
11. **Report.** PR links, what was left out and why, and what needs a check by hand.
