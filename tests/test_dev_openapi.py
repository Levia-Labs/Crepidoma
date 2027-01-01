"""dev:openapi: operations added, removed and changed against the committed copy."""

import json

import dev_http
import dev_openapi
import pytest


def schema(paths, components=None, **extra):
    return {"openapi": "3.1.0", "paths": paths, "components": components or {}, **extra}


def ref(name):
    return {"responses": {"200": {"$ref": f"#/components/schemas/{name}"}}}


BASE = schema(
    {"/items": {"get": ref("Item"), "post": {}}, "/old": {"get": {}}},
    {"schemas": {"Item": {"type": "object"}}},
)


@pytest.fixture(params=["", "api docs/v1"])
def project(request, tmp_path, monkeypatch):
    (tmp_path / ".git").mkdir()
    folder = tmp_path / request.param
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "committed.json").write_text(json.dumps(BASE), encoding="utf-8")
    monkeypatch.chdir(folder)
    return folder


def live(folder, data):
    (folder / "live.json").write_text(json.dumps(data), encoding="utf-8")
    return ["--schema", "live.json", "--committed", "committed.json"]


def test_same_operations_pass(project, capsys):
    assert dev_openapi.main(live(project, BASE)) == 0
    assert "openapi: no drift (3 operations)" in capsys.readouterr().out


def test_added_removed_and_changed_through_a_ref(project, capsys):
    new = schema(
        {"/items": {"get": ref("Item"), "post": {}}, "/new\u017c": {"put": {}}},
        {"schemas": {"Item": {"type": "array"}}},
    )
    assert dev_openapi.main(live(project, new)) == 1
    out = capsys.readouterr().out
    assert "added PUT /new\u017c" in out and "removed GET /old" in out
    assert "changed GET /items" in out and "POST" not in out


def test_path_parameters_and_global_security_count(project):
    ops = dev_openapi.operations(schema({"/a": {"get": {}}}))
    shared = schema({"/a": {"parameters": [{"name": "q"}], "get": {}}})
    secured = schema({"/a": {"get": {}}}, security=[{"key": []}])
    assert dev_openapi.operations(shared) != ops != dev_openapi.operations(secured)


def test_recursive_refs_terminate():
    node = {"properties": {"next": {"$ref": "#/components/schemas/Node"}}}
    data = schema({"/n": {"get": ref("Node")}}, {"schemas": {"Node": node}})
    assert list(dev_openapi.operations(data)) == [("GET", "/n")]


def test_url_schema_is_fetched(project, capsys):
    body = json.dumps(BASE).encode()
    fetch = lambda url, **_: dev_http.Response(200, "application/json", body)  # noqa: E731
    argv = ["--schema", "http://example.com/openapi.json", "--committed", "committed.json"]
    assert dev_openapi.main(argv, fetch=fetch) == 0


@pytest.mark.parametrize("status, code", [(0, 3), (500, 1)])
def test_unreachable_schema_is_not_a_pass(project, status, code):
    fetch = lambda url, **_: dev_http.Response(status)  # noqa: E731
    argv = ["--schema", "http://example.com/s", "--committed", "committed.json"]
    assert dev_openapi.main(argv, fetch=fetch) == code


@pytest.mark.parametrize("data", [schema({}), {"hello": 1}, [], "text"])
def test_a_schema_without_operations_is_not_a_pass(project, data):
    (project / "committed.json").write_text(json.dumps(data), encoding="utf-8")
    assert dev_openapi.main(live(project, data)) == 2


def test_everything_removed_is_drift(project):
    assert dev_openapi.main(live(project, schema({}))) == 1


def test_config_and_missing_input(project, capsys):
    assert dev_openapi.main([]) == 2
    assert "--schema" in capsys.readouterr().err
    (project / "live.json").write_text(json.dumps(BASE), encoding="utf-8")
    top = project
    while not (top / ".git").is_dir():
        top = top.parent
    folder = project.relative_to(top).as_posix()
    prefix = "" if folder == "." else f"{folder}/"
    (top / "crepidoma.toml").write_text(
        f'[dev.openapi]\nschema = "{prefix}live.json"\ncommitted = "{prefix}committed.json"\n',
        encoding="utf-8",
    )
    assert dev_openapi.main([]) == 0


