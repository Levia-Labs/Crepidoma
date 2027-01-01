# Prompts

Replace `<...>`. `<reports>` is the folder printed by `task claude:harvest`.

## Audit prompt

> Question: to start another `<technology>` project tomorrow, which development tools from `<project paths>` are vital and project-agnostic, so the foundation repo `<crepidoma path>` (public; Taskfile namespaces in `taskfiles/`, scripts in `tools/`, configs, templates) should ship them?
> Scope, read-only: `<folders and task namespaces>`. Look for: `<focus list>`.
> Inputs, grep these instead of running `task --list`: `<reports>/own-<name>.txt` (uses, name, description, Taskfile, then optional `in <subfolder>` and `also in Crepidoma` marks), `<reports>/shared.txt`, and the verdict record beside these prompts for decisions already made.
> Keep commands short-running and run independent searches in parallel. Run no build, upload, publish, bake, paid call or migration; print no credentials, ids or personal data.
> For each candidate one line: capability; source files with line counts; better base when several projects have it, and why; coupling to remove; third-party packages; tests yes/no; use count; effort S/M/L; verdict adopt/merge/skip. Check imports before calling a script standalone. Rank by reuse value, capabilities present in several projects first. At most 15 lines, no file contents, nothing edited.

## Focus lists

1. **Unity runner**: editor discovery, batch compile, run one or changed tests, result verdicts, editor detection and waiting, stall watchdog, log parsing, coverage ratchet.
2. **C# quality**: symbol lookup, member display, formatting, headless compile, ast-grep rules, static state with domain reload off, `.meta` and GUID checks, assembly graph, partial-class guards.
3. **Unity editor code** (`*.cs` under `Editor`): player build entry, test entry, commands in an open editor, shader check, profiler dump, missing references, import presets, Addressables. Check `using` lines and referenced types.
4. **Game build and store**: build targets, progress, version stamps, signing, depot upload, packaging, checksums, device capture, mod install.
5. **Game assets and performance**: shader usage, texture and audio audits, reference search, frame-time compare, image diff, player logs, save databases. World, level and art generation is content: one combined skip line.
6. **Website**: translation packs, screenshots, static serve, size gate, contrast, icons, image compression, build plugins, lint rules.
7. **Full-stack**: environment setup, containers up/wait/logs, smoke tests, API schema, migrations, image release, project starters.
8. **Native, Go, Rust, packages**: cross-build, release artifacts, benchmarks, fuzzing, package layout and publishing.
9. **Data and small apps**: resumable fetch, dataset and schema checks, batch model calls with a cost cap, static page builds, document builds.

## Port rules for implementers

1. Work only in the named worktree; source projects are read-only. Follow `docs/contributing-tools.md`.
2. No hidden data, above every other rule. No project, product, company, scene or class names, absolute paths, ids, GUIDs, bundle names, hosts, brand values, locale lists or tuned thresholds in code, defaults, help, comments, tests or docs. Each becomes a required argument or a `crepidoma.toml` key; a missing one exits 2 and names the argument and key. Credentials come only from the environment and are never printed. Fixtures use visibly fake values.
3. Scripts go to `tools/<namespace>_<name>.py`, tests to `tests/`, tasks to `taskfiles/<namespace>/`. Register a new namespace in `Taskfile.yml`, `templates/Taskfile.includes.yml`, `README.md` and `taskfiles/README.md`.
4. Port behaviour, not text: start from the better base, fold in what the other copy does better, turn constants into arguments or a `[<namespace>]` table in the consumer's `crepidoma.toml`.
5. No hardcoded paths or folder structures. Find the project root from an argument, then `crepidoma.toml`, then the vendor marker file in tracked files; several matches exit 2. Only names the vendor fixes are allowed, relative to that root and defined once. Installs come from argument, environment variable, PATH, then documented per-OS defaults. Tests cover a root layout, a nested layout with other folder names, and a path with a space.
6. Test first, on small invented fixtures. Parsers get a property-style test.
7. Anything that uploads, publishes or deletes needs `CONFIRM=yes` and is never run by an agent.
8. Run own tests while working and `task validate` once at the end. Do not commit. Receipt of at most 12 lines: tasks, files, test result, gate result, `inputs:` (every value turned into a parameter), `hidden data:` (none, or file:line), `paths:` (how each root is found), what was left out and why.
