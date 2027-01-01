import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SETS_DIR = ROOT / "configs" / "ast-grep"
SETS = ("route-not-lazy", "raw-palette-class")
AST_GREP = ("uvx", "--from", "ast-grep-cli==0.51.0", "ast-grep")
needs_uvx = pytest.mark.skipif(shutil.which("uvx") is None, reason="uvx is not installed")

APP = """import { createBrowserRouter } from "react-router";
import Home from "./pages/home";

export const router = createBrowserRouter([{ path: "/", element: <Home /> }]);
export const Banner = () => <div className="bg-red-500 p-2" />;
"""


def scan(config: Path, folder: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [*AST_GREP, "scan", "--config", str(config), "--report-style", "short", str(folder)],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


@pytest.mark.parametrize("name", SETS)
def test_rules_have_examples_and_stay_opt_in(name):
    folder = SETS_DIR / name
    rules = sorted(p.stem for p in (folder / "rules").glob("*.yml"))
    assert rules == [name, f"{name}-ts"]
    for rule in rules:
        text = (folder / "tests" / f"{rule}-test.yml").read_text(encoding="utf-8")
        assert re.search(rf"(?m)^id: {rule}$", text)
        for key in ("valid", "invalid"):
            block = re.search(rf"(?ms)^{key}:\n(.*?)(?=^\w|\Z)", text)
            assert block and len(re.findall(r"(?m)^  - ", block[1])) >= 2
    assert name not in (ROOT / "configs" / "sgconfig.yml").read_text(encoding="utf-8")


@needs_uvx
@pytest.mark.parametrize("name", SETS)
def test_rules_match_their_examples(name):
    config = SETS_DIR / name / "sgconfig.yml"
    result = subprocess.run(
        [*AST_GREP, "test", "--config", str(config), "--skip-snapshot-tests"],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@needs_uvx
@pytest.mark.parametrize("project", ("", "web apps/shop ui"))
@pytest.mark.parametrize("name", SETS)
def test_sets_scan_script_and_typescript_files(tmp_path, name, project):
    folder = tmp_path / project / "code"
    folder.mkdir(parents=True)
    for suffix in ("tsx", "jsx"):
        (folder / f"app.{suffix}").write_text(APP, encoding="utf-8")
    result = scan(SETS_DIR / name / "sgconfig.yml", tmp_path)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "app.tsx" in result.stdout and "app.jsx" in result.stdout


@needs_uvx
@pytest.mark.parametrize(
    "name,util,rule",
    [
        ("raw-palette-class", "palette-exempt", "regex: ^bg-red-500 p-2$"),
        ("route-not-lazy", "local-module", "regex: app-pages/"),
    ],
)
def test_a_project_replaces_a_setting_with_its_own_util(tmp_path, name, util, rule):
    (tmp_path / "code").mkdir()
    (tmp_path / "code" / "app.tsx").write_text(APP, encoding="utf-8")
    (tmp_path / "my-utils").mkdir()
    for suffix, language in (("", "tsx"), ("-ts", "typescript")):
        text = f"id: {util}{suffix}\nlanguage: {language}\nrule:\n  {rule}\n"
        (tmp_path / "my-utils" / f"setting{suffix}.yml").write_text(text, encoding="utf-8")
    shutil.copytree(SETS_DIR / name / "rules", tmp_path / "shared-rules")
    config = tmp_path / "sgconfig.yml"
    config.write_text("ruleDirs: [shared-rules]\nutilDirs: [my-utils]\n", encoding="utf-8")
    result = scan(config, tmp_path / "code")
    assert result.returncode == 0, result.stdout + result.stderr


@needs_uvx
@pytest.mark.skipif(shutil.which("task") is None, reason="task is not installed")
def test_lint_sg_takes_both_sets(tmp_path):
    include = f'version: "3"\nincludes:\n  lint: {(ROOT / "taskfiles" / "lint").as_posix()}\n'
    (tmp_path / "Taskfile.yml").write_text(include, encoding="utf-8")
    (tmp_path / "app.tsx").write_text(APP, encoding="utf-8")
    result = subprocess.run(
        ["task", "lint:sg:file", "F=app.tsx", f"LINT_SG_SETS={' '.join(SETS)}"],
        cwd=tmp_path,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode != 0, result.stdout + result.stderr
    for name in SETS:
        assert name in result.stdout, result.stdout + result.stderr


@needs_uvx
@pytest.mark.parametrize("name", SETS)
def test_test_spec_and_story_files_are_left_out(tmp_path, name):
    folder = tmp_path / "web app" / "code"
    (folder / "__tests__").mkdir(parents=True)
    names = [
        f"app.{kind}.{ext}"
        for kind in ("test", "spec", "stories", "story")
        for ext in ("tsx", "js")
    ]
    for file in [*names, "__tests__/app.tsx"]:
        (folder / file).write_text(APP, encoding="utf-8")
    config = SETS_DIR / name / "sgconfig.yml"
    result = scan(config, tmp_path)
    assert result.returncode == 0 and not result.stdout.strip(), result.stdout + result.stderr
    (folder / "latest.tsx").write_text(APP, encoding="utf-8")
    assert "latest.tsx" in scan(config, tmp_path).stdout


@needs_uvx
@pytest.mark.skipif(shutil.which("task") is None, reason="task is not installed")
@pytest.mark.parametrize("suffix", ["ts", "tsx", "js", "jsx"])
def test_a_set_suppression_is_not_reported_as_unused(tmp_path, suffix):
    include = f'version: "3"\nincludes:\n  lint: {(ROOT / "taskfiles" / "lint").as_posix()}\n'
    (tmp_path / "Taskfile.yml").write_text(include, encoding="utf-8")
    rule = "raw-palette-class-ts" if suffix == "ts" else "raw-palette-class"
    source = f'// ast-grep-ignore: {rule}\nexport const c = "bg-red-500";\n'
    (tmp_path / f"app.{suffix}").write_text(source, encoding="utf-8")
    result = subprocess.run(
        ["task", "lint:sg:file", f"F=app.{suffix}", "LINT_SG_SETS=raw-palette-class"],
        cwd=tmp_path,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "unused-suppression" not in result.stdout + result.stderr


# A type assertion that the TSX parser reads as an opening tag, hiding what follows.
ASSERTION = {
    "raw-palette-class": 'const a = <string>value;\nexport const c = "bg-red-500";\n',
    "route-not-lazy": (
        'import Home from "./pages/home";\nconst a = <string>value;\n'
        'export const routes = [{ path: "/", Component: Home }];\n'
    ),
}


@needs_uvx
@pytest.mark.parametrize("name", SETS)
def test_a_type_assertion_hides_nothing_in_a_ts_file(tmp_path, name):
    (tmp_path / "app.ts").write_text(ASSERTION[name], encoding="utf-8")
    result = scan(SETS_DIR / name / "sgconfig.yml", tmp_path)
    assert result.returncode == 1 and f"[{name}-ts]" in result.stdout, result.stdout + result.stderr


def test_the_two_palette_rules_differ_only_by_language():
    folder = SETS_DIR / "raw-palette-class" / "rules"
    tsx = (folder / "raw-palette-class.yml").read_text(encoding="utf-8")
    ts = (folder / "raw-palette-class-ts.yml").read_text(encoding="utf-8")
    same = ts.replace("-ts\n", "\n").replace("class-ts`", "class`")
    assert same.replace("language: typescript", "language: tsx") == tsx
