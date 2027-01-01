"""Run one prompt template over many inputs through `claude -p` or another command, resumably.

Usage: claude_batch.py --inputs F --out F (--template F | --prompt TEXT) [--model M] [--jobs N]
       [--cap AMOUNT] [--max-calls N] [--retries N] [--wait S] [--claude PATH] [-- COMMAND ...]
The prompt is sent on stdin. One JSON line per input is appended to --out; inputs already done
there are not run again.
--cap counts saved results too and starts a call only when the highest known cost still fits;
one call can still cost more than that.
Exit: 0 all done, 1 an input failed, 2 usage or a cap that cannot be honoured, 3 stopped with
inputs left (cap, call limit, rate limit, interrupt).
"""

import argparse
import os
import re
import shutil
import sys
from pathlib import Path

import claude_batch_call as call
from claude_batch_io import Results, UsageError, item_id, read_inputs, render
from claude_batch_run import Batch, Job, Limits

ENV = "CREPIDOMA_CLAUDE"
MODEL = re.compile(r"[A-Za-z0-9._:\[\]/@-]*")
SHOWN = 16


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(prog="claude_batch", description=__doc__.split("\n")[0])
    result.add_argument("--inputs", required=True, help="one per line, .jsonl for fields, - stdin")
    result.add_argument("--out", required=True, help="result file, JSON lines, appended to")
    template = result.add_mutually_exclusive_group(required=True)
    template.add_argument("--template", help="file with {input} or {field} placeholders")
    template.add_argument("--prompt", help="the template as text")
    result.add_argument("--model", default="", help="passed to claude; {model} in a command")
    result.add_argument("--jobs", type=int, default=1, help="calls in parallel")
    result.add_argument(
        "--cap",
        type=float,
        help="total cost in the unit the command reports; one call can still cost "
        "more than expected, so the total can pass it",
    )
    result.add_argument("--max-calls", type=int, help="calls this run, retries included")
    result.add_argument("--retries", type=int, default=2, help="further attempts per input")
    result.add_argument("--wait", type=float, default=30, help="first retry wait in s, doubling")
    result.add_argument("--max-wait", type=float, default=900, help="longest wait in s")
    result.add_argument("--timeout", type=float, default=600, help="seconds per call")
    result.add_argument("--cost-field", default="total_cost_usd", help="cost key in JSON output")
    result.add_argument("--claude", help=f"claude executable; else {ENV}, else PATH")
    return result


def _executable(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise UsageError(f"command not found: {name}; give --claude, set {ENV} or add -- COMMAND")
    return found


def prepare(args: argparse.Namespace, custom: list[str]) -> tuple[Results, list[Job], int, list]:
    """(results, jobs left, inputs already done, the command's leading argv)."""
    if args.jobs < 1 or args.retries < 0 or (args.cap is not None and not args.cap > 0):
        raise UsageError("--jobs must be 1 or more, --retries 0 or more, --cap above 0")
    if not MODEL.fullmatch(args.model):
        raise UsageError(f"not a model name: {args.model!r}")
    if custom and args.model and not any("{model}" in part for part in custom):
        raise UsageError("--model needs {model} in the command given after --")
    if custom and args.claude:
        raise UsageError("--claude and a command after -- exclude each other")
    base = custom or [args.claude or os.environ.get(ENV) or "claude"]
    resolved = [_executable(base[0]), *base[1:]]
    try:
        template = args.prompt or Path(args.template).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as error:
        raise UsageError(f"cannot read the template: {error}") from error
    items = read_inputs(args.inputs)
    if not items:
        raise UsageError(f"no inputs in {args.inputs}; nothing would run")
    results = Results(Path(args.out))
    jobs: dict[str, Job] = {}
    done = set()
    for index, fields in enumerate(items, 1):
        prompt = render(template, fields)
        key = item_id(custom or ["claude"], args.model, prompt)
        if key in results.done:
            done.add(key)
        else:
            shown = fields.get("id") or fields.get("input") or prompt
            jobs.setdefault(key, Job(key, index, shown, prompt))
    results.prove_writable()
    return results, list(jobs.values()), len(done), resolved


def report(batch: Batch, done_before: int, left: int) -> int:
    for index, error in batch.failed[:SHOWN]:
        print(f"input {index}: {' '.join(error.split())[:160]}")
    if len(batch.failed) > SHOWN:
        print(f"... {len(batch.failed) - SHOWN} more, see the result file")
    if batch.note:
        print(batch.note)
    cost = f"cost {batch.spent:.4g}" if batch.reported else "cost not reported"
    cap = f" of cap {batch.limits.cap:g}" if batch.limits.cap is not None else ""
    print(
        f"claude:batch: done {batch.done}, already done {done_before}, "
        f"failed {len(batch.failed)}, not run {left}, calls {batch.calls}, {cost}{cap}"
    )
    if batch.refused:
        print(f"claude:batch: {batch.refused}", file=sys.stderr)
        return 2
    if batch.stop:
        print(f"claude:batch: stopped, {batch.stop}; run again to resume")
        if left or batch.failed:
            return 3
    return int(bool(batch.failed))


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    argv = sys.argv[1:] if argv is None else argv
    cut = argv.index("--") if "--" in argv else len(argv)
    args, custom = parser().parse_args(argv[:cut]), argv[cut + 1 :]
    try:
        results, jobs, done_before, resolved = prepare(args, custom)
    except UsageError as error:
        print(f"claude:batch: {error}", file=sys.stderr)
        return 2
    if not jobs:
        print(f"claude:batch: nothing to run, {done_before} already done in {args.out}")
        return 0
    limits = Limits(
        **{name: getattr(args, name) for name in Limits.__dataclass_fields__ if name in args}
    )
    batch = Batch(
        results,
        limits,
        lambda budget: call.command(resolved, resolved if custom else [], args.model, budget),
        args.model,
        shares=not custom,
    )
    left = batch.run(jobs)
    return report(batch, done_before, left)


if __name__ == "__main__":
    sys.exit(main())
