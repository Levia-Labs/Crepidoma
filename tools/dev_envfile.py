"""Read dotenv text and complete it from an example without changing any set value.

Usage: import dev_envfile
A secret is marked by a `# crepidoma:secret [hex|base64|urlsafe] [BYTES]` line above its key;
only blank and comment lines may stand between them. A marker written any other way is refused.
A backslash escapes inside double quotes only; a quote never closed is refused.
"""

import base64
import re
import secrets
from dataclasses import dataclass, field

from dev_common import UsageError

LINE = re.compile(r"^(\s*(?:export\s+)?)([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$", re.DOTALL)
MARK = re.compile(r"^\s*#\s*crepidoma:secret(?:\s+(\S+))?(?:\s+(\S+))?\s*$")
MENTION = re.compile(r"#.*crepidoma\s*:\s*secret", re.IGNORECASE)  # anything meant as a marker
DOUBLE = r'[^"\\]*(?:\\.[^"\\]*)*'  # what stands inside double quotes
QUOTED = re.compile(rf""""({DOUBLE})"|'([^']*)'""", re.DOTALL)
ESCAPES = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}
KINDS = ("hex", "base64", "urlsafe")
DEFAULT_KIND = ("hex", 32)
MAX_SECRET = 512


@dataclass
class Entry:
    key: str
    raw: str  # everything after `=`
    prefix: str
    start: int  # first and last line index
    end: int

    @property
    def value(self) -> str:
        return self.raw.strip()


@dataclass
class Plan:
    text: str
    added: list[str] = field(default_factory=list)
    generated: list[str] = field(default_factory=list)
    same: list[str] = field(default_factory=list)  # secrets still holding the example's value
    held: list[tuple[str, int]] = field(default_factory=list)  # unread key, its line


def split(text: str) -> list[str]:
    """Lines without the final newline; a carriage return stays on its line."""
    lines = text.split("\n")
    return lines[:-1] if lines and not lines[-1] else lines


def closes(text: str, quote: str) -> bool:
    """Whether the text, which starts inside the quotes, holds the closing one."""
    if quote == "'":
        return "'" in text
    return re.match(f'{DOUBLE}"', text, re.DOTALL) is not None


def parse(text: str, source: str = "env file") -> list[Entry]:
    """Assignments in order; a quoted value may span lines, which are then not keys."""
    lines = split(text)
    found: list[Entry] = []
    index = 0
    while index < len(lines):
        match = LINE.match(lines[index].rstrip("\r"))
        if not match:
            index += 1
            continue
        prefix, key, raw = match.groups()
        end = index
        quote = raw.lstrip()[:1]
        if quote in ('"', "'") and not closes(raw.lstrip()[1:], quote):
            later = range(index + 1, len(lines))
            end = next((n for n in later if closes(lines[n], quote)), None)
            if end is None:
                raise UsageError(f"{source} line {index + 1}: a quoted value is never closed")
            raw = "\n".join([raw, *lines[index + 1 : end + 1]])
        found.append(Entry(key, raw, prefix, index, end))
        index = end + 1
    return found


def is_blank(raw: str) -> bool:
    """Empty, an empty pair of quotes, or only an inline comment."""
    if raw[:1].isspace() and raw.lstrip().startswith("#"):
        return True
    return re.split(r"\s#", raw, maxsplit=1)[0].strip() in ("", '""', "''")


def plain(raw: str) -> str:
    """The value as a reader gets it: without quotes or an inline comment."""
    quoted = QUOTED.match(raw.strip())
    if quoted:
        double, single = quoted.groups()
        if double is None:
            return single
        return re.sub(r"\\(.)", lambda m: ESCAPES.get(m[1], m[0]), double, flags=re.DOTALL)
    return re.split(r"\s#", raw, maxsplit=1)[0].strip()


def refuse(index: int) -> UsageError:
    return UsageError(
        f"example file line {index + 1}: a secret marker reads "
        "`# crepidoma:secret [hex|base64|urlsafe] [BYTES]` on its own line above its key"
    )


