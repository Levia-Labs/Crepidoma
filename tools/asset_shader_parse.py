"""Pure parsers of ShaderLab and HLSL text, Shader Graph JSON and include chains.

Usage: imported by the ``asset_shader*`` tools; nothing here touches the disk.

A row is a JSON-ready dict; a missing fact is an empty list, string or zero, never None.
"""

from __future__ import annotations

import json
import posixpath
import re
from collections.abc import Collection, Iterable, Mapping

import asset_common as ac

COMMENT_RE = re.compile(r'("(?:\\.|[^"\\\n])*")|//[^\n]*|/\*.*?\*/', re.DOTALL)
INCLUDE_RE = re.compile(r'^[ \t]*#include(?:_with_pragmas)?\s+"([^"]+)"', re.MULTILINE)
PRAGMA_RE = re.compile(
    r"^[ \t]*#pragma\s+(?:shader_feature|multi_compile|dynamic_branch)\w*[ \t]+([^\n]*)",
    re.MULTILINE,
)
PASS_RE = re.compile(r"\bPass\s*\{")
LIGHT_MODE_RE = re.compile(r'"LightMode"\s*=\s*"([^"]+)"')
TAG_RE = re.compile(r'"(Queue|RenderType)"\s*=\s*"([^"]+)"')
BLEND_RE = re.compile(r"^[ \t]*Blend[ \t]+([A-Za-z]+)[ \t]+([A-Za-z]+)", re.MULTILINE)
PROPERTY_RE = re.compile(
    r'^[ \t]*(?:\[[^\]\n]*\][ \t]*)*([A-Za-z_]\w*)[ \t]*\([ \t]*"', re.MULTILINE
)
IDENT_RE = re.compile(r"[A-Za-z_]\w*")
WORD_RE = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
# ShaderLab keywords ignore letter case. CustomEditor names a C# class, not a shader.
USE_PASS_RE = re.compile(r'\bUsePass\s+"([^"]+)/[^"/]*"', re.IGNORECASE)
NAMED_RE = re.compile(r'(?:\bFallback|\bDependency\s+"[^"\n]*"\s*=)\s*"([^"]+)"', re.IGNORECASE)
FUNCTION_SOURCE_RE = re.compile(r'"m_FunctionSource":\s*"([0-9a-f]{32})"')


def strip_comments(text: str) -> str:
    """The text with comments blanked; string literals are kept whole."""
    return COMMENT_RE.sub(lambda m: m.group(1) or " ", text)


def dependencies(text: str) -> frozenset[str]:
    """The names, casefolded, of the shaders one ShaderLab text needs."""
    clean = strip_comments(text)
    return frozenset(n.casefold() for n in USE_PASS_RE.findall(clean) + NAMED_RE.findall(clean))


def words_in(text: str, wanted: Iterable[str]) -> list[str]:
    """The wanted words found in camelCase or snake_case identifiers, any letter case, sorted."""
    words = {w.lower() for ident in IDENT_RE.findall(text) for w in WORD_RE.findall(ident)}
    return sorted(w for w in wanted if w.lower() in words)


def resolve_include(target: str, source: str, known: Collection[str]) -> str | None:
    """The project file an ``#include`` names, or None for a package or built-in include."""
    if target.startswith(f"{ac.PACKAGES}/") and target not in known:
        return None
    for candidate in (
        posixpath.normpath(posixpath.join(posixpath.dirname(source), target)),
        target,
    ):
        if candidate in known:
            return candidate
    name = posixpath.basename(target)
    return min((p for p in known if posixpath.basename(p) == name), default=None)


def project_includes(text: str, source: str, known: Collection[str]) -> tuple[list[str], list[str]]:
    """(resolved project includes, package include file names) of one source text."""
    project: dict[str, None] = {}
    package: dict[str, None] = {}
    for target in INCLUDE_RE.findall(strip_comments(text)):
        resolved = resolve_include(target, source, known)
        if resolved:
            project[resolved] = None
        elif target.startswith(f"{ac.PACKAGES}/"):
            package[posixpath.basename(target)] = None
    return list(project), list(package)


def closure(path: str, texts: Mapping[str, str]) -> list[str]:
    """Project includes reached from ``path`` at any depth, sorted, ``path`` excluded."""
    seen: set[str] = set()
    stack = [path]
    while stack:
        current = stack.pop()
        for inc in project_includes(texts.get(current, ""), current, texts)[0]:
            if inc not in seen and inc != path:
                seen.add(inc)
                stack.append(inc)
    return sorted(seen)


def keywords_of(text: str) -> list[str]:
    """Keywords of the variant pragmas, sorted, the blank ``_`` slot dropped."""
    found: set[str] = set()
    for rest in PRAGMA_RE.findall(strip_comments(text)):
        found.update(t for t in rest.split() if t not in ("_", "__") and IDENT_RE.fullmatch(t))
    return sorted(found)


