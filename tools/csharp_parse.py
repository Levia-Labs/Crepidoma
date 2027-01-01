"""C# text analysis without a compiler: masking, declarations and member extents.

Usage: imported by the csharp_*.py tools; no command line of its own.
"""

from __future__ import annotations

import re

MODIFIERS = (
    "public|private|protected|internal|static|readonly|const|virtual|override|abstract|sealed|"
    "extern|partial|async|unsafe|new|volatile|event|required|ref"
)
NOT_A_TYPE = (
    "return|throw|await|new|yield|case|in|is|out|and|or|not|else|goto|using|namespace|when|"
    "class|struct|interface|enum|delegate"
)
TYPE_TEXT = rf"\(.*\)(?:\[\]|\?)*\s+|(?!(?:{NOT_A_TYPE})\b)[\w.:]+(?:<.*>)?(?:\[[\s,]*\]|\?|\*)*\s+"
ACCESS = re.compile(r"\b(public|private|protected|internal|static)\b")
HEAD = re.compile(
    r"^\s*"
    rf"(?P<mods>(?:(?:{MODIFIERS})\b\s*)*)"
    rf"(?P<type>{TYPE_TEXT})?"
    r"(?:[\w.]+(?:<.*>)?\.)?$"
)
FIELD = re.compile(
    rf"^\s*(?P<mods>(?:(?:{MODIFIERS})\b\s*)*)(?:{TYPE_TEXT})(?P<name>@?\w+)\s*(?=[=;,]|$)"
)
NEXT_NAME = re.compile(r"\s*(\w+)\s*(?=[=;,]|$)")
TYPE_BODY = re.compile(
    rf"^\s*(?:(?:{MODIFIERS})\b\s*)*(?:class|struct|interface|record|enum|namespace)\b"
)
TOKENS = re.compile(
    r"""//[^\n]*
    |/\*.*?(?:\*/|\Z)
    |\$*(?P<raw>"{3,}).*?(?:(?P=raw)|\Z)
    |(?:\$@|@\$|@)"(?:[^"]|"")*"?
    |\$?"(?:\\.|[^"\\\n])*"?
    |'(?:\\.|[^'\\\n])+'""",
    re.S | re.X,
)
HOLE = re.compile(r"(?<!\{)\{(?!\{)([^{}\"']*)\}")
CONDITIONAL = re.compile(r"^[ \t]*#[^\n]*|[{}()\[\]]", re.M)
BRACKETS = re.compile(r"=>|[{}()\[\];]")
PAIRS = {"}": "{", ")": "(", "]": "["}


def _blank(match: re.Match[str]) -> str:
    text = match.group(0)
    blank = re.sub(r"[^\n]", " ", text)
    if not text.startswith(("$", "@$")):
        return blank
    kept = list(blank)
    for hole in HOLE.finditer(text):  # an interpolation hole is code
        kept[hole.start(1) : hole.end(1)] = hole.group(1)
    return "".join(kept)


def _push(stack: list[tuple[int, str]], item: tuple[int, str]) -> None:
    if stack and stack[-1][1] == PAIRS.get(item[1]):
        stack.pop()
    else:
        stack.append(item)


def _one_branch(code: str) -> str:
    """Blank directive lines, and the unbalanced brackets of all but one branch of each `#if`.

    Branches that each open (or close) the same brace would otherwise be counted once per branch.
    """
    chars = list(code)
    outer: list[tuple[int, str]] = []
    frames: list[list[list[tuple[int, str]]]] = []
    for match in CONDITIONAL.finditer(code):
        text = match.group(0).lstrip()
        if not text.startswith("#"):
            _push(frames[-1][-1] if frames else outer, (match.start(), text))
            continue
        chars[match.start() : match.end()] = " " * (match.end() - match.start())
        word = re.match(r"#\s*(\w*)", text).group(1)
        if word == "if":
            frames.append([[]])
        elif word in ("elif", "else") and frames:
            frames[-1].append([])
        elif word == "endif" and frames:
            branches = frames.pop()
            chosen = max(branches, key=len)
            for branch in branches:
                for offset, _ in branch if branch is not chosen else []:
                    chars[offset] = " "
            for item in chosen:
                _push(frames[-1][-1] if frames else outer, item)
    return "".join(chars)


def mask(text: str) -> str:
    """Comments, literals and directives blanked, newlines and length kept, brackets countable."""
    code = TOKENS.sub(_blank, text)
    return _one_branch(code) if "#" in code else code


def close(code: str, opening: int) -> int:
    """Index just past the bracket matching the one at `opening`."""
    pair = {"{": "}", "(": ")", "[": "]", "<": ">"}[code[opening]]
    depth = 0
    for index in range(opening, len(code)):
        depth += code[index] == code[opening]
        depth -= code[index] == pair
        if not depth:
            return index + 1
    return len(code)


