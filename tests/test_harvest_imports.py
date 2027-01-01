import io
import sys

import harvest_imports
import pytest

# concatenated so the publication scrub does not read these as real local paths
WINDOWS = "C" + ":" + "/Work/data"
UNIX = "/" + "home/someone/data"


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def lines(capsys, *argv):
    code = harvest_imports.main([str(a) for a in argv])
    return code, capsys.readouterr().out.splitlines()


def test_python_imports_are_split_by_origin(tmp_path, capsys):
    write(tmp_path / "helpers.py", "")
    tool = write(tmp_path / "tool.py", "import os, helpers\nfrom PIL import Image\n")

    code, out = lines(capsys, tool)

    assert code == 0
    assert out == [f"coupled {tool} std=os third=PIL sibling=helpers"]


def test_third_party_alone_is_standalone(tmp_path, capsys):
    tool = write(
        tmp_path / "tool.py", "import json\nimport openpyxl\nurl = 'https://example.com'\n"
    )

    assert lines(capsys, tool)[1] == [f"standalone {tool} std=json third=openpyxl"]


def test_absolute_paths_and_names_are_reported_by_line(tmp_path, capsys):
    text = f"a = '{WINDOWS}'\nb = '{UNIX}'\nc = 'ExampleThing'\nd = '/usr/bin/env'\n"
    tool = write(tmp_path / "tool.py", text)

    out = lines(capsys, tool, "--names", "examplething,other")[1]

    assert out == [f"coupled {tool} hits=1,2,3"]


# concatenated for the same reason
SLASH, BACK = "/", chr(92)


@pytest.mark.parametrize(
    "value",
    [
        SLASH + "c/Users/someone/data",
        SLASH + "d/Work/data",
        SLASH + "c/Projects",
        SLASH + "d/work",
        "file:" + SLASH * 3 + "opt/data",
        SLASH + "Volumes/Disk/data",
        BACK * 2 + "server" + BACK + "share",
        BACK * 4 + "server" + BACK * 2 + "share",
    ],
)
def test_other_forms_of_machine_paths(tmp_path, capsys, value):
    tool = write(tmp_path / "my tools" / "tool.sh", f"cp {value} .\n")

    assert lines(capsys, tool)[1] == [f"coupled {tool} hits=1"]


@pytest.mark.parametrize(
    "value",
    [
        "https://example.com/c/docs/page",
        "re.compile('" + BACK * 2 + "d" + BACK * 2 + ".')",
        "sed s/a/b/g",
        "x = a // b",
    ],
)
def test_look_alikes_are_not_machine_paths(tmp_path, capsys, value):
    tool = write(tmp_path / "tool.sh", value + "\n")

    assert lines(capsys, tool)[1] == [f"standalone {tool}"]


def test_output_survives_a_console_that_cannot_encode_it(tmp_path, monkeypatch):
    tool = write(tmp_path / "a\u2192b.py", "import os\n")
    stream = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", stream)

    assert harvest_imports.main([str(tool)]) == 0
    stream.flush()
    assert "a\u2192b".encode() in stream.buffer.getvalue()


def test_cs_using_namespaces(tmp_path, capsys):
    engine = "using System.IO;\nusing UnityEditor;\nusing static UnityEngine.Mathf;\n"
    free = write(
        tmp_path / "Editor" / "Free.cs", engine + "class A { void B() { using var x = C(); } }\n"
    )
    bound = write(tmp_path / "Editor" / "Bound.cs", engine + "using Example.Game;\n")

    out = lines(capsys, free, bound)[1]

    assert out == [
        f"standalone {free} using=System.IO,UnityEditor,UnityEngine.Mathf",
        f"coupled {bound} using=System.IO,UnityEditor,UnityEngine.Mathf,Example.Game",
    ]


def test_unreadable_and_unparsable_files_are_findings(tmp_path, capsys):
    bad = write(tmp_path / "bad.py", "def (:\n")

    code, out = lines(capsys, bad, tmp_path / "gone.py")

    assert code == 1
    assert out[0].startswith(f"unknown {bad} syntax error")
    assert out[1].startswith(f"unknown {tmp_path / 'gone.py'}")


