"""A timed-out command takes its whole process tree with it."""

import sys
import time

import docker_cli
import pytest

BEAT = """
import pathlib, sys, time
for number in range(600):
    pathlib.Path(sys.argv[1]).write_text(str(number), encoding="utf-8")
    time.sleep(0.05)
"""
PARENT = """
import subprocess, sys, time
subprocess.Popen([sys.executable, "-c", sys.argv[1], sys.argv[2]])
time.sleep(float(sys.argv[3]))
"""


@pytest.mark.parametrize("parent_lives", [30, 0])
def test_timeout_stops_the_grandchild_too(tmp_path, parent_lives):
    beat = tmp_path / "beat file"
    argv = [sys.executable, "-c", PARENT, BEAT, str(beat), str(parent_lives)]
    start = time.monotonic()
    done = docker_cli.execute(argv, timeout=5)
    assert done.code == 124 and "timed out" in done.err
    assert time.monotonic() - start < 20
    time.sleep(0.5)
    seen = beat.read_text(encoding="utf-8")
    time.sleep(0.5)
    assert beat.read_text(encoding="utf-8") == seen


def test_output_and_exit_code_pass_through():
    code = "import sys; print('\\u017c'.encode().decode()); sys.exit(3)"
    done = docker_cli.execute([sys.executable, "-X", "utf8", "-c", code], timeout=30)
    assert done.code == 3 and done.out.strip() == "\u017c"
    assert docker_cli.execute(["no-such-program-0123"]).code == 127
