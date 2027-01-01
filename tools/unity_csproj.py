"""Text handling of the .csproj files Unity writes; no process runs here.

Usage:
    imported by unity_compile.py; it has no command line of its own.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from xml.sax.saxutils import escape

import unity_layout as layout

COMPILE = re.compile(r"^[ \t]*<Compile Include=.*?/>[ \t]*\r?\n", re.M)
PROJECT_REF = re.compile(
    r"[ \t]*<ProjectReference Include=\"[^\"]*\">.*?</ProjectReference>[ \t]*\r?\n", re.S
)
PROJECT_REF_NAME = re.compile(r"<ProjectReference Include=\"(?:[^\"]*[\\/])?([^\"\\/]*?)\.csproj\"")
# Items naming a file beside the project: a copy elsewhere has to point back at it.
ANALYZER = re.compile(
    r"(<(?:Analyzer|AdditionalFiles|EditorConfigFiles) Include=\")([^\"]*)(\"\s*/>)"
)
HINTED = re.compile(
    r"[ \t]*<Reference Include=\"[^\"]*\">\s*<HintPath>([^<]*)</HintPath>"
    r".*?</Reference>[ \t]*\r?\n",
    re.S,
)
ERROR_LINE = re.compile(r"^(?P<body>.*?:?\s*error\s+\S+:.*?)(?:\s+\[[^\]]*\.csproj\])?\s*$")
# Referenced DLLs stay where they are instead of being copied next to every build.
NO_COPY = (
    "  <ItemDefinitionGroup>\n    <Reference>\n      <Private>false</Private>\n"
    "    </Reference>\n  </ItemDefinitionGroup>\n"
)
QUOTE = {'"': "&quot;"}


def project_references(text: str) -> set[str]:
    return set(PROJECT_REF_NAME.findall(text))


def drop_built(text: str, replaced: Callable[[str], bool]) -> str:
    """Without the references to editor-built DLLs of assemblies that `replaced` claims.

    The csproj lists what the editor compiled last; the asmdef says what it compiles now.
    """

    def keep(match: re.Match) -> str:
        hint = match[1].replace("\\", "/")
        name = hint.rsplit("/", 1)[-1].removesuffix(".dll")
        built = f"{layout.SCRIPT_ASSEMBLIES}/" in hint
        return "" if built and replaced(name) else match[0]

    return HINTED.sub(keep, text)


def render(text: str, sources: list[str], references: dict[str, str]) -> str:
    """The csproj with `<Compile>` rebuilt from `sources` and project references made DLL ones."""
    items = "".join(f'    <Compile Include="{escape(s, QUOTE)}" />\n' for s in sources)
    first = COMPILE.search(text)
    text = COMPILE.sub("", text)
    if first:
        text = text[: first.start()] + items + text[first.start() :]
    else:
        text = text.replace("</Project>", f"  <ItemGroup>\n{items}  </ItemGroup>\n</Project>")
    text = PROJECT_REF.sub("", text)
    present = set(re.findall(r'<Reference Include="([^",]+)', text))
    extra = "".join(
        f'    <Reference Include="{escape(name, QUOTE)}">\n'
        f"      <HintPath>{escape(path)}</HintPath>\n    </Reference>\n"
        for name, path in sorted(references.items())
        if name not in present
    )
    return text.replace("</Project>", f"  <ItemGroup>\n{extra}  </ItemGroup>\n{NO_COPY}</Project>")


def fix_paths(text: str, root: Path) -> tuple[str, list[str]]:
    """(csproj, dropped file names) for a copy that lives away from the project root.

    Relative analyzer and reference paths become absolute. Analyzers and package-cache references
    whose file is gone are removed: a package update moves the cache folder, and the stale csproj
    then fails although the editor compiles.
    """
    dropped: list[str] = []

    def resolve(value: str) -> Path:
        return root / value.replace("\\", "/")

    def analyzer(match: re.Match) -> str:
        path = resolve(match[2])
        if not path.exists():
            dropped.append(path.name)
            return ""
        return f"{match[1]}{path}{match[3]}"

    def reference(match: re.Match) -> str:
        path = resolve(match[1])
        if not path.exists() and "PackageCache" in match[1]:
            dropped.append(path.name)
            return ""
        return match[0].replace(f"<HintPath>{match[1]}<", f"<HintPath>{path}<")

    text = ANALYZER.sub(analyzer, text)
    return HINTED.sub(reference, text), dropped


def parse_errors(output: str) -> list[str]:
    """`file(line,col): error CSxxxx: message` lines, without repeats and the project suffix."""
    matches = (ERROR_LINE.match(line.strip()) for line in output.splitlines())
    return list(dict.fromkeys(match["body"] for match in matches if match))