def test_output_is_capped_and_report_holds_all(tmp_path, capsys):
    tools = [write(tmp_path / f"t{i}.py", "import os\n") for i in range(30)]

    out = lines(capsys, *tools, "--report", tmp_path / "r.txt")[1]

    assert len(out) <= 20 and "more" in out[-1]
    assert len((tmp_path / "r.txt").read_text(encoding="utf-8").splitlines()) == 30


def verdict(capsys, tool):
    return lines(capsys, tool)[1][0].replace(f" {tool}", "")


@pytest.mark.parametrize("suffix", ["ts", "js", "mjs"])
def test_relative_script_imports_couple_and_packages_do_not(tmp_path, capsys, suffix):
    text = (
        "import a from './lib/a';\nimport '../b';\nconst c = require('./c');\n"
        "export * from '@/d';\nawait import('./e');\nimport fs from 'node:fs';\n"
        "// import z from './commented';\n"
    )
    bound = write(tmp_path / f"bound.{suffix}", text)
    free = write(tmp_path / f"free.{suffix}", "import fs from 'node:fs';\nimport z from 'zod';\n")

    assert verdict(capsys, bound) == "coupled relative=./lib/a,../b,./c,@/d,./e packages=node:fs"
    assert verdict(capsys, free) == "standalone packages=node:fs,zod"


def test_sourced_shell_files_couple(tmp_path, capsys):
    text = 'source ./lib.sh\ncd x && . "$DIR/env.sh"\n# source ./no\nfind . -name x\n'
    bound = write(tmp_path / "bound.sh", text)
    free = write(tmp_path / "free.sh", "set -e\nfind . -name x\necho source me\n")

    assert verdict(capsys, bound) == "coupled sources=./lib.sh,$DIR/env.sh"
    assert verdict(capsys, free) == "standalone"


def test_taskfile_includes_couple(tmp_path, capsys):
    text = (
        "version: '3'\nincludes:\n  a: ./a\n  b:\n    taskfile: ./b\n    dir: sub\n"
        "  c: { taskfile: ./c.yml, flatten: true }\nvars:\n  d: ./not-an-include\n"
        "tasks: {}\n"
    )
    bound = write(tmp_path / "Taskfile.yml", text)
    free = write(tmp_path / "free.yml", "version: '3'\ntasks:\n  a: {cmds: [echo]}\n")

    assert verdict(capsys, bound) == "coupled includes=./a,./b,./c.yml"
    assert verdict(capsys, free) == "standalone"


@pytest.mark.parametrize("name", ["a.lua", "a.vue", "settings.yml", "Makefile"])
def test_a_type_that_is_not_analysed_is_never_standalone(tmp_path, capsys, name):
    tool = write(tmp_path / name, "key: value\n")

    assert verdict(capsys, tool) == "not analysed"


def test_a_file_that_is_not_analysed_still_reports_machine_paths(tmp_path, capsys):
    tool = write(tmp_path / "a.rb", f"x = '{WINDOWS}'\n")

    assert verdict(capsys, tool) == "not analysed hits=1"


def test_a_task_that_reaches_a_sibling_by_the_taskfile_folder_couples(tmp_path, capsys):
    text = (
        "version: '3'\nvars:\n  TOOL: '{{.TASKFILE_DIR}}/../tools/a.py'\ntasks:\n  a:\n"
        '    cmds:\n      - sh "{{ .TASKFILE_DIR }}/b.sh"\n'
        "      # - sh {{.TASKFILE_DIR}}/no.sh\n"
    )
    bound = write(tmp_path / "Taskfile.yml", text)
    alone = "version: '3'\ntasks:\n  a: {dir: '{{.TASKFILE_DIR}}', cmds: [echo]}\n"
    free = write(tmp_path / "free.yml", alone)

    assert verdict(capsys, bound) == "coupled reaches=../tools/a.py,b.sh"
    assert verdict(capsys, free) == "standalone"
