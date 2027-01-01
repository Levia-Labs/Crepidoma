# Route not lazy

- Opt-in rule set for React Router: a leaf route whose component is imported statically, although the router
  can load it on demand. Enable it as `route-not-lazy` in `LINT_SG_SETS`; see [the parent README](../README.md).
- Checked: `element` and `Component` of a childless `<Route>` or of a route object with `path` or `index`,
  including `Namespace.Name` from `import * as Namespace`. Not checked:
  layouts (a route with children), components wrapped inside another element, and package imports.
- Files: `.tsx`, `.jsx`, `.ts` and `.js`. Left out by the rule's `ignores`: `*.test.*`, `*.spec.*`,
  `*.stories.*`, `*.story.*` and `__tests__` folders.
- TypeScript sources (`.ts`) are parsed as TypeScript and checked by `route-not-lazy-ts`, with its own util `local-module-ts`.
  A project that replaces the setting defines both; a suppression in a `.ts` file names `route-not-lazy-ts`.

## Settings

| Setting        | How                                                                                   |
| -------------- | ------------------------------------------------------------------------------------- |
| Route folders  | `LINT_SG_SET_PATHS`, or `LINT_SG_SET_ARGS="--globs '!**/<folder>/**'"` to leave out   |
| Path aliases   | Own `sgconfig.yml` with these `rules` and a `utilDirs` folder defining `local-module` |
| One eager page | `// ast-grep-ignore: route-not-lazy` on the line above                                |

`local-module` matches the text of an import source, quotes included. The default in
[`utils/`](utils/README.md) accepts relative paths and imports starting with `@` plus a slash, `~`, `#`
or `src` plus a slash.

## Contents

<!-- contents:start -->

- [`rules/`](rules/README.md) - The route rule.
- [`tests/`](tests/README.md) - Route snippets the rule must pass or report.
- [`utils/`](utils/README.md) - Setting a project replaces: its own code imports.
- [`sgconfig.yml`](sgconfig.yml) - ast-grep project config.

<!-- contents:end -->
