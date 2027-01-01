# Ast grep

- Structural lint rules run by ast-grep.

## Unity and C# rule sets

Two sets, both off by default. A repo that does not name them gets the shared rules only.

| Set        | Holds                                                                            |
| ---------- | -------------------------------------------------------------------------------- |
| cs-hazards | Runtime and platform crashes, CoreCLR breaks, culture, static state              |
| cs-policy  | Bans on lookups by name or scene scan, catch-all, frame-loop LINQ, RNG and style |

Opt in with one of these, where `<crepidoma>` is wherever the repo mounts Crepidoma:

1. Taskfile: set `LINT_SG_SETS` on the include. `task lint:sg`, `lint:sg:file` and `lint:sg:test` then run
   the named sets too. `LINT_SG_SET_PATHS` (default the current directory) names what the sets scan, for
   example past vendored asset folders; quote a path that holds a space. `LINT_SG_SET_ARGS` adds scan
   flags, for example `--globs '!**/Tests/**'` to leave test folders out.

   ```yaml
   includes:
     lint:
       taskfile: <crepidoma>/taskfiles/lint
       vars: { LINT_SG_SETS: "cs-hazards cs-policy", LINT_SG_SET_PATHS: "'<project>/Assets'" }
   ```

2. pre-commit: one hook per set, beside the shared `ast-grep` hook.

   ```yaml
   - id: ast-grep
     name: ast-grep scan (cs-hazards)
     entry: ast-grep scan --config <crepidoma>/configs/ast-grep/cs-hazards/sgconfig.yml --off=unused-suppression
     language: python
     additional_dependencies: [ast-grep-cli==0.51.0]
     types: [c#]
   ```

3. Own `sgconfig.yml`: add `<crepidoma>/configs/ast-grep/cs-hazards/rules` to `ruleDirs`.

No rule names a project layout. Rules about player builds skip `Editor` folders, which Unity treats as special, at any
depth; test code is matched like any other, so scope it out with the paths or flags above.

Errors fail the gate; warnings and hints only list. The static-state, culture and inactive-children
rules report many hits on an existing codebase, so adopt them as a listing first.

Suppress one line with `// ast-grep-ignore: <rule-id>` on the line above. Each set is scanned on its own,
so `unused-suppression` is off for the set scans, and for a `.cs`, `.ts`, `.tsx`, `.js` or `.jsx` file in
`lint:sg:file`.

## React rule sets

Two more sets, off by default, enabled the same way through `LINT_SG_SETS`. They read `.tsx`, `.jsx`, `.ts` and
`.js`.

| Set               | Holds                                                        |
| ----------------- | ------------------------------------------------------------ |
| route-not-lazy    | React Router leaf routes whose component is imported eagerly |
| raw-palette-class | Tailwind default palette, black, white and hex classes       |

Each set has one rule for `.tsx`, `.jsx` and `.js` and a `-ts` rule for `.ts`, which is parsed as TypeScript;
suppressions and `--off` name the rule of the file's kind.

Each has a setting a project replaces (`local-module`, `palette-exempt`, each with its `-ts` twin): point your own `sgconfig.yml` at the
set's `rules` in `ruleDirs`, add a `utilDirs` folder with your util, and add the set's `languageGlobs`.

Both rules leave out test, spec and story files and `__tests__` folders through their own `ignores` patterns.

## Contents

<!-- contents:start -->

- [`cs-hazards/`](cs-hazards/README.md) - Opt-in Unity and C# hazard rule set.
- [`cs-policy/`](cs-policy/README.md) - Opt-in Unity and C# policy rule set.
- [`raw-palette-class/`](raw-palette-class/README.md) - Opt-in Tailwind rule set for raw palette classes.
- [`route-not-lazy/`](route-not-lazy/README.md) - Opt-in React Router rule set for eagerly imported route components.
- [`rules/`](rules/README.md) - Shared ast-grep rule definitions.

<!-- contents:end -->