def test_yaml_is_refused(project, capsys):
    (project / "live.yaml").write_text("openapi: 3.0.0\n", encoding="utf-8")
    assert dev_openapi.main(["--schema", "live.yaml", "--committed", "committed.json"]) == 2
    assert "JSON" in capsys.readouterr().err


@pytest.mark.parametrize("target", ["Cat", "#/components/schemas/Cat"])
def test_a_discriminator_mapping_is_followed(target):
    pet = {"oneOf": [], "discriminator": {"propertyName": "kind", "mapping": {"cat": target}}}
    old = {"schemas": {"Pet": pet, "Cat": {"type": "object"}}}
    new = {"schemas": {"Pet": pet, "Cat": {"type": "string"}}}
    paths = {"/pets": {"get": ref("Pet")}}
    before = dev_openapi.operations(schema(paths, old))
    assert before != dev_openapi.operations(schema(paths, new))


def item_ref(target):
    return {"/a": {"$ref": target}}


def test_a_path_item_given_as_ref_is_resolved(project, capsys):
    items = {"pathItems": {"A B": {"get": {}}, "Alias": {"$ref": "#/components/pathItems/A%20B"}}}
    data = schema(item_ref("#/components/pathItems/Alias"), items)
    assert list(dev_openapi.operations(data)) == [("GET", "/a")]
    (project / "committed.json").write_text(json.dumps(schema({})), encoding="utf-8")
    assert dev_openapi.main(live(project, data)) == 1
    assert "added GET /a" in capsys.readouterr().out


@pytest.mark.parametrize(
    "target", ["#/components/pathItems/None", "other.json#/paths/a", "#/components/pathItems/L"]
)
def test_an_unresolvable_path_item_is_an_error(project, capsys, target):
    loop = {"pathItems": {"L": {"$ref": "#/components/pathItems/L"}}}
    assert dev_openapi.main(live(project, schema(item_ref(target), loop))) == 2
    assert "/a" in capsys.readouterr().err


KEY = {"type": "apiKey", "in": "header", "name": "X-Key"}


def secured(schemes=None, top=None, own=None):
    operation = {} if own is None else {"security": own}
    extra = {} if top is None else {"security": top}
    return schema({"/a": {"get": operation}}, {"securitySchemes": schemes or {"key": KEY}}, **extra)


@pytest.mark.parametrize(
    "old, new, wanted",
    [
        (secured(), secured({"key": KEY | {"in": "query"}}), ["changed securityScheme key"]),
        (
            secured(top=[{"key": []}]),
            secured({"key": KEY | {"name": "Y"}}, top=[{"key": []}]),
            ["changed securityScheme key", "changed GET /a"],
        ),
        (secured(), secured({"key": KEY, "b": KEY}), ["added securityScheme b"]),
        (secured(), secured(top=[{"key": []}]), ["changed security global", "changed GET /a"]),
        (
            secured(top=[{"key": []}], own=[]),
            secured(top=[], own=[]),
            ["changed security global"],
        ),
        (secured(), secured(own=[{"key": []}]), ["changed GET /a"]),
    ],
)
def test_security_changes_are_drift(project, capsys, old, new, wanted):
    (project / "committed.json").write_text(json.dumps(old), encoding="utf-8")
    assert dev_openapi.main(live(project, new)) == 1
    out = capsys.readouterr().out
    assert [line for line in out.splitlines() if not line.startswith("openapi:")] == wanted


def test_absent_and_empty_security_are_the_same(project, capsys):
    (project / "committed.json").write_text(json.dumps(secured()), encoding="utf-8")
    assert dev_openapi.main(live(project, secured(top=[]))) == 0
    assert "no drift (1 operations)" in capsys.readouterr().out