def strip_attributes(code: str) -> tuple[str, bool]:
    """`[...]` groups that open a statement blanked, and whether there was one."""
    found, at = False, 0
    while at >= 0 and (start := re.compile(r"(?:^|[{};])\s*(?=\[)").search(code, at)):
        at = start.end()
        while code[at : at + 1] == "[":
            stop = close(code, at)
            code = code[:at] + " " * (stop - at) + code[stop:]
            found, at = True, re.compile(r"\s*").match(code, stop).end()
    return code, found


def split_names(text: str) -> list[str]:
    """The further declarators of `int a = 1, b;` outside brackets and generics."""
    return [name for name, _ in declarators(text)]


def declarators(text: str) -> list[tuple[str, int]]:
    """The same names with the offset of each in `text`."""
    names, depth, angle = [], 0, 0
    for i, char in enumerate(text):
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
        elif char == "<" and i and text[i - 1].isalnum():
            angle += 1
        elif char == ">" and angle and text[i - 1] != "=":
            angle -= 1
        elif char == "," and depth == 0 and angle == 0 and (match := NEXT_NAME.match(text, i + 1)):
            names.append((match.group(1), match.start(1)))
    return names


def member_lines(lines: list[str]) -> set[int]:
    """Indexes of the masked lines that start directly inside a type, namespace or file."""
    bodies: list[bool] = []
    paren, header, found = 0, "", set()
    for index, line in enumerate(lines):
        if not paren and (not bodies or bodies[-1]):
            found.add(index)
        for part in re.findall(r"[{}();]|[^{}();]+", line):
            if part == "{":
                bodies.append(bool(TYPE_BODY.match(strip_attributes(header)[0])))
                header = ""
            elif part == "}":
                if bodies:
                    bodies.pop()
                header = ""
            elif part == ";" and not paren:
                header = ""
            else:
                paren += (part == "(") - (part == ")")
                header += part
        header += " "
    return found


def declaration(code: str, name: str, member: bool = False) -> str | None:
    """'type', 'member' or None for one masked line: does it declare `name` or only use it?

    `member` says the line is not inside a method, where `int a, b;` needs no modifier.
    """
    if name not in code or code.lstrip().startswith("*"):
        return None
    word = re.escape(name)
    kinds = r"class|struct|interface|enum|record(?:\s+(?:class|struct))?"
    if re.search(rf"\b(?:{kinds})\s+{word}\b|\bdelegate\s+[^(=;]+?\s{word}\s*[<(]", code):
        return "type"
    code, attributed = strip_attributes(code.rstrip())
    for piece in re.split(r"[{};]", code):
        field = FIELD.match(piece)
        if not field or not (member or attributed or field["mods"]):
            continue
        if name in [field["name"], *split_names(piece[field.end() :])]:
            return "member"
    ends = r"\s*(?P<end>\(|=>|\{|=(?![=>])|;|$)"
    for match in re.finditer(rf"(?<!\w){word}(?!\w)(?:<[^()]*>)?{ends}", code):
        head = HEAD.match(re.split(r"[{};]", code[: match.start()])[-1])
        if not head:
            continue
        end = match.group("end")
        if head["type"]:
            if end in ("(", "{", "=>") or head["mods"] or member:
                return "member"
        elif end == "(" and ACCESS.search(head["mods"]):
            return "member"
    return None


def extent(lines: list[str], start: int) -> int:
    """Index of the last line of the member declared at masked line `start`."""
    depth = 0
    statement = False  # true once only a `;` can end it: `=> ...` or `= ...`
    for index in range(start, len(lines)):
        for token in BRACKETS.finditer(lines[index]):
            text = token.group(0)
            if text == "=>":
                statement = statement or depth == 0
            elif text in "{([":
                before = re.sub(r"\([^()]*\)", "", lines[index][: token.start()])  # defaults
                if depth == 0 and text == "{" and re.search(r"(?<![=!<>])=(?![=>])", before):
                    statement = True
                depth += 1
            elif text == ";":
                if depth == 0:
                    return index
            else:
                depth -= 1
                if depth < 0:
                    return max(start, index - 1)
                if depth == 0 and text == "}" and not statement:
                    rest = lines[index][token.end() :].strip()
                    rest = rest or next((x.strip() for x in lines[index + 1 :] if x.strip()), "")
                    if not rest.startswith("="):
                        return index
                    statement = True
        if depth == 0 and not statement and lines[index].rstrip().endswith("="):
            statement = True
    return len(lines) - 1
