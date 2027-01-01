# Perf

- Compare two frame-time recordings, before and after a change.
- A recording is a CSV (`,`, `;` or tab separated) or a JSON array of objects or object of column arrays, with one frame per row.
- PresentMon CSV (`msBetweenPresents`, else `FrameTime`) and the Unity Profile Analyzer frame time export (`Frame Time (ms)`) need no `--column`.
- The unit comes from the column name (`(ms)`, `_us`, `ms...`) or `--unit`; recordings in different units are refused.
- Percentiles interpolate linearly between the closest ranks, as NumPy and Excel `PERCENTILE.INC` do.
- Warm-up: `--skip-frames N`, or `--skip-seconds S` counted from the summed frame times.
- Fewer than `min_frames` frames (default 100), a missing column or a bad value is an error, never a pass.
- A PresentMon file with several processes or swap chains needs `--where COLUMN=VALUE`.
- `--max-rise METRIC=N` fails (exit 1) when AFTER exceeds BEFORE by more: percent for `mean`, `median`, `p95`, `p99`, `max`; points for `over`. Without one nothing is judged, and the output says so.
- `[perf]` in `crepidoma.toml`: `column`, `unit`, `budget_ms`, `min_frames`, `skip_frames`, `skip_seconds`, `max_rise = { p95 = 5 }`; a command-line argument wins.

## Contents

<!-- contents:start -->

- [`Taskfile.yml`](Taskfile.yml) - Task namespace with 1 tasks.

<!-- contents:end -->
