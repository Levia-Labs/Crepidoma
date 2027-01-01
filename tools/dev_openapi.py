"""Compare a live OpenAPI schema with the committed copy, operation by operation.

Usage: dev_openapi.py --schema FILE_OR_URL --committed FILE [--insecure] [--report FILE]
JSON only. A change in a referenced component counts for every operation that uses it.
Global security and each security scheme are compared too.
Exit 0 same operations, 1 drift, 2 usage or no operations, 3 schema not reachable.
Config: [dev.openapi] schema, committed.
"""

import argparse
import json
import sys
from collections.abc import Callable
from pathlib import Path
from urllib.parse import unquote

import dev_common as common
import dev_http
from dev_common import UsageError
from project_root import repo_top

# Operation keys fixed by the OpenAPI specification.
METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
VERBS = frozenset(method.upper() for method in METHODS)


class Unreachable(Exception):
    def __init__(self, message: str, code: int):
        super().__init__(message)
        self.code = code


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    top.add_argument("--schema", help="the current schema: JSON file or URL")
    top.add_argument("--committed", help="the copy kept in the repo")
    top.add_argument("--timeout", type=float, default=30)
    top.add_argument("--insecure", action="store_true", help="skip certificate checks")
    top.add_argument("--report", help="write every line here")
    return top


def chosen(args, config: dict, name: str) -> tuple[str, Path]:
    """The value and the folder it is relative to: argument from cwd, config from the repo."""
    given = getattr(args, name)
    value = given or config.get(name)
    if not value:
        raise UsageError(f"pass --{name} or set [dev.openapi] {name}")
    return str(value), Path.cwd() if given else repo_top(Path.cwd())


def load(value: str, base: Path, name: str, args, fetch: Callable) -> dict:
    if value.lower().startswith(("http://", "https://")):
        url = dev_http.check_url(value, f"--{name}")
        reply = fetch(url, timeout=args.timeout, insecure=args.insecure)
        if reply.status != 200:
            what = reply.status or reply.error
            raise Unreachable(f"--{name}: {what}", 1 if reply.status else 3)
        if reply.truncated:
            raise Unreachable(f"--{name}: {dev_http.cut_note()}", 1)
        raw = reply.body
    else:
        raw = common.given_file(value, base, f"--{name}").read_bytes()
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except ValueError as error:
        raise UsageError(f"--{name} is not JSON (YAML is not read): {error}") from error
    is_api = isinstance(data, dict) and ("openapi" in data or "swagger" in data)
    if not is_api or not isinstance(data.get("paths", {}), dict):
        raise UsageError(f"--{name} is not an OpenAPI document")
    return data


def mapped(discriminator: object) -> list[str]:
    """Local refs named by `discriminator.mapping`: a ref, or a bare schema name."""
    mapping = discriminator.get("mapping") if isinstance(discriminator, dict) else None
    if not isinstance(mapping, dict):
        return []
    targets = [value for value in mapping.values() if isinstance(value, str)]
    return [
        value if value.startswith("#/") else f"#/components/schemas/{value}"
        for value in targets
        if value.startswith("#/") or not ("/" in value or "#" in value)
    ]


def references(node: object) -> list[str]:
    found: list[str] = []
    stack = [node]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            ref = item.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/"):
                found.append(ref)
            found += mapped(item.get("discriminator"))
            stack += item.values()
        elif isinstance(item, list):
            stack += item
    return found


def resolve(document: dict, ref: str) -> object:
    node: object = document
    for part in ref[2:].split("/"):
        key = unquote(part).replace("~1", "/").replace("~0", "~")
        node = node.get(key) if isinstance(node, dict) else None
    return node


def closure(document: dict, node: object) -> dict[str, object]:
    """Every local definition the node reaches, each once, so recursive types terminate."""
    found: dict[str, object] = {}
    queue = references(node)
    while queue:
        ref = queue.pop()
        if ref not in found:
            found[ref] = resolve(document, ref)
            queue += references(found[ref])
    return found


