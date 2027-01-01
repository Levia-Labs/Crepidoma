"""Validate a value against a JSON Schema subset; a keyword outside it is an error.

Usage: from schema_rules import SchemaError, check_schema, validate
`$ref` reaches into the same document only; `pattern` is a Python regular expression.
"""

import re

ANNOTATIONS = "$schema $id $comment title description default examples deprecated"
TYPES = ("null", "boolean", "object", "array", "number", "string", "integer")
SUBSCHEMA = ("additionalProperties", "propertyNames", "items", "not")
SUBSCHEMA_MAP = ("properties", "$defs", "definitions")
SUBSCHEMA_LIST = ("allOf", "anyOf", "oneOf")
COUNTS = ("minLength", "maxLength", "minItems", "maxItems", "minProperties", "maxProperties")
NUMBERS = ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum")
KNOWN = {*ANNOTATIONS.split(), *SUBSCHEMA, *SUBSCHEMA_MAP, *SUBSCHEMA_LIST, *COUNTS, *NUMBERS}
KNOWN |= {"type", "enum", "const", "required", "uniqueItems", "pattern", "$ref"}


class SchemaError(ValueError):
    """The schema itself cannot be applied. Exit code 2."""


def is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def type_of(value: object) -> str:
    kinds = {type(None): "null", bool: "boolean", dict: "object", list: "array", str: "string"}
    if is_number(value):
        return "integer" if isinstance(value, int) or value.is_integer() else "number"
    return kinds.get(type(value), type(value).__name__)


def equal(one: object, other: object) -> bool:
    """JSON equality: true is not 1, while 1 is 1.0."""
    if is_number(one) and is_number(other):
        return one == other
    if type(one) is not type(other):
        return False
    if isinstance(one, list):
        return len(one) == len(other) and all(map(equal, one, other))
    if isinstance(one, dict):
        return one.keys() == other.keys() and all(equal(v, other[k]) for k, v in one.items())
    return one == other


def keyword_fits(key: str, value: object) -> bool:
    if key == "type":
        listed = value if isinstance(value, list) else [value]
        return bool(listed) and all(item in TYPES for item in listed)
    if key == "required":
        return isinstance(value, list) and all(isinstance(item, str) for item in value)
    if key in COUNTS:
        return type(value) is int and value >= 0
    if key in NUMBERS:
        return is_number(value)
    if key == "enum":
        return isinstance(value, list) and bool(value)
    if key == "uniqueItems":
        return isinstance(value, bool)
    if key in ("pattern", "$ref"):
        return isinstance(value, str)
    if key in SUBSCHEMA_MAP:
        return isinstance(value, dict)
    if key in SUBSCHEMA_LIST:
        return isinstance(value, list) and bool(value)
    return True


def check_schema(schema: object) -> None:
    """Raise SchemaError for any unknown or malformed keyword anywhere, used or not."""
    seen: set[str] = set()
    refs: list[str] = []

    def walk(node: object, pointer: str) -> None:
        seen.add(pointer)
        if isinstance(node, bool):
            return
        if not isinstance(node, dict):
            raise SchemaError(f"{pointer}: a schema must be an object or a boolean")
        for key, value in node.items():
            if key not in KNOWN:
                raise SchemaError(f"{pointer}: unsupported keyword {key!r}")
            if not keyword_fits(key, value):
                raise SchemaError(f"{pointer}: malformed {key!r}")
            step = f"{pointer}/{key}"
            if key in SUBSCHEMA:
                walk(value, step)
            elif key in SUBSCHEMA_MAP:
                for name, sub in value.items():
                    walk(sub, f"{step}/{name.replace('~', '~0').replace('/', '~1')}")
            elif key in SUBSCHEMA_LIST:
                for index, sub in enumerate(value):
                    walk(sub, f"{step}/{index}")
            elif key == "$ref":
                refs.append(value)
            elif key == "pattern":
                try:
                    re.compile(value)
                except re.error as error:
                    raise SchemaError(f"{pointer}: bad pattern: {error}") from error

    walk(schema, "#")
    for ref in refs:
        if ref not in seen:
            raise SchemaError(f"$ref {ref!r} names no schema in this document")


