"""Tests for `scrub_hidden_source` on invented repos."""

import random
import re
import subprocess
from pathlib import Path

import pytest
import scrub_hidden_source as source


def repo(root: Path, files: dict[str, bytes]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    return root


def test_counts_text_files_holding_each_literal_tracked_or_not(tmp_path: Path):
    project = repo(
        tmp_path / "old game" / "nested",
        {
            "a.cs": b'class RocketBay { string id = "rocket-bay"; }\n',
            "deep er/b.yaml": b"name: rocket-bay\r\nkey: ROCKET_KEY\r\n",
            "c.bin": b"\0rocket-bay",
        },
    )
    (project / "untracked.txt").write_text("rocket-bay\n", encoding="utf-8")
    literals = {"rocket-bay", "RocketBay", "ROCKET_KEY", "Rocket", "absent"}
    assert source.count(project, literals) == {"rocket-bay": 3, "RocketBay": 1, "ROCKET_KEY": 1}


def test_a_literal_needs_a_word_edge_on_each_end(tmp_path: Path):
    longer = b"9" + b"1234567"  # the literal inside a longer number
    project = repo(tmp_path / "p", {"a.txt": longer + b" rocketbay rocket_dock x-1234567-y\n"})
    found = source.count(project, {"1234567", "rocket", "bay", "zażółć"})
    assert found == {"1234567": 1, "rocket": 1}


def test_counts_in_a_ref_and_across_processes(tmp_path: Path, monkeypatch):
    project = repo(tmp_path / "p", {f"{i}.txt": b"zulu-word\n" for i in range(7)})
    commit = ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "x"]
    subprocess.run(["git", "-C", str(project), *commit], check=True)
    (project / "new.txt").write_text("later-word\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(project), "add", "new.txt"], check=True)
    monkeypatch.setattr(source, "CHUNK", 2)
    assert source.count(project, {"later-word", "zulu-word"}, ref="HEAD") == {"zulu-word": 7}
    assert source.count(project, {"later-word"}, jobs=2) == {"later-word": 1}


def test_a_folder_that_is_no_repo_is_an_error(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.setattr(source, "env_without_git", lambda: None)
    with pytest.raises(ValueError):
        source.count(tmp_path, {"x"})


def test_matcher_agrees_with_a_regex_on_random_text():
    rng = random.Random(11)  # noqa: S311
    alphabet = ["ab", "cd", "7", "_", "-", ".", " ", "/", "ż"]
    for _ in range(300):
        text = "".join(rng.choice(alphabet) for _ in range(40))
        words = {"".join(rng.choice(alphabet) for _ in range(rng.randint(1, 5))) for _ in range(6)}
        words = {word.strip() for word in words if word.strip()}
        expected = set()
        for word in words:
            left = "(?<![0-9A-Za-z])" if re.match("[0-9A-Za-z]", word) else ""
            right = "(?![0-9A-Za-z])" if re.search("[0-9A-Za-z]$", word) else ""
            if re.search(left + re.escape(word) + right, text):
                expected.add(word.encode())
        matcher = source.Matcher([word.encode() for word in words])
        assert matcher.file_hits(text.encode()) == expected, (text, words)
