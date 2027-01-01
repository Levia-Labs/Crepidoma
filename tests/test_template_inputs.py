import json
import random
import tomllib

import pytest
import template_inputs as inputs

GOOD = {
    "title": ["Game", "Bob's Game 2", "Zażółć gęślą (demo)"],
    "slug": ["game", "my-game-2"],
    "npm-name": ["game", "my.game_2", "@scope/game"],
    "package-id": ["com.example.game", "com.example.game-tools.core_2"],
    "namespace": ["Game", "Example.Game_2"],
    "port": ["1024", "5173", "65535"],
    "unity-editor": ["6000.0.1f1", "2022.3.62f3"],
    "unity-minor": ["6000.0", "2022.3"],
}
BAD = {
    "title": [
        "",
        " Game",
        "Game ",
        'a"b',
        "a\\b",
        "a\nb",
        "<b>",
        "a${X}",
        "a`b",
        "@@name@@",
        "x" * 61,
    ],
    "slug": ["", "Game", "-game", "a b", "a/b", "a.b", "a$b"],
    "npm-name": ["", "Game", ".game", "_game", "a b", "node_modules", "@scope/", "a" * 215],
    "package-id": [
        "game",
        "com.game",
        "Com.Example.Game",
        "com..game",
        "com.example.",
        "com/example/x",
    ],
    "namespace": [
        "",
        "1Game",
        "Game.",
        "Game..Core",
        "Game-Core",
        "class",
        "Game.int",
        "CON",
        "a.nul",
    ],
    "port": ["", "80", "1023", "65536", "-1", "5e3", "5173 ", "port", "0" + "5173"],
    "unity-editor": ["6000.0", "latest", "6000.0.1"],
    "unity-minor": ["6000", "6000.0.1f1", "latest"],
}


@pytest.mark.parametrize("kind,value", [(k, v) for k, values in GOOD.items() for v in values])
def test_accepts(kind, value):
    assert inputs.check(kind, value) == value


@pytest.mark.parametrize("kind,value", [(k, v) for k, values in BAD.items() for v in values])
def test_refuses(kind, value):
    with pytest.raises(ValueError):
        inputs.check(kind, value)


def test_unknown_kind_is_refused():
    with pytest.raises(ValueError):
        inputs.check("anything", "x")


def test_whatever_is_accepted_is_safe_inside_double_quotes():
    alphabet = "aZ0 ._-'()@/\"\\<>{}$`\n\t#:%&;=ż\u0301\u202e"
    rng = random.Random(1)  # noqa: S311 - reproducible samples
    accepted = 0
    for _ in range(20000):
        value = "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 8)))
        for kind in GOOD:
            try:
                clean = inputs.check(kind, value)
            except ValueError:
                continue
            accepted += 1
            assert json.loads(f'"{clean}"') == clean
            assert tomllib.loads(f'v = "{clean}"')["v"] == clean
            assert not set(clean) & set('<>{}$`\\"\n')
    assert accepted > 100


@pytest.mark.parametrize("value", ["Acme.Assert", "Acme.Debug.Editor", "Object.Test.Random.Is"])
def test_namespaces_named_like_library_types_are_accepted(value):
    assert inputs.check("namespace", value) == value


@pytest.mark.parametrize(
    "value,reason",
    [
        ("Acme.class", "'class' is a C# keyword"),
        ("Acme.Nul", "'Nul' is a Windows device name"),
        ("Acme.1st", "'1st' is not a C# identifier"),
    ],
)
def test_a_refused_namespace_says_why(value, reason):
    with pytest.raises(ValueError, match=reason):
        inputs.check("namespace", value)
