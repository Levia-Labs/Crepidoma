import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CONFIGS = ROOT / "configs"
SETS = ("cs-hazards", "cs-policy")
AST_GREP = ("uvx", "--from", "ast-grep-cli==0.51.0", "ast-grep")


def documents(folder: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    for path in sorted(folder.glob("*.yml")):
        for text in re.split(r"(?m)^---\n", path.read_text(encoding="utf-8")):
            match = re.search(r"(?m)^id: (\S+)$", text)
            assert match, f"{path.name}: document without an id"
            assert match[1] not in found, f"{match[1]} is defined twice"
            found[match[1]] = text
    return found


def examples(text: str, key: str) -> int:
    match = re.search(rf"(?ms)^{key}:\n(.*?)(?=^\w|\Z)", text)
    return len(re.findall(r"(?m)^  - ", match[1])) if match else 0


@pytest.mark.parametrize("name", SETS)
def test_every_rule_has_valid_and_invalid_examples(name):
    folder = CONFIGS / "ast-grep" / name
    rules = documents(folder / "rules")
    tests = documents(folder / "tests")
    assert sorted(tests) == sorted(rules)
    thin = [
        rule
        for rule, text in tests.items()
        if min(examples(text, "valid"), examples(text, "invalid")) < 2
    ]
    assert thin == []


def test_sets_share_no_rule_id():
    hazards, policy = (set(documents(CONFIGS / "ast-grep" / name / "rules")) for name in SETS)
    assert hazards & policy == set()


def test_default_config_leaves_the_sets_off():
    text = (CONFIGS / "sgconfig.yml").read_text(encoding="utf-8")
    assert not any(name in text for name in SETS)


@pytest.mark.skipif(shutil.which("uvx") is None, reason="uvx is not installed")
@pytest.mark.parametrize("name", SETS)
def test_rules_match_their_examples(name):
    config = CONFIGS / "ast-grep" / name / "sgconfig.yml"
    result = subprocess.run(
        [*AST_GREP, "test", "--config", str(config), "--skip-snapshot-tests"],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


LAYOUTS = ("", "client apps/Puzzle Game")


@pytest.mark.skipif(shutil.which("uvx") is None, reason="uvx is not installed")
@pytest.mark.parametrize("project", LAYOUTS)
def test_rules_follow_any_layout_and_skip_only_editor(tmp_path, project):
    source = "class A { void Update() { items.Where(Valid); } }\n"
    base = tmp_path / "my repo" / project / "Assets"
    for folder in ("Code", "Code/Editor", "Code/Tests"):
        (base / folder).mkdir(parents=True)
        (base / folder / "A.cs").write_text(source, encoding="utf-8")
    result = subprocess.run(
        [
            *AST_GREP,
            "scan",
            "--config",
            str(CONFIGS / "ast-grep" / "cs-policy" / "sgconfig.yml"),
            "--json=compact",
            ".",
        ],
        cwd=tmp_path / "my repo",
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    hits = sorted(Path(hit["file"]).parent.name for hit in json.loads(result.stdout))
    assert hits == ["Code", "Tests"]


@pytest.mark.parametrize("name", SETS)
def test_rules_name_no_layout_folder(name):
    for text in documents(CONFIGS / "ast-grep" / name / "rules").values():
        assert not re.search(r"(?m)^files:", text)
        for globs in re.findall(r"(?m)^ignores: (.*?)(?: #.*)?$", text):
            assert json.loads(globs) == ["**/Editor/**"]


@pytest.mark.skipif(shutil.which("uvx") is None, reason="uvx is not installed")
def test_a_name_only_match_does_not_fail_the_gate(tmp_path):
    (tmp_path / "A.cs").write_text(
        "class A { void M() { var n = reader.ToInt32(); } }\n", encoding="utf-8"
    )
    config = CONFIGS / "ast-grep" / "cs-hazards" / "sgconfig.yml"
    result = subprocess.run(
        [*AST_GREP, "scan", "--config", str(config), "."],
        cwd=tmp_path,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert "coreclr-intptr-toint32" in result.stdout
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.skipif(
    shutil.which("task") is None or shutil.which("uvx") is None,
    reason="task or uvx is not installed",
)
def test_file_scan_with_sets_ignores_the_other_sets_suppressions(tmp_path):
    (tmp_path / "A.cs").write_text(
        "// ast-grep-ignore: no-gameobject-find\nclass A { }\n", encoding="utf-8"
    )
    lint = (ROOT / "taskfiles" / "lint" / "Taskfile.yml").as_posix()
    (tmp_path / "Taskfile.yml").write_text(
        f'version: "3"\nincludes:\n  lint: {{ taskfile: "{lint}" }}\n', encoding="utf-8"
    )
    result = subprocess.run(
        ["task", "lint:sg:file", "F=A.cs", "LINT_SG_SETS=cs-hazards cs-policy"],
        cwd=tmp_path,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "unused-suppression" not in output
