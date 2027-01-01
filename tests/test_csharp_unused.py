"""csharp:unused:check: staged deletions, strings, asset references and what cannot be judged."""

from __future__ import annotations

import subprocess

import csharp_decls
import csharp_unused
import pytest

GUID = "0123456789abcdef0123456789abcdef"
WIDGET = """namespace Game.Things
{
    public class Widget
    {
        public int Size;
        public void OnPressed() { }
        private void Hidden() { }
    }

    public static class Extensions
    {
        public static int Doubled(this int value) => value * 2;
    }
}
"""
# (project folder inside the repo, source folder inside the project)
LAYOUTS = [("", "Assets/Code"), ("apps/My Client", "Assets/Über Stuff")]


def put(root, rel, text=""):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def git(root, *args):
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "-C", str(root), *identity, *args], check=True, capture_output=True)


@pytest.fixture(params=LAYOUTS, ids=["root", "nested"])
def project(request, tmp_path, monkeypatch):
    folder, source = request.param
    root = tmp_path / "repo" / folder
    put(root, "ProjectSettings/ProjectVersion.txt")
    put(root, "ProjectSettings/EditorSettings.asset", "  m_SerializationMode: 2\n")
    put(root, f"{source}/Widget.cs", WIDGET)
    put(root, f"{source}/Widget.cs.meta", f"guid: {GUID}\n")
    git(tmp_path / "repo", "init", "-q")
    monkeypatch.chdir(tmp_path / "repo")

    def commit(*delete):
        git(root, "add", "-A")
        git(root, "commit", "-qm", "x")
        for name in delete:
            git(root, "rm", "-q", f"{source}/{name}")

    root_args = ["--project", folder or "."]
    return root, source, commit, root_args


def check(capsys, *args):
    code = csharp_unused.main(list(args))
    out = capsys.readouterr()
    return code, out.out + out.err


def test_unused_deletion_passes_and_counts_what_it_read(project, capsys):
    _, _, commit, args = project
    commit("Widget.cs")

    code, out = check(capsys, *args)

    assert code == 0, out
    assert "no use found by text search; checked 2 types and 4 members of 1 removed files" in out


def test_type_in_code_and_extension_call_are_uses(project, capsys):
    root, source, commit, args = project
    put(root, f"{source}/Shelf.cs", "class Shelf\n{\n    Game.Things.Widget w;\n}\n")
    put(root, f"{source}/Calc.cs", "using Game.Things;\nclass Calc { int A() => 2.Doubled(); }\n")
    commit("Widget.cs")

    code, out = check(capsys, *args)

    assert code == 1
    assert f"{source}/Shelf.cs:3: Widget in code" in out
    assert f"{source}/Calc.cs:2: Doubled in code" in out


@pytest.mark.parametrize(
    "line",
    [
        'Type.GetType("Game.Things.Widget, Game");',
        'SendMessage("OnPressed");',
        'Invoke("Hidden", 1f);',
    ],
)
def test_names_in_strings_are_uses(project, capsys, line):
    root, source, commit, args = project
    put(root, f"{source}/Shelf.cs", f"class Shelf {{ void A() {{ {line} }} }}\n")
    commit("Widget.cs")

    code, out = check(capsys, *args)

    assert code == 1
    assert "in a string" in out


def test_guid_and_event_in_assets_are_uses(project, capsys):
    root, _, commit, args = project
    prefab = (
        f"  m_Script: {{fileID: 11500000, guid: {GUID}, type: 3}}\n"  # scrub:allow Unity fileID
        "  m_MethodName: OnPressed\n"
    )
    put(root, "Assets/Things.prefab", prefab)
    put(root, "Assets/link.xml", '<linker><type fullname="Game.Things.Widget"/></linker>\n')
    commit("Widget.cs", "Widget.cs.meta")

    code, out = check(capsys, *args)

    assert code == 1
    assert "Assets/Things.prefab:1: Widget script GUID" in out
    assert "Assets/Things.prefab:2: OnPressed Unity event" in out
    assert "Assets/link.xml:1: Widget in a view or data file" in out


def test_partial_part_deletion_checks_its_members(project, capsys):
    root, source, commit, args = project
    put(root, f"{source}/Box.cs", "public partial class Box\n{\n    void A() { Helper(); }\n}\n")
    put(root, f"{source}/Box.Help.cs", "public partial class Box\n{\n    void Helper() { }\n}\n")
    commit()

    code, out = check(capsys, f"{source}/Box.Help.cs", *args)

    assert code == 1
    assert f"{source}/Box.cs:3: Helper in code" in out


def test_nothing_staged_is_not_a_pass(project, capsys):
    _, _, commit, args = project
    commit()

    code, out = check(capsys, *args)

    assert code == 3
    assert "nothing checked" in out


def test_hook_git_variables_are_ignored_for_a_named_project(project, capsys, monkeypatch, tmp_path):
    _, _, commit, args = project
    commit("Widget.cs")
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "elsewhere"))

    assert check(capsys, *args)[0] == 0


@pytest.mark.parametrize("namespace", ["", "A", "A.B"])
@pytest.mark.parametrize("kind", ["class", "struct", "interface", "enum", "record"])
def test_parse_finds_every_kind_in_every_namespace_shape(namespace, kind):
    body = "Red, Green" if kind == "enum" else ""
    text = f"public {kind} Thing {{ {body} }}\n"
    wrapped = (
        [text]
        if not namespace
        else [
            f"namespace {namespace}\n{{\n{text}}}\n",
            f"namespace {namespace};\n{text}",
        ]
    )
    for source in wrapped:
        (found,) = csharp_decls.parse(source)
        assert (found.kind, found.full) == (kind, ".".join(filter(None, [namespace, "Thing"])))
