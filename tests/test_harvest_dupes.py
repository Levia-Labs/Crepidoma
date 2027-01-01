import io
import random
import subprocess
import sys
from collections import Counter

import harvest_dupes

BODY = "".join(f"value_{i} = compute({i})\n" for i in range(40))


def repo(base, name, files):
    root = base / name
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    for path, text in files.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    return root


def test_identical_and_near_identical_files_are_paired_across_repos(tmp_path, capsys):
    near = BODY.replace("compute(3)", "other(3)")
    one = repo(tmp_path, "one", {"tools/a.py": BODY, "tools/copy.py": BODY})
    two = repo(tmp_path, "two", {"x/a.py": "# header\n\n" + BODY, "x/near.py": near})

    assert harvest_dupes.main([str(one), str(two)]) == 0

    out = capsys.readouterr().out.splitlines()
    assert "1.00 40/40 one:tools/a.py two:x/a.py" in out
    assert "0.97 40/40 one:tools/a.py two:x/near.py" in out
    assert not any("one:tools/a.py one:" in line for line in out)


TASKFILE = "version: '3'\ntasks:\n" + BODY
EDITOR_ONLY = '{"includePlatforms": ["Editor"]}'


def test_only_script_files_are_compared(tmp_path, capsys):
    files = {
        "Assets/Editor/Build.cs": BODY,
        "Assets/Runtime/Player.cs": BODY,
        "Taskfile.yml": TASKFILE,
        "ops/anything.yml": TASKFILE,
        "taskfiles/settings.yml": BODY,
        "notes.md": BODY,
        "short.py": "a = 1\n",
    }
    one = repo(tmp_path, "one", files)
    two = repo(tmp_path, "two", files)

    harvest_dupes.main([str(one), str(two), "--report", str(tmp_path / "r.txt")])

    report = (tmp_path / "r.txt").read_text(encoding="utf-8")
    assert "Editor/Build.cs" in report and "ops/anything.yml" in report
    for absent in ("Runtime", "settings.yml", "notes.md", "short.py"):
        assert absent not in report


def test_editor_code_is_found_by_its_assembly_in_any_layout(tmp_path, capsys):
    root_layout = {"Authoring/Build.cs": BODY, "Authoring/x.asmdef": EDITOR_ONLY}
    nested = {
        "clients/desktop app/Tools/Build.cs": BODY,
        "clients/desktop app/Tools/y.asmdef": EDITOR_ONLY,
        "clients/desktop app/Play/Move.cs": BODY,
        "clients/desktop app/Play/z.asmdef": '{"includePlatforms": []}',
    }
    one = repo(tmp_path, "one", root_layout)
    two = repo(tmp_path, "my two", nested)

    harvest_dupes.main([str(one), str(two)])

    out = capsys.readouterr().out
    assert "one:Authoring/Build.cs my two:clients/desktop app/Tools/Build.cs" in out
    assert "Move.cs" not in out


def test_output_survives_a_console_that_cannot_encode_it(tmp_path, monkeypatch):
    one = repo(tmp_path, "one", {"a\u2192b.py": BODY})
    two = repo(tmp_path, "two", {"a\u2192b.py": BODY})
    stream = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", stream)

    assert harvest_dupes.main([str(one), str(two)]) == 0
    stream.flush()
    assert "a\u2192b".encode() in stream.buffer.getvalue()


def test_unrelated_files_are_not_paired(tmp_path, capsys):
    one = repo(tmp_path, "one", {"a.py": BODY})
    two = repo(tmp_path, "two", {"b.py": BODY.replace("value", "other")})

    harvest_dupes.main([str(one), str(two)])

    assert capsys.readouterr().out.startswith("0 similar pairs")


def test_one_project_is_a_usage_error(tmp_path, capsys):
    assert harvest_dupes.main([str(tmp_path)]) == 2


def test_candidate_search_finds_what_brute_force_finds():
    rng = random.Random(11)  # noqa: S311
    pool = [f"line {i}" for i in range(60)] + ["{", "}"]
    for _ in range(20):
        files = []
        for index in range(12):
            base = rng.sample(pool, rng.randrange(6, 30))
            files.append(harvest_dupes.Script("ab"[index % 2], f"{index}.py", Counter(base)))
            edited = [*base[: -rng.randrange(1, 3)], "{"]
            files.append(harvest_dupes.Script("ba"[index % 2], f"e{index}.py", Counter(edited)))
        brute = {
            (x.path, y.path)
            for x in files
            for y in files
            if x.repo == "a" and y.repo == "b" and harvest_dupes.similarity(x, y) >= 0.8
        }
        found = {(a.path, b.path) for _, a, b in harvest_dupes.pairs(files, 0.8)}
        assert {frozenset(p) for p in found} == {frozenset(p) for p in brute}
