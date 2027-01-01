# Web

- Task namespace for web projects: serve and size-gate a build, screenshots, contrast, image compression and package scripts.
- Every option is a flag; keys of `[web]` in the consumer's `crepidoma.toml` replace the flags below, and a flag wins.
- Serve and size read `build_dir`; serve also `port`, size also `max_mb`.
- Shots reads `base_url`, `routes`, `sizes`, `themes` and `shots_dir`.
- Contrast reads `css`, `pairs` and the `[web.themes]` table.
- Test, types and build read `manager`, plus `test_script`, `types_script` or `build_script`.
- `web:shots` needs a browser once: `uv run --with playwright playwright install chromium`.

## Contents

<!-- contents:start -->

- [`Taskfile.yml`](Taskfile.yml) - Task namespace with 9 tasks.

<!-- contents:end -->