def properties_of(text: str) -> list[str]:
    """Property names of the ShaderLab ``Properties`` block, in order."""
    clean = strip_comments(text)
    match = re.search(r"\bProperties\s*\{", clean)
    if not match:
        return []
    depth, end = 1, match.end()
    while end < len(clean) and depth:
        depth += {"{": 1, "}": -1}.get(clean[end], 0)
        end += 1
    return PROPERTY_RE.findall(clean[match.end() : end])


def passes_of(text: str) -> list[str]:
    """One LightMode per ``Pass`` block (``Default`` when untagged), in order."""
    clean = strip_comments(text)
    starts = [m.start() for m in PASS_RE.finditer(clean)]
    ends = [*starts[1:], len(clean)][: len(starts)]
    tags = (LIGHT_MODE_RE.search(clean[a:b]) for a, b in zip(starts, ends, strict=True))
    return [tag.group(1) if tag else "Default" for tag in tags]


def tags_of(text: str) -> dict[str, str]:
    """The first ``Queue`` and ``RenderType`` tag values."""
    found: dict[str, str] = {}
    for key, value in TAG_RE.findall(strip_comments(text)):
        found.setdefault(key, value)
    return found


def surface_of(text: str, keywords: Iterable[str]) -> str:
    """``opaque`` or ``transparent``, plus ``+cutout`` when alpha test is possible."""
    clean = strip_comments(text)
    tags = tags_of(clean)
    queue = tags.get("Queue", "").lower()
    render_type = tags.get("RenderType", "").lower()
    blended = any(pair != ("One", "Zero") for pair in BLEND_RE.findall(clean))
    transparent = "transparent" in queue or render_type == "transparent" or blended
    cutout = (
        render_type == "transparentcutout"
        or queue.startswith("alphatest")
        or "_ALPHATEST_ON" in set(keywords)
        or bool(re.search(r"\bclip\s*\(", clean))
    )
    return ("transparent" if transparent else "opaque") + ("+cutout" if cutout else "")


def hlsl_row(
    path: str, text: str, kind: str, texts: Mapping[str, str], wanted: Iterable[str] = ()
) -> dict:
    """The row of a ``.shader`` (kind ``hand HLSL``) or an include file.

    ``texts`` maps include paths to their text, so keywords and words follow the include chain.
    """
    texts = {**texts, path: text}
    reached = closure(path, texts)
    chain = [text, *(texts[p] for p in reached)]
    packages = {n for p in [path, *reached] for n in project_includes(texts[p], p, texts)[1]}
    keywords = sorted({k for t in chain for k in keywords_of(t)})
    tags = tags_of(text)
    return {
        "path": path,
        "kind": kind,
        "lines": text.count("\n") + (0 if text.endswith("\n") or not text else 1),
        "passes": passes_of(text) if kind == "hand HLSL" else [],
        "includes": project_includes(text, path, texts)[0],
        "package_includes": sorted(packages),
        "properties": properties_of(text),
        "keywords": keywords,
        "queue": tags.get("Queue", ""),
        "render_type": tags.get("RenderType", ""),
        "surface": surface_of(text, keywords) if kind == "hand HLSL" else "",
        "words": words_in(strip_comments("\n".join(chain)), wanted),
    }


def graph_objects(text: str) -> list[dict]:
    """The JSON objects of a ``.shadergraph`` (a blank-line separated stream), up to any damage."""
    decoder = json.JSONDecoder()
    objects: list[dict] = []
    i = 0
    try:
        while i < len(text):
            if text[i].isspace():
                i += 1
                continue
            obj, i = decoder.raw_decode(text, i)
            if isinstance(obj, dict):
                objects.append(obj)
    except (ValueError, RecursionError):
        pass
    return objects


def _graph_name(obj: Mapping[str, object]) -> str:
    for key in ("m_OverrideReferenceName", "m_DefaultReferenceName", "m_Name"):
        value = obj.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def graph_row(
    path: str, text: str, includes_by_guid: Mapping[str, str], wanted: Iterable[str] = ()
) -> dict:
    """The row of a ``.shadergraph``: properties, keywords, surface and custom-function includes."""
    objects = graph_objects(text)
    typed = [(str(o.get("m_Type", "")), o) for o in objects]
    target = next((o for t, o in typed if t.endswith("UniversalTarget")), {})
    surface = "transparent" if target.get("m_SurfaceType") == 1 else "opaque"
    if target.get("m_AlphaClip"):
        surface += "+cutout"
    keywords = {_graph_name(o) for t, o in typed if t.endswith("ShaderKeyword")}
    guids = FUNCTION_SOURCE_RE.findall(text)
    return {
        "path": path,
        "kind": "Shader Graph",
        "lines": text.count("\n") + 1,
        "passes": ["(generated by the graph targets)"],
        "includes": sorted({includes_by_guid[g] for g in guids if g in includes_by_guid}),
        "package_includes": [],
        "properties": [_graph_name(o) for t, o in typed if t.endswith("ShaderProperty")],
        "keywords": sorted(k for k in keywords if k),
        "queue": "",
        "render_type": "",
        "surface": surface,
        "words": words_in(" ".join(str(o.get("m_Name", "")) for o in objects), wanted),
    }
