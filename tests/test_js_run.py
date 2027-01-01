"""run_js calls a JavaScript function through node; without node the test is skipped, with why."""

import json
import shutil
import subprocess
from pathlib import Path

import js_run
import pytest

NEEDS_NODE = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def fake(reply, code: int = 0, err: str = "", seen: list | None = None):
    def run(command, **options):
        request = json.loads(options["input"])
        if seen is not None:
            seen.append((command, request))
        out = "" if reply is None else f"log\n{request['marker']}{reply}"
        return subprocess.CompletedProcess(command, code, out, err)

    return run


@pytest.mark.parametrize("folder", [".", "web app/skrypty ☃"])
def test_sends_files_and_arguments(tmp_path: Path, folder: str):
    script = tmp_path / folder / "a.js"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text("function f() {}", encoding="utf-8")
    seen: list = []
    result = js_run.run_js(script, "f", 1, "ż", node="node", run=fake('{"a": [1]}', seen=seen))
    assert result == {"a": [1]}
    assert seen[0][1]["files"] == [str(script.resolve())]
    assert seen[0][1]["args"] == [1, "ż"]


def test_missing_node_skips_with_the_reason(monkeypatch):
    monkeypatch.delenv("NODE", raising=False)
    monkeypatch.setattr(js_run.shutil, "which", lambda name: None)
    with pytest.raises(pytest.skip.Exception, match="node is not installed"):
        js_run.run_js([], "f")


def test_a_named_node_that_is_missing_also_skips(tmp_path):
    with pytest.raises(pytest.skip.Exception, match="cannot be started"):
        js_run.run_js([], "Math.abs", -1, node=str(tmp_path / "nope"))


@pytest.mark.parametrize("name", ["", "1a", "a b", "a();process.exit()", "a..b", "a[0]"])
def test_only_a_plain_name_is_called(name):
    with pytest.raises(ValueError, match="function name"):
        js_run.run_js([], name, node="node", run=fake("1"))


def test_failures_and_silence_are_errors_not_none():
    with pytest.raises(js_run.JsError, match="boom"):
        js_run.run_js([], "f", node="node", run=fake(None, 1, "Error: boom"))
    with pytest.raises(js_run.JsError, match="no result"):
        js_run.run_js([], "f", node="node", run=fake(None))


def test_a_missing_script_is_an_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        js_run.run_js(tmp_path / "gone.js", "f", node="node", run=fake("1"))


SCRIPTS = {
    "plain.js": "const twice = (v) => v * 2; function join(a, b) { return a + b }",
    "common.js": "module.exports = { deep: { up: (s) => s.toUpperCase() } }",
    "module.mjs": "export async function later(v) { console.log('noise'); return [v, v] }",
    "bad.js": "function nothing() {} function nan() { return 0 / 0 } function fail() { x.y }",
    "never.js": "function hang() { return new Promise(() => {}) }",
}


@pytest.fixture
def scripts(tmp_path: Path) -> dict[str, Path]:
    folder = tmp_path / "my scripts"
    folder.mkdir()
    for name, text in SCRIPTS.items():
        (folder / name).write_text(text, encoding="utf-8")
    return {name: folder / name for name in SCRIPTS}


@NEEDS_NODE
def test_live_calls(scripts):
    assert js_run.run_js(scripts["plain.js"], "twice", 21) == 42
    assert js_run.run_js(scripts["plain.js"], "join", "ż☃", "\ud800") == "ż☃\ud800"
    assert js_run.run_js(scripts["common.js"], "deep.up", "abc") == "ABC"
    assert js_run.run_js(scripts["module.mjs"], "later", None) == [None, None]
    assert js_run.run_js([], "Math.max", 1, 3) == 3


@NEEDS_NODE
@pytest.mark.parametrize(
    "script,name,why",
    [
        ("bad.js", "nothing", "undefined"),
        ("bad.js", "nan", "not a finite number"),
        ("bad.js", "fail", "x is not defined"),
        ("bad.js", "absent", "absent"),
        ("never.js", "hang", "no result"),
    ],
)
def test_live_failures(scripts, script, name, why):
    with pytest.raises(js_run.JsError, match=why):
        js_run.run_js(scripts[script], name)


@NEEDS_NODE
@pytest.mark.parametrize("value", [0, -1.5, "", "a\nb", [], [1, [2]], {"k": None}, True])
def test_values_survive_the_round_trip(scripts, value):
    assert js_run.run_js(scripts["plain.js"], "Array.of", value) == [value]


KIND = "(a, o) => [a instanceof Array, o instanceof Object, o.list instanceof Array]"


@NEEDS_NODE
@pytest.mark.parametrize(
    "name,text",
    [
        ("plain.js", f"const kind = {KIND};"),
        ("common.js", f"module.exports = {{ kind: {KIND} }};"),
        ("module.mjs", f"export const kind = {KIND};"),
        ("required.js", "module.exports = require('./helper.js');"),
    ],
)
def test_live_arguments_belong_to_the_function_s_realm(tmp_path, name, text):
    (tmp_path / "helper.js").write_text(f"exports.kind = {KIND};", encoding="utf-8")
    (tmp_path / name).write_text(text, encoding="utf-8")
    assert js_run.run_js(tmp_path / name, "kind", [1], {"list": []}) == [True, True, True]
