"""csharp:graph over asmdef and csproj files: cycles, layers and rules."""

from __future__ import annotations

import json
import random

import csharp_graph
import pytest

GUID = "0123456789abcdef0123456789abcdef"


def put(root, rel, text=""):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


LAYOUTS = [
    ("", "Assets/Code", True),
    ("apps/My Client", "Assets/Über Stuff", True),
    ("tooling", "lib", False),
]


@pytest.fixture(params=LAYOUTS, ids=["root", "nested", "dotnet"])
def project(request, tmp_path, monkeypatch):
    folder, source, unity = request.param
    root = tmp_path / folder
    if unity:
        put(root, "ProjectSettings/ProjectVersion.txt")
    else:
        put(root, "Game.sln", 'Project = "A.csproj"')
    monkeypatch.chdir(tmp_path)

    def assembly(name, *refs):
        if unity:
            text = json.dumps({"name": name, "references": list(refs)})
            put(root, f"{source}/{name}/{name}.asmdef", text)
        else:
            links = "".join(
                f'<ProjectReference Include="..\\{ref}\\{ref}.csproj" />' for ref in refs
            )
            put(
                root,
                f"{source}/{name}/{name}.csproj",
                f"<Project><ItemGroup>{links}</ItemGroup></Project>",
            )

    def run(*args):
        return csharp_graph.main(["--project", folder or ".", *args])

    return assembly, run, unity


def rules(tmp_path, pattern_from, pattern_to):
    text = (
        f'[[csharp.graph.forbid]]\nfrom = "{pattern_from}"\nto = "{pattern_to}"\nwhy = "layering"\n'
    )
    put(tmp_path, "crepidoma.toml", text)


def test_layers_and_pass(project, capsys):
    assembly, run, _ = project
    assembly("Core")
    assembly("Play", "Core")
    assembly("Menu", "Play", "Core")

    assert run() == 0
    out = capsys.readouterr().out
    assert "3 assemblies, 3 references, 3 layers, 0 cycles" in out
    assert "layer 0: Core\nlayer 1: Play\nlayer 2: Menu" in out


def test_cycle_fails(project, capsys):
    assembly, run, _ = project
    assembly("A", "B")
    assembly("B", "C")
    assembly("C", "A")

    assert run() == 1
    assert "cycle: A <-> B <-> C" in capsys.readouterr().out


def test_forbidden_reference_and_json(project, capsys, tmp_path):
    assembly, run, _ = project
    assembly("Game.Core", "Game.Menu")
    assembly("Game.Menu")
    rules(tmp_path, "Game.Core*", "*.Menu")

    assert run("--json") == 1
    data = json.loads(capsys.readouterr().out)
    assert data["violations"][0].startswith("forbidden: Game.Core -> Game.Menu (layering)")
    assert data["layers"] == [["Game.Menu"], ["Game.Core"]]


@pytest.mark.parametrize(("source", "target"), [("Cor.Typo", "Core"), ("Core", "Menu.Typo")])
def test_rule_name_that_matches_no_assembly_is_an_error(project, capsys, tmp_path, source, target):
    assembly, run, _ = project
    assembly("Core")
    rules(tmp_path, source, target)
    typo = source if "Typo" in source else target

    assert run() == 2
    said = capsys.readouterr().err
    assert "forbid rule 1" in said and f"'{typo}' matches no assembly" in said


def test_unresolved_guid_is_not_a_pass_with_or_without_rules(project, capsys, tmp_path):
    assembly, run, unity = project
    if not unity:
        pytest.skip("GUID references exist only in asmdef files")
    assembly("Core", f"GUID:{GUID}")
    assert run() == 3
    rules(tmp_path, "Core", "Core")

    assert run() == 3
    assert "unresolved reference Core" in capsys.readouterr().out


def test_nothing_to_read_is_not_a_pass(project):
    _, run, _ = project

    assert run() == 3


def test_bad_rule_is_a_usage_error(project, tmp_path):
    assembly, run, _ = project
    assembly("Core")
    put(tmp_path, "crepidoma.toml", "[[csharp.graph.forbid]]\nfrom = 'Core'\n")

    assert run() == 2


@pytest.mark.parametrize("seed", range(40))
def test_layers_and_cycles_agree_on_random_graphs(seed):
    rng = random.Random(seed)  # noqa: S311 - repeatable graphs
    names = [f"N{i}" for i in range(rng.randint(1, 9))]
    graph = {n: {"refs": [m for m in names if rng.random() < 0.2]} for n in names}

    def reach(start):
        seen, todo = set(), list(graph[start]["refs"])
        while todo:
            node = todo.pop()
            if node not in seen:
                seen.add(node)
                todo += graph[node]["refs"]
        return seen

    looped = {n for n in names if n in reach(n)}
    assert {n for loop in csharp_graph.cycles(graph) for n in loop} == looped
    level = {n: at for at, layer in enumerate(csharp_graph.layers(graph)) for n in layer}
    assert set(level) == set(names)
    for name, node in graph.items():
        for ref in node["refs"]:
            assert level[ref] < level[name] or name in reach(ref)
