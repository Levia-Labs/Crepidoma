import random
import xml.etree.ElementTree as ET

import unity_csproj as csproj

PROJECT = """<Project>
  <ItemGroup>
    <Analyzer Include="Library/PackageCache/gone@1/a.dll" />
    <Reference Include="UnityEngine">
      <HintPath>Library/Engine.dll</HintPath>
    </Reference>
    <Reference Include="Stale">
      <HintPath>Library/PackageCache/gone@1/Stale.dll</HintPath>
    </Reference>
  </ItemGroup>
  <ItemGroup>
    <Compile Include="Assets/Old.cs" />
  </ItemGroup>
  <ItemGroup>
    <ProjectReference Include="Game.Core.csproj">
      <Name>Game.Core</Name>
    </ProjectReference>
  </ItemGroup>
</Project>
"""


def test_render_replaces_sources_and_project_references():
    text = csproj.render(PROJECT, ["p/New.cs"], {"Game.Core": "out/Game.Core.dll"})
    assert '<Compile Include="p/New.cs" />' in text
    assert "Old.cs" not in text and "ProjectReference" not in text
    assert "<HintPath>out/Game.Core.dll</HintPath>" in text
    assert csproj.project_references(PROJECT) == {"Game.Core"}


def test_missing_references_are_dropped_and_the_rest_made_absolute(tmp_path):
    engine = tmp_path / "Library" / "Engine.dll"
    engine.parent.mkdir()
    engine.write_text("", encoding="utf-8")
    text, gone = csproj.fix_paths(PROJECT, tmp_path)
    assert gone == ["a.dll", "Stale.dll"]
    assert f"<HintPath>{engine}</HintPath>" in text
    assert "gone@1" not in text


def test_other_files_beside_the_project_are_pointed_back_at(tmp_path):
    (tmp_path / "rules.txt").write_text("", encoding="utf-8")
    text, gone = csproj.fix_paths(
        '<AdditionalFiles Include="rules.txt" />\n<EditorConfigFiles Include="no.cfg" />', tmp_path
    )
    assert str(tmp_path / "rules.txt") in text and gone == ["no.cfg"]


def test_errors_are_short_and_unique():
    line = "p/A.cs(1,2): error CS0103: nope [p/Temp/Game.csproj]"
    output = f"{line}\n  {line}\nBuild FAILED.\n"
    assert csproj.parse_errors(output) == ["p/A.cs(1,2): error CS0103: nope"]


def test_any_source_path_survives_as_valid_xml():
    rng = random.Random(9)  # noqa: S311
    alphabet = "ab &<>\"'\\/."
    for _ in range(200):
        sources = ["x" + "".join(rng.choice(alphabet) for _ in range(8)) for _ in range(3)]
        root = ET.fromstring(csproj.render(PROJECT, sources, {}))  # noqa: S314
        assert [e.get("Include") for e in root.iter("Compile")] == sources