def resolve(root: object, ref: str) -> object:
    node = root
    for part in ref.split("/")[1:]:
        part = part.replace("~1", "/").replace("~0", "~")
        node = node[int(part)] if isinstance(node, list) else node[part]
    return node


def validate(instance: object, schema: object) -> list[str]:
    """Problems as `$.path: reason`; instance values are never echoed. Run check_schema first."""
    active: set[tuple[str, str]] = set()

    def visit(value: object, node: object, path: str) -> list[str]:
        if isinstance(node, bool):
            return [] if node else [f"{path}: not allowed"]
        found: list[str] = []
        if ref := node.get("$ref"):
            if (ref, path) in active:
                raise SchemaError(f"circular $ref {ref!r}")
            active.add((ref, path))
            found += visit(value, resolve(schema, ref), path)
            active.discard((ref, path))
        kind = type_of(value)
        wanted = node.get("type")
        if wanted:
            listed = wanted if isinstance(wanted, list) else [wanted]
            if kind not in listed and not (kind == "integer" and "number" in listed):
                return [*found, f"{path}: expected {' or '.join(listed)}, got {kind}"]
        if "const" in node and not equal(value, node["const"]):
            found.append(f"{path}: not the required constant")
        if "enum" in node and not any(equal(value, item) for item in node["enum"]):
            found.append(f"{path}: not one of {node['enum']!r:.80}")
        found += sized(value, node, path)
        if isinstance(value, dict):
            found += [f"{path}: missing {k!r}" for k in node.get("required", []) if k not in value]
            known = node.get("properties", {})
            for key, item in value.items():
                here = f"{path}.{key}"
                if "propertyNames" in node and visit(key, node["propertyNames"], here):
                    found.append(f"{here}: the name is not allowed")
                sub = known[key] if key in known else node.get("additionalProperties", True)
                found += visit(item, sub, here)
        if isinstance(value, list):
            for index, item in enumerate(value):
                found += visit(item, node.get("items", True), f"{path}[{index}]")
            if node.get("uniqueItems") and any(
                equal(a, b) for i, a in enumerate(value) for b in value[:i]
            ):
                found.append(f"{path}: items are not unique")
        return found + combined(value, node, path)

    def combined(value: object, node: dict, path: str) -> list[str]:
        found = [line for sub in node.get("allOf", []) for line in visit(value, sub, path)]
        if "anyOf" in node and all([visit(value, sub, path) for sub in node["anyOf"]]):
            found.append(f"{path}: matches none of anyOf")
        if "oneOf" in node:
            matched = sum(not visit(value, sub, path) for sub in node["oneOf"])
            if matched != 1:
                found.append(f"{path}: matches {matched} of oneOf, needs exactly 1")
        if "not" in node and not visit(value, node["not"], path):
            found.append(f"{path}: matches the schema under not")
        return found

    return visit(instance, schema, "$")


def sized(value: object, node: dict, path: str) -> list[str]:
    """Length, count, range and pattern keywords; each applies to its own type only."""
    found = []
    for kind, suffix in ((str, "Length"), (list, "Items"), (dict, "Properties")):
        if isinstance(value, kind):
            if len(value) < node.get(f"min{suffix}", 0):
                found.append(f"{path}: fewer than min{suffix}")
            if len(value) > node.get(f"max{suffix}", len(value)):
                found.append(f"{path}: more than max{suffix}")
    if isinstance(value, str) and "pattern" in node and not re.search(node["pattern"], value):
        found.append(f"{path}: does not match pattern {node['pattern']!r:.60}")
    if is_number(value):
        checks = (
            ("minimum", lambda limit: value >= limit),
            ("maximum", lambda limit: value <= limit),
            ("exclusiveMinimum", lambda limit: value > limit),
            ("exclusiveMaximum", lambda limit: value < limit),
        )
        found += [
            f"{path}: beyond {k} {node[k]}" for k, ok in checks if k in node and not ok(node[k])
        ]
    return found
