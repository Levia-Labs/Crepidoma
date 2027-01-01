"""Repair the git hooks that `pre-commit install` wrote. Run after every install; idempotent.

1. `#!/bin/sh` hooks kept as `<hook>.legacy` (see hook_shebang).
2. pre-push: pre-commit knows only the 40-zero id of a deleted ref, so the 64 zeros of a
   SHA-256 repository end in `git diff` and the push is refused. A marked step takes the
   deletion lines out of what pre-commit reads.

Usage: hook_fixup.py [--root DIR]. Exit 0 ok, 1 the pre-push hook has an unknown shape.
"""

from __future__ import annotations

import argparse
import re
import subprocess
from pathlib import Path

import hook_shebang

BEGIN = "# >>> crepidoma: ref deletions >>>"
END = "# <<< crepidoma: ref deletions <<<"
OURS = b"--hook-type=pre-push"
# The template line that hands HERE, the folder of pre-push.legacy, to pre-commit.
ANCHOR = re.compile(rb'^ARGS\+=\(--hook-dir "\$HERE" -- "\$@"\)', re.M)
BLOCK = re.compile(
    rb"^" + re.escape(BEGIN.encode()) + rb".*?^" + re.escape(END.encode()) + rb"\r?\n",
    re.M | re.S,
)
# Without a deletion pre-commit reads the very bytes git sent. With one, pre-push.legacy still
# gets every line and pre-commit, pointed away from it, only the updates. A line is read from
# the right: an update's source is written as typed and may hold spaces.
STEP = f"""{BEGIN}
# A deleted ref reads `(delete) <zeros> <ref> <old id>`; pre-commit only knows the 40 zeros of
# SHA-1. Only such lines are dropped, and anything that goes wrong here stops the push.
crepidoma_all=
crepidoma_kept=
crepidoma_line=
crepidoma_stop() {{
    echo "pre-push stopped: $1" >&2
    rm -f "$crepidoma_all" "$crepidoma_kept"
    exit 1
}}
crepidoma_count() {{
    crepidoma_lines=$(wc -l <"$1") || crepidoma_stop "wc could not count the ref lines"
    [ "$crepidoma_lines" -eq "$2" ] || crepidoma_stop "$3"
}}
crepidoma_all=$(mktemp) || crepidoma_stop "mktemp made no temporary file; check TMPDIR"
crepidoma_kept=$(mktemp) || crepidoma_stop "mktemp made no temporary file; check TMPDIR"
cat >"$crepidoma_all" || crepidoma_stop "cat could not save the ref lines"
crepidoma_read=0
crepidoma_deleted=0
while IFS= read -r crepidoma_line; do
    crepidoma_read=$((crepidoma_read + 1))
    crepidoma_rest=${{crepidoma_line% *}}
    crepidoma_rest=${{crepidoma_rest% *}}
    crepidoma_id=${{crepidoma_rest##* }}
    crepidoma_zero=
    case ${{#crepidoma_id}}:$crepidoma_id in
        40:*[!0]* | 64:*[!0]*) ;;
        40:* | 64:*) crepidoma_zero=1 ;;
    esac
    if [ -n "$crepidoma_zero" ] && [ "${{crepidoma_rest% *}}" = "(delete)" ]; then
        crepidoma_deleted=$((crepidoma_deleted + 1))
    else
        printf '%s\\n' "$crepidoma_line" >>"$crepidoma_kept" ||
            crepidoma_stop "printf could not copy a ref line"
    fi
done <"$crepidoma_all"
[ -z "$crepidoma_line" ] || crepidoma_stop "the ref lines are cut off"
crepidoma_count "$crepidoma_all" "$crepidoma_read" "not every saved ref line was read"
crepidoma_count "$crepidoma_kept" $((crepidoma_read - crepidoma_deleted)) \\
    "the ref lines for pre-commit are incomplete"
if [ "$crepidoma_deleted" -eq 0 ]; then
    exec <"$crepidoma_all"
else
    if [ -x "$HERE/pre-push.legacy" ]; then
        PRE_COMMIT_RUNNING_LEGACY=1 "$HERE/pre-push.legacy" "$@" <"$crepidoma_all"
        crepidoma_status=$?
        if [ "$crepidoma_status" -ne 0 ]; then
            rm -f "$crepidoma_all" "$crepidoma_kept"
            exit "$crepidoma_status"
        fi
        HERE=$HERE/no-legacy
    fi
    if [ "$crepidoma_deleted" -eq "$crepidoma_read" ]; then
        rm -f "$crepidoma_all" "$crepidoma_kept"
        exit 0
    fi
    exec <"$crepidoma_kept"
fi
rm -f "$crepidoma_all" "$crepidoma_kept"
{END}
"""


def patched(hook: bytes) -> bytes | None:
    """The hook with the current step before the anchor, or None when the anchor is gone."""
    bare = BLOCK.sub(b"", hook)
    newline = b"\r\n" if b"\r\n" in bare else b"\n"
    step = STEP.encode().replace(b"\n", newline)
    found = ANCHOR.search(bare)
    return None if found is None else bare[: found.start()] + step + bare[found.start() :]


def custom_hooks_path(root: Path) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), "config", "--get", "core.hooksPath"],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return done.stdout.strip()


def filter_deletions(root: Path) -> tuple[int, str]:
    """Add the step to the installed pre-push hook; return the exit code and a receipt line."""
    # pre-commit refuses to install over core.hooksPath, so no hook there is ours to edit.
    if custom := custom_hooks_path(root):
        return 0, f"pre-push: core.hooksPath {custom}, left alone"
    path = hook_shebang.hooks_dir(root) / "pre-push"
    hook = path.read_bytes() if path.is_file() else b""
    if OURS not in hook:
        return 0, "pre-push: not installed by pre-commit, left alone"
    new = patched(hook)
    if new is None:
        return 1, f"pre-push hook has an unknown shape, deletions are not filtered: {path}"
    if new != hook:
        path.write_bytes(new)
    return 0, "pre-push: ref deletions are filtered"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    hook_shebang.main(["--root", str(args.root)])
    code, line = filter_deletions(args.root)
    print(line)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
