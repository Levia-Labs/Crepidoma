import json
import random

import asset_shader_parse as sp

SHADER = """
Shader "Game/Leaf" {
  Properties {
    [HDR] _Tint ("Tint", Color) = (1,1,1,1)
    _Amount ("W", Float) = 1
  }
  SubShader {
    Tags { "Queue"="AlphaTest" "RenderType"="TransparentCutout" }
    Pass { Tags { "LightMode"="UniversalForward" }
      // #pragma multi_compile _ _NOPE
      #pragma shader_feature_local _ _ALPHATEST_ON
      #include "Common.hlsl"
      #include "Packages/x/Core.hlsl"
    }
    Pass { }
  }
}
"""


def test_hlsl_row_follows_the_include_chain():
    texts = {"Assets/S/Common.hlsl": "#pragma multi_compile _ _FOG\nfloat billboard;\n"}
    row = sp.hlsl_row("Assets/S/Leaf.shader", SHADER, "hand HLSL", texts, ("billboard", "Amount"))
    assert row["passes"] == ["UniversalForward", "Default"]
    assert row["includes"] == ["Assets/S/Common.hlsl"]
    assert row["package_includes"] == ["Core.hlsl"]
    assert row["properties"] == ["_Tint", "_Amount"]
    assert row["keywords"] == ["_ALPHATEST_ON", "_FOG"]
    assert row["surface"] == "opaque+cutout"
    assert row["words"] == ["Amount", "billboard"]
    assert sp.hlsl_row("Assets/a.shader", SHADER, "hand HLSL", {})["words"] == []


def test_graph_row_reads_the_object_stream():
    objects = [
        {"m_Type": "x.Vector1ShaderProperty", "m_Name": "Amount"},
        {"m_Type": "x.UniversalTarget", "m_SurfaceType": 1},
        {"m_Type": "x.Node", "m_FunctionSource": "c" * 32},
    ]
    text = "\n\n".join(json.dumps(o) for o in objects)
    row = sp.graph_row("Assets/g.shadergraph", text, {"c" * 32: "Assets/f.hlsl"})
    assert row["properties"] == ["Amount"]
    assert row["surface"] == "transparent"
    assert row["includes"] == ["Assets/f.hlsl"]


def test_parsers_survive_arbitrary_text():
    rng = random.Random(5)  # noqa: S311
    atoms = ['"', "/*", "*/", "//", "\n", "{", "}", "Pass ", "#include ", "Properties", "x", " "]
    for _ in range(500):
        text = "".join(rng.choice(atoms) for _ in range(rng.randint(0, 60)))
        assert sp.strip_comments(text).count('"') <= text.count('"')
        row = sp.hlsl_row("Assets/a.shader", text, "hand HLSL", {})
        assert row["lines"] <= text.count("\n") + 1
        assert sp.graph_row("Assets/a.shadergraph", text, {})["includes"] == []
