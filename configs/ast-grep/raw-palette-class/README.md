# Raw palette class

- Opt-in rule set for Tailwind projects with design tokens: a default palette class (`bg-<colour>-<step>`),
  `white`, `black` or an arbitrary hex value in any string. Enable it as `raw-palette-class` in `LINT_SG_SETS`;
  see [the parent README](../README.md).
- The rule knows no project token name: anything outside Tailwind's default palette passes.
- Files: `.tsx`, `.jsx`, `.ts` and `.js`. Left out by the rule's `ignores`: `*.test.*`, `*.spec.*`,
  `*.stories.*`, `*.story.*` and `__tests__` folders.
- TypeScript sources (`.ts`) are parsed as TypeScript and checked by `raw-palette-class-ts`, with its own util `palette-exempt-ts`.
  A project that replaces the setting defines both; a suppression in a `.ts` file names `raw-palette-class-ts`.

## Settings

| Setting         | How                                                                                     |
| --------------- | --------------------------------------------------------------------------------------- |
| Folders         | `LINT_SG_SET_PATHS`, or `LINT_SG_SET_ARGS="--globs '!**/<folder>/**'"` to leave out     |
| Allowed classes | Own `sgconfig.yml` with these `rules` and a `utilDirs` folder defining `palette-exempt` |
| One raw colour  | `// ast-grep-ignore: raw-palette-class` on the line above                               |

`palette-exempt` matches a whole string, so one exempt class also exempts its neighbours. Example that allows
black overlays:

```yaml
id: palette-exempt
language: tsx
rule:
  regex: bg-black/
```

## Contents

<!-- contents:start -->

- [`rules/`](rules/README.md) - The palette class rule.
- [`tests/`](tests/README.md) - Class snippets the rule must pass or report.
- [`utils/`](utils/README.md) - Setting a project replaces: its allowed classes.
- [`sgconfig.yml`](sgconfig.yml) - ast-grep project config.

<!-- contents:end -->
