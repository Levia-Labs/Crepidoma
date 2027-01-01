"""Call a small JavaScript function through node from a Python test.

Usage: from js_run import run_js; run_js("web/format.js", "money", 12.5)
A consumer adds this folder to pytest's `pythonpath`. Scripts may be plain, CommonJS or `.mjs`;
arguments and the result travel as JSON. Without node the calling test is skipped.
"""

import json
import os
import re
import shutil
import subprocess
import uuid
from collections.abc import Sequence
from pathlib import Path

NAME = re.compile(r"[A-Za-z_$][\w$]*(\.[A-Za-z_$][\w$]*)*")

RUNNER = r"""
const fs = require("fs"), vm = require("vm"), path = require("path");
const { pathToFileURL } = require("url");
const request = JSON.parse(fs.readFileSync(0, "utf8"));
const send = process.stdout.write.bind(process.stdout);
process.stdout.write = process.stderr.write.bind(process.stderr);
const strict = (key, value) => {
  if (typeof value === "number" && !Number.isFinite(value))
    throw new Error("the result is not a finite number");
  return value;
};
(async () => {
  const shim = { exports: {} };
  const context = vm.createContext({ console, require, module: shim, exports: shim.exports });
  // taken before any script runs, so a script cannot replace them
  const inner = vm.runInContext("({ Function, parse: JSON.parse })", context);
  const imported = {};
  for (const file of request.files) {
    if (file.endsWith(".mjs")) Object.assign(imported, await import(pathToFileURL(file)));
    else {
      context.require = require("module").createRequire(file);
      vm.runInContext(fs.readFileSync(file, "utf8"), context, { filename: path.basename(file) });
    }
  }
  const [head, ...rest] = request.name.split(".");
  const found = { ...imported, ...shim.exports, ...context.module.exports };
  let owner, target = head in found ? found[head] : vm.runInContext(head, context);
  for (const part of rest) [owner, target] = [target, target[part]];
  if (typeof target !== "function") throw new Error(request.name + " is not a function");
  // arguments belong to the function's realm, or its instanceof checks fail
  const parse = target instanceof inner.Function ? inner.parse : JSON.parse;
  const args = parse(JSON.stringify(request.args));
  const result = JSON.stringify(await target.apply(owner, args), strict);
  if (result === undefined) throw new Error(request.name + " returned undefined");
  send("\n" + request.marker + result);
})().catch((error) => {
  console.error(String((error && error.message) || error));
  process.exitCode = 1;
});
"""


class JsError(AssertionError):
    """The JavaScript call failed or gave nothing back."""


def skip(reason: str) -> None:
    import pytest  # only a test run needs it

    pytest.skip(reason)


def run_js(
    scripts: str | Path | Sequence[str | Path],
    function: str,
    *args: object,
    node: str | None = None,
    timeout: float = 30.0,
    run=subprocess.run,
) -> object:
    """Load the scripts in one scope, call `function` (dotted names work) and return its result.

    node is the argument, else the NODE variable, else PATH.
    """
    if not NAME.fullmatch(function):
        raise ValueError(f"not a function name: {function!r}")
    node = node or os.environ.get("NODE") or shutil.which("node")
    if not node:
        skip("node is not installed: put it on PATH, set NODE or pass node=")
    listed = [scripts] if isinstance(scripts, str | Path) else scripts
    files = [str(Path(name).resolve(strict=True)) for name in listed]
    marker = uuid.uuid4().hex
    request = {"files": files, "name": function, "args": list(args), "marker": marker}
    try:
        done = run(
            [node, "-e", RUNNER],
            input=json.dumps(request),
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        skip(f"node cannot be started: {node}")
    except subprocess.TimeoutExpired:
        raise JsError(f"{function}: no result within {timeout:g}s") from None
    _, found, result = done.stdout.rpartition(marker)
    if done.returncode or not found:
        detail = done.stderr.strip()[-500:] or "no result (a promise that never settled?)"
        raise JsError(f"{function}: {detail}")
    return json.loads(result)