def mark_of(line: str, index: int) -> tuple[str, str]:
    match = MARK.match(line)
    if not match:
        raise refuse(index)
    kind, size = match.group(1) or DEFAULT_KIND[0], match.group(2) or str(DEFAULT_KIND[1])
    if not kind_size(kind, size):
        raise refuse(index)
    return kind, size


def marked(example: str) -> dict[str, tuple[str, str]]:
    """Kind and size per marked key. No marker is ever ignored: it applies or it is refused."""
    entries = {entry.start: entry for entry in parse(example, "example file")}
    found: dict[str, tuple[str, str]] = {}
    pending: tuple[int, tuple[str, str]] | None = None
    ends = -1  # last line of the latest value, whose continuation lines are not comments
    for index, text in enumerate(split(example)):
        line = text.rstrip("\r")
        entry = entries.get(index)
        if entry:
            if MENTION.search(entry.raw):
                raise refuse(index)
            if pending:
                found[entry.key], pending = pending[1], None
            ends = entry.end
        elif index > ends:
            if MENTION.search(line):
                if pending:
                    raise refuse(pending[0])
                pending = (index, mark_of(line, index))
            elif pending and line.strip() and not line.lstrip().startswith("#"):
                raise refuse(pending[0])
    if pending:
        raise refuse(pending[0])
    return found


def kind_size(kind: str, size: str) -> tuple[str, int] | None:
    if kind not in KINDS or not size.isascii() or not size.isdigit():
        return None
    return (kind, int(size)) if 0 < int(size) <= MAX_SECRET else None


def make(kind: str, size: int) -> str:
    if kind == "hex":
        return secrets.token_hex(size)
    if kind == "urlsafe":
        return secrets.token_urlsafe(size)
    return base64.b64encode(secrets.token_bytes(size)).decode("ascii")


def assigned_on(text: str, key: str) -> int:
    """The first line that reads as setting the key, whether the parser took it or not; else 0."""
    pattern = re.compile(rf"\s*(?:export\s+)?{key}\s*(?:[=:]|$)")
    return next((n for n, line in enumerate(split(text), 1) if pattern.match(line)), 0)


def complete(example: str, current: str, wanted: dict[str, tuple[str, int]]) -> Plan:
    """The new `.env` text: blank secrets filled, missing keys appended, nothing else touched."""
    source = {entry.key: entry for entry in parse(example, "example file")}
    sample = split(example)
    fresh = not current.strip()
    lines = sample[:] if fresh else split(current)
    end = "\r" if lines and lines[0].endswith("\r") else ""
    have = {entry.key: entry for entry in parse("\n".join(lines))}
    plan = Plan("")

    def filled(entry: Entry) -> str:
        plan.generated.append(entry.key)
        return f"{entry.prefix}{entry.key}={make(*wanted[entry.key])}{end}"

    edits: list[tuple[Entry, str]] = []
    for key, entry in have.items():
        if key not in wanted:
            continue
        if fresh or is_blank(entry.raw):
            edits.append((entry, filled(entry)))
        elif key in source and plain(entry.raw) == plain(source[key].raw):
            plan.same.append(key)
    for entry, line in sorted(edits, key=lambda edit: edit[0].start, reverse=True):
        lines[entry.start : entry.end + 1] = [line]
    missing = [] if fresh else [key for key in source if key not in have]
    plan.held = [(key, line) for key in missing if (line := assigned_on(current, key))]
    held = dict(plan.held)
    plan.added = list(source) if fresh else [key for key in missing if key not in held]
    if not fresh and plan.added:
        lines += [end, f"# added from the example file{end}"]
        for key in plan.added:
            entry = source[key]
            if key in wanted:
                lines.append(filled(entry))
            else:
                lines += [line.rstrip("\r") + end for line in sample[entry.start : entry.end + 1]]
    plan.text = "".join(f"{line}\n" for line in lines)
    return plan
