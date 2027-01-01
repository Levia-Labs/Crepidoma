# Verdicts

Decisions from past harvests, by capability. Never name a source project here. `planned` means approved but not shipped yet; change it to `shipped` in the PR that ships it.

## First harvest, 2027-01

1. `csharp:` shipped: symbol lookup, member display, headroom, format, headless compile, static reset check. planned: delete and partial-class guards, assembly graph, ReSharper ratchet.
2. Unity/C# ast-grep rules, shipped: hazards and policy, separate opt-in.
3. `unity:` shipped: run one or changed tests, verdict, compile without editor, status and wait, log parsing. planned: stall watchdog, coverage ratchet, editor version matrix.
4. Unity editor package, shipped: player build, exe stamp and signing, shader check, profiler dump, Addressables build, missing-reference scan. planned: test entry, run method in open editor.
5. `asset:` shipped: `.meta` and GUID gate, reference search, move, shader usage, mod install. planned: frame-time compare, player log, read-only SQLite query.
6. `image:` and `device:` shipped: crop, sheet, diff, colour shares, Android and iOS capture.
7. `store:` shipped: depot upload, store package kit, checksums, draft release. planned: portal automation (off by default).
8. `i18n:`, `web:` shipped: translation packs, screenshots, serve, size gate, contrast, image compression. planned: icons (`brand:`).
9. `docker:`, smoke test, environment setup, OpenAPI drift, shipped.
10. `rust:`, Go build and bench, package build, XLSX inspector, JavaScript under pytest, schema check, shipped.
11. Multi-repo clone, pull and status, shipped. planned: starters with list, diff and apply.
12. Batch model runner and polite fetcher, shipped: written new, no source was good enough.

## Skipped

1. Generators and editors for one game's own content, and its marketing material.
2. Store statistics dashboards: large and tied to one product.
3. Operating-system provisioning: one distribution only, and not project work.
4. Starter templates whose setup step only printed a message.
5. Django migration tools: adopt when another Django project starts.
6. Organization administration on GitHub: not project work.
7. Copies of what Crepidoma already ships: file links, long-file and docs gates, secret and static scans, type and coverage gates.

## Gaps, no source found

1. Load tests, Alembic migrations, TypeScript client generation, LaTeX builds, generic evaluation runner.
