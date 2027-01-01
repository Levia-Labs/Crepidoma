# I18n

- Task namespace for translation packs: check key sets and placeholders, read and edit by key without opening a pack.
- The folder and file pattern are found from the files or given as `--packs-dir` and `--pattern`.
- The base locale is `--base`, else `[i18n] base`, else the only pack of a one-pack folder; it is never guessed.
- A one-pack folder is not discovered: name it with `--packs-dir` or `packs_dir`.
- The base decides the structure (nested or flat); `set` and `rm` leave every other byte as it was.
- Plural forms follow the CLDR categories of each locale, in suffix keys and in ICU messages.
- A missing `many` form only warns in es, fr, it, pt, ca, cs, sk and lt.
- No text (`""`, null, `{}`) where the base has text is a finding; duplicate JSON keys are errors.
- `[i18n]` in the consumer's `crepidoma.toml` may set `packs_dir`, `pattern`, `base`, `locales` and `stub_prefix`; a flag wins.

## Contents

<!-- contents:start -->

- [`Taskfile.yml`](Taskfile.yml) - Task namespace with 5 tasks.

<!-- contents:end -->
