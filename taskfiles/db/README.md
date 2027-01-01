# Db

- Read a SQLite database, also one a running program holds open.
- The database is never opened by SQLite: it and its `-wal` or `-journal` are copied to a private temporary folder, checked to have held still, and the copy is opened. No lock, no change, no new side file.
- A writer holding its lock is waited for `--wait` seconds (default 5), then refused: with `journal_mode` `memory` or `off` its half-done write would look like data. The lock bytes are only asked about (`F_GETLK` on Linux and macOS, a read on Windows); where that cannot be asked, the output says so. A WAL writer is not refused: only its commits are read.
- On Windows the files are opened shared for reading, writing and deleting, so a writer's commit never fails because of the copy.
- SQLite's authorizer refuses everything but reading: writes, `ATTACH`, `VACUUM`, transactions, extensions and pragmas that change state.
- `db:query` runs one statement, prints at most `--max-rows` rows (default 18) and stops after `--timeout` seconds (default 10).
- Exit 3 means the database kept changing or could not be read: try again.
- A large database costs one copy of its size in the temporary folder.

## Contents

<!-- contents:start -->

- [`Taskfile.yml`](Taskfile.yml) - Task namespace with 2 tasks.

<!-- contents:end -->
