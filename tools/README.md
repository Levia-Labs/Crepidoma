# Tools

- Repo tools: scrub, ratchet, drift, denylist, release, pin, folder READMEs.
- Folder README purposes: `[files]` keys in the purposes TOML may be repo-relative paths (forward slashes on every OS) with the basename as fallback; `include = ["docs/folder-purposes.d/*.toml"]` merges more files (duplicate keys are an error); `task docs:purpose -- <path> "<text>" [--replace]` sets one and refreshes the READMEs.

## Contents

<!-- contents:start -->

- [`artifact_kit/`](artifact_kit/README.md) - Stylesheet and scripts the artifact builder inlines into a page.
- [`artifact.py`](artifact.py) - Build self-contained claude.ai artifact pages from a JSON spec.
- [`artifact_budget.py`](artifact_budget.py) - Text budget of an artifact page: warnings when prose outweighs the widgets.
- [`artifact_check.py`](artifact_check.py) - Lint claude.ai artifact HTML pages against the publish rules.
- [`artifact_check_css.py`](artifact_check_css.py) - CSS-side rules of artifact_check: stylesheet parsing, theme tokens and literal colours.
- [`artifact_examples.py`](artifact_examples.py) - Small working example specs, one per kind, for `artifact.py new`.
- [`artifact_shapes.py`](artifact_shapes.py) - Field shapes of each artifact section type, and the whole-graph checks.
- [`artifact_shot.py`](artifact_shot.py) - Screenshot an artifact page with a headless browser, in a forced colour theme.
- [`artifact_spec.py`](artifact_spec.py) - Validation of an artifact page spec; see artifact_kit/SPEC.md for the schema.
- [`artifact_widgets.py`](artifact_widgets.py) - Shapes and cross-checks of the correlation widgets: layers, pivot, treemap, sankey, heatmap.
- [`bump_pillars.py`](bump_pillars.py) - Bump the Crepidoma submodule of several pillars to a release tag, one PR each.
- [`code_refs.py`](code_refs.py) - List references to a symbol in tracked source files.
- [`denylist.py`](denylist.py) - Write the scrub denylist: names of private or remote-less repos under a pillars directory.
- [`drift_check.py`](drift_check.py) - Compare a pillar checkout with Crepidoma-owned files.
- [`drift_map.toml`](drift_map.toml) - Crepidoma files and where pillars kept copies.
- [`edit_file.py`](edit_file.py) - Exact text replacement and insertion in one file, with a one-line receipt.
- [`file_link.py`](file_link.py) - Print a clickable file link for each path, in the form the running OS opens.
- [`folder_readme.py`](folder_readme.py) - Keep a README.md in every tracked folder with a generated contents list.
- [`i18n_files.py`](i18n_files.py) - Find translation packs in a repo, load them against the base shape and write them back.
- [`i18n_icu.py`](i18n_icu.py) - Read the brace arguments of a message, including ICU MessageFormat branches.
- [`i18n_keys.py`](i18n_keys.py) - Pure operations on translation packs: dotted keys, placeholder signatures and comparisons.
- [`i18n_packs.py`](i18n_packs.py) - Check and edit translation packs by key, without reading a pack whole.
- [`i18n_plurals.py`](i18n_plurals.py) - Plural forms per language: suffix keys (`name_one`) and ICU plural and select branches.
- [`i18n_text.py`](i18n_text.py) - Edit one key of a JSON object inside its own text, leaving every other byte as it was.
- [`jscpd_pct.py`](jscpd_pct.py) - Print the total duplicated-lines percent from a jscpd JSON report.
- [`model_pins.py`](model_pins.py) - Check or set the model pins of pillars' .claude/settings.json from the template.
- [`path_guard.py`](path_guard.py) - Path guard shared by tools that write files named on the command line.
- [`pin_pillar.py`](pin_pillar.py) - Pin a pillar's Crepidoma submodule to a release tag without discarding changes.
- [`project_root.py`](project_root.py) - Find a project inside a repo by its vendor marker file, never by an assumed folder layout.
- [`ratchet.py`](ratchet.py) - Ratchet quality metrics so they never get worse.
- [`read_range.py`](read_range.py) - Print numbered line ranges of one or more files, at most 60 lines per call.
- [`release.py`](release.py) - Bump the plugin version, prepend a CHANGELOG entry, commit and tag. Never pushes.
- [`review_files.py`](review_files.py) - Review helpers that keep big text out of the chat: write it to a file, print the path.
- [`scrub_check.py`](scrub_check.py) - Fail when files carry local paths, emails, tokens or denylisted names.
- [`sdd_ledger.py`](sdd_ledger.py) - SDD ledger helpers: append a progress line, defer Low/Minor review findings as TODO entries.
- [`upgrade.py`](upgrade.py) - Upgrade one pillar to the newest Crepidoma in one call: submodule, model pins, plugin.
- [`web_color.py`](web_color.py) - CSS colour parsing and WCAG 2.x contrast ratios.
- [`web_common.py`](web_common.py) - Shared by the web and i18n tools: `crepidoma.toml` settings and bounded receipts.
- [`web_contrast.py`](web_contrast.py) - WCAG contrast of colour token pairs read from a CSS file.
- [`web_images.py`](web_images.py) - Which images to read and where each result goes, shared by web_shrink and web_webp.
- [`web_run.py`](web_run.py) - Run a package.json script with the package manager the lockfile shows; one bounded result.
- [`web_serve.py`](web_serve.py) - Serve a built folder like a static host, on the loopback interface over plain HTTP.
- [`web_shots.py`](web_shots.py) - Screenshot pages at given sizes, colour schemes and routes in headless Chromium.
- [`web_shrink.py`](web_shrink.py) - Cut PNG size by reducing the palette; pixel dimensions stay.
- [`web_size.py`](web_size.py) - Size gate for a build folder: total file bytes against a megabyte ceiling.
- [`web_webp.py`](web_webp.py) - Convert PNG and JPEG images to WebP copies, optionally scaled down.

<!-- contents:end -->
