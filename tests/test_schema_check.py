"""Config files against a JSON Schema subset: unknown keywords are errors, no file is no pass."""

import json
import random
from pathlib import Path

import pytest
import schema_check
import schema_rules

SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",  # scrub:allow schema URL
    "type": "object",
    "required": ["name", "levels"],
    "additionalProperties": False,
    "properties": {
        "name": {"type": "string", "minLength": 1, "pattern": "^[a-z]+$"},
        "levels": {"type": "array", "items": {"$ref": "#/$defs/level"}, "uniqueItems": True},
        "mode": {"enum": ["a", "b", 1]},
    },
    "$defs": {"level": {"type": "integer", "minimum": 0, "exclusiveMaximum": 10}},
}


def problems(instance: object, schema: object = SCHEMA) -> list[str]:
    schema_rules.check_schema(schema)
    return schema_rules.validate(instance, schema)


def test_a_valid_instance_has_no_problems():
    assert problems({"name": "game", "levels": [0, 9, 2.0], "mode": 1}) == []


@pytest.mark.parametrize(
    "instance,where",
    [
        ({"levels": []}, "$: missing 'name'"),
        ({"name": "", "levels": []}, "$.name"),
        ({"name": "A", "levels": []}, "$.name"),
        ({"name": "a", "levels": [10]}, "$.levels[0]"),
        ({"name": "a", "levels": [True]}, "$.levels[0]"),
        ({"name": "a", "levels": [1.5]}, "$.levels[0]"),
        ({"name": "a", "levels": [1, 1.0]}, "$.levels"),
        ({"name": "a", "levels": [], "mode": True}, "$.mode"),
        ({"name": "a", "levels": [], "extra": 1}, "$.extra"),
        ([], "$: expected object"),
    ],
)
def test_problems_name_the_place(instance, where):
    assert any(line.startswith(where) for line in problems(instance))


@pytest.mark.parametrize(
    "schema,instance,count",
    [
        ({"anyOf": [{"type": "string"}, {"type": "null"}]}, None, 0),
        ({"anyOf": [{"type": "string"}, {"type": "null"}]}, 1, 1),
        ({"oneOf": [{"type": "integer"}, {"minimum": 0}]}, 1, 1),
        ({"allOf": [{"type": "integer"}, {"maximum": 0}]}, 1, 1),
        ({"not": {"const": 1}}, 1, 1),
        ({"type": ["string", "null"]}, "x", 0),
        ({"propertyNames": {"maxLength": 1}, "maxProperties": 1}, {"ab": 1, "c": 2}, 2),
        ({"additionalProperties": {"type": "string"}, "minProperties": 2}, {"a": 1}, 2),
        ({"items": False, "maxItems": 0}, [1], 2),
        (False, 1, 1),
        ({"properties": {"next": {"$ref": "#"}}, "type": "object"}, {"next": {"next": 1}}, 1),
    ],
)
def test_combinators(schema, instance, count):
    assert len(problems(instance, schema)) == count


@pytest.mark.parametrize(
    "schema",
    [
        {"requried": []},
        {"format": "email"},
        {"properties": {"a": {"multipleOf": 2}}},
        {"$defs": {"unused": {"typ": "string"}}},
        {"anyOf": [True, {"dependentRequired": {}}]},
        {"type": "float"},
        {"required": "name"},
        {"minLength": -1},
        {"pattern": "("},
        {"items": [{"type": "string"}]},
        {"exclusiveMinimum": True},
        {"$ref": "other.json#/x"},
        {"$ref": "#/$defs/missing"},
        {"$ref": "#/required", "required": []},
        {"anyOf": []},
        [],
    ],
)
def test_unsupported_or_malformed_schemas_are_errors(schema):
    with pytest.raises(schema_rules.SchemaError):
        schema_rules.check_schema(schema)


def test_a_reference_that_never_advances_is_an_error():
    with pytest.raises(schema_rules.SchemaError, match="circular"):
        problems(1, {"$ref": "#/$defs/a", "$defs": {"a": {"$ref": "#/$defs/a"}}})


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize("folder", [".", "deploy/my config ☃"])
def test_checks_json_and_toml(tmp_path, monkeypatch, capsys, folder):
    monkeypatch.chdir(tmp_path)
    base = tmp_path / folder
    write(base / "s.json", json.dumps(SCHEMA))
    write(base / "ok.json", '{"name": "game", "levels": [1]}')
    write(base / "bad.toml", 'name = "game"\nlevels = [99]\n')
    assert schema_check.main(["--schema", f"{folder}/s.json", f"{folder}/ok.json"]) == 0
    assert "1 file checked, 0 problems" in capsys.readouterr().out
    assert schema_check.main(["--schema", f"{folder}/s.json", f"{folder}/bad.toml"]) == 1
    assert "$.levels[0]" in capsys.readouterr().out


def test_the_config_lists_the_checks(tmp_path, monkeypatch, capsys):
    write(tmp_path / "s.json", '{"type": "object"}')
    write(tmp_path / "conf" / "a.json", "{}")
    table = '[schema]\nchecks = [{schema = "s.json", files = ["conf/*.json"]}]\n'
    write(tmp_path / "crepidoma.toml", table)
    monkeypatch.chdir(tmp_path / "conf")
    assert schema_check.main([]) == 0
    write(tmp_path / "crepidoma.toml", table.replace("conf/*.json", 'conf/*.json", "gone/*'))
    assert schema_check.main([]) == 1
    assert "gone/* matches no file" in capsys.readouterr().out


@pytest.mark.parametrize(
    "text", ['{"a": 1, "a": 2}', "{", "[NaN]", "", "[" * 100_000], ids=list("abcde")
)
def test_broken_files_are_findings(tmp_path, monkeypatch, text):
    monkeypatch.chdir(tmp_path)
    write(tmp_path / "s.json", "{}")
    write(tmp_path / "c.json", text)
    assert schema_check.main(["--schema", "s.json", "c.json"]) == 1


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["c.json"],
        ["--schema", "s.json"],
        ["--schema", "gone.json", "c.json"],
        ["--schema", "typo.json", "c.json"],
        ["--schema", "s.json", "c.yaml"],
    ],
)
def test_usage_errors(tmp_path, monkeypatch, argv):
    monkeypatch.chdir(tmp_path)
    for name, text in (("s.json", "{}"), ("typo.json", '{"tpye": "x"}'), ("c.json", "{}")):
        write(tmp_path / name, text)
    write(tmp_path / "c.yaml", "a: 1")
    assert schema_check.main(argv) == 2


def test_values_are_not_echoed(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    write(tmp_path / "s.json", '{"additionalProperties": {"type": "integer"}}')
    write(tmp_path / "c.json", '{"token": "hunter-two"}')
    assert schema_check.main(["--schema", "s.json", "c.json"]) == 1
    assert "hunter-two" not in capsys.readouterr().out


def random_value(pick: random.Random, depth: int = 0) -> object:
    leaves = [None, True, 0, -3, 1.5, "", "ż"]
    if depth > 2 or pick.random() < 0.5:
        return pick.choice(leaves)
    items = [random_value(pick, depth + 1) for _ in range(pick.randint(0, 3))]
    return items if pick.random() < 0.5 else {f"k{i}": v for i, v in enumerate(items)}


@pytest.mark.parametrize("seed", range(50))
def test_a_value_matches_its_own_const_and_never_its_negation(seed):
    value = random_value(random.Random(seed))  # noqa: S311
    assert problems(value, {"const": value}) == []
    assert problems(value, {"not": {"const": value}})