def path_item(document: dict, path: str, item: dict) -> dict:
    """The path item with any `$ref` replaced by what it names; unresolvable is an error."""
    seen: set[str] = set()
    while "$ref" in item:
        ref = item["$ref"]
        local = isinstance(ref, str) and ref.startswith("#/") and ref not in seen
        target = resolve(document, ref) if local else None
        if not isinstance(target, dict):
            raise UsageError(f"path {path}: cannot resolve $ref {ref!r}")
        seen.add(ref)
        item = {**target, **{key: value for key, value in item.items() if key != "$ref"}}
    return item


def schemes_of(document: dict) -> dict:
    """`components.securitySchemes` of OpenAPI 3, or `securityDefinitions` of Swagger 2."""
    components = document.get("components")
    found = components.get("securitySchemes") if isinstance(components, dict) else None
    found = found or document.get("securityDefinitions")
    return found if isinstance(found, dict) else {}


def document_wide(document: dict) -> dict[tuple[str, str], str]:
    """The security that belongs to no single operation, keyed like `operations`."""
    parts = {("securityScheme", name): value for name, value in schemes_of(document).items()}
    parts["security", "global"] = document.get("security") or []
    return {
        key: json.dumps([value, closure(document, value)], sort_keys=True)
        for key, value in parts.items()
    }


def operations(document: dict) -> dict[tuple[str, str], str]:
    """(METHOD, path) to a canonical text of everything that defines the operation."""
    found, schemes = {}, schemes_of(document)
    for path, item in document.get("paths", {}).items():
        if not isinstance(item, dict):
            continue
        item = path_item(document, path, item)
        for method in METHODS:
            if not isinstance(item.get(method), dict):
                continue
            security = item[method].get("security", document.get("security")) or []
            entries = security if isinstance(security, list) else []
            used = {name for entry in entries if isinstance(entry, dict) for name in entry}
            whole = {
                "operation": item[method],
                "shared": item.get("parameters"),
                "security": security,
                "schemes": {name: schemes.get(name) for name in used},
            }
            whole["definitions"] = closure(document, whole)
            found[(method.upper(), path)] = json.dumps(whole, sort_keys=True)
    return found


def compare(old: dict, new: dict) -> tuple[list[str], int]:
    def order(key):  # document-wide entries before operations
        return key[0] in VERBS, key

    added = sorted(set(new) - set(old), key=order)
    removed = sorted(set(old) - set(new), key=order)
    changed = sorted((key for key in set(old) & set(new) if old[key] != new[key]), key=order)
    if not (added or removed or changed):
        total = sum(key[0] in VERBS for key in new)
        return [f"openapi: no drift ({total} operations)"], 0
    groups = (("added", added), ("removed", removed), ("changed", changed))
    lines = [f"{label} {method} {path}" for label, keys in groups for method, path in keys]
    counts = ", ".join(f"{len(keys)} {label}" for label, keys in groups)
    return [*lines, f"openapi: DRIFT ({counts})"], 1


def run(args, fetch: Callable) -> int:
    config = common.section(Path.cwd(), "dev", "openapi")
    sources = {name: chosen(args, config, name) for name in ("schema", "committed")}
    try:
        documents = {
            name: load(value, base, name, args, fetch) for name, (value, base) in sources.items()
        }
    except Unreachable as error:
        common.emit([str(error), "openapi: not compared"], args.report)
        return error.code
    found = {name: operations(document) for name, document in documents.items()}
    if not found["committed"] and not found["schema"]:
        raise UsageError("neither schema has an operation, so nothing was compared")
    whole = {name: {**document_wide(documents[name]), **found[name]} for name in found}
    lines, code = compare(whole["committed"], whole["schema"])
    common.emit(lines, args.report)
    return code


def main(argv: list[str] | None = None, *, fetch: Callable = dev_http.fetch) -> int:
    return common.run_main(lambda: run(parser().parse_args(argv), fetch))


if __name__ == "__main__":
    sys.exit(main())
