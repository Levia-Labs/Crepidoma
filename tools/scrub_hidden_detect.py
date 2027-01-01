"""Suspicious literals in one line of text, and which of them are identifiers. Pure.

Usage: imported by `scrub_hidden.py`.
"""

from __future__ import annotations

import re

import scrub_check

ID_KINDS = ("guid", "number", "revdns", "email", "host")

HEX_EDGE = r"(?<![0-9A-Za-z])(?:{})(?![0-9A-Za-z])"
GUID = re.compile(
    HEX_EDGE.format(r"[0-9a-fA-F]{32}|[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
)
HEX = re.compile(HEX_EDGE.format(r"(?=[a-fA-F]*\d)(?=\d*[a-fA-F])[0-9a-fA-F]{16,}"))
URL = re.compile(r"\b[a-z][a-z0-9+.-]*://([^\s\"'`<>()\[\]|]+)")
TLDS = "com|net|org|io|dev|gg|pl|ai|co|eu|xyz|cloud|app|games|studio|tech|info|biz|us|uk|de"
UNQUALIFIED_DOMAIN = re.compile(
    rf"(?<![\w./@{{}}-])(?:[a-z0-9-]+\.)+(?:{TLDS}|local|lan|internal|corp)(?![\w-]|\.\w|[(=\[])"
)
PRIVATE_IP = re.compile(
    r"(?<![\d.])(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}(?![\d.])"
)
REVDNS = re.compile(
    r"(?<![\w.@/-])(?:com|org|net|io|dev|pl|co|eu|gg|uk|de)\.[A-Za-z][\w-]*"
    r"(?:\.[A-Za-z_][\w-]*)+(?![\w-]|\()"
)
ENV = re.compile(r"(?<![0-9A-Za-z_])[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+(?![0-9A-Za-z_])")
COLOR = re.compile(r"(?<!&)#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6})(?![0-9A-Za-z_])")
# A name may lead into the digits (`depot000000`); a type suffix may follow them (`000000UL`).
NUMBER = re.compile(r"(?<![0-9])(?<!\d\.)(?<!&#)\d{5,}(?=[uUlLfFdDmMn]{0,3}(?![0-9A-Za-z]))")
# Any length, so that the quotes of a short string never pair with the next one's.
STRINGS = (
    re.compile(r'"((?:\\.|[^"\\\n])*)"'),
    re.compile(r"(?<!\w)'((?:\\.|[^'\\\n])*)'(?!\w)"),
    re.compile(r"`([^`\n]*)`"),
)
CODE_SUFFIXES = frozenset(
    [".py", ".cs", ".js", ".ts", ".jsx", ".tsx", ".mjs", ".cjs", ".go", ".rs"]
)
SPOKEN = re.compile(r""""(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`[^`]*`|#.*|//.*|/\*.*""")
CODE_SIGNS = re.compile(r"[=(){};]|:\s*$|^\s*(?:return|if|elif|while|yield|import|from)\b")
DOTTED = re.compile(r"(?<![\w./-])[A-Za-z_][\w-]*(?:[./][A-Za-z_][\w-]*)+")

# Hosts of public vendors and standards; their subdomains count too.
VENDOR_DOMAINS = tuple(
    [
        "example.com",
        "example.org",
        "example.net",
        "localhost",
        "anthropic.com",
        "claude.com",
        "claude.ai",
        "unity.com",
        "unity3d.com",
        "github.com",
        "gitlab.com",
        "git-scm.com",
        "python.org",
        "pypi.org",
        "pythonhosted.org",
        "astral.sh",
        "pdm-project.org",
        "python-poetry.org",
        "nodejs.org",
        "npmjs.org",
        "taskfile.dev",
        "shields.io",
        "jsdelivr.net",
        "unpkg.com",
        "cdnjs.cloudflare.com",
        "code.jquery.com",
        "tailwindcss.com",
        # Documentation and widget hosts of the vendors whose rules the tools follow.
        "developer.apple.com",
        "developers.google.com",
        "developers.facebook.com",
        "developer.x.com",
        "learn.microsoft.com",
        "web.dev",
        "challenges.cloudflare.com",
        "fonts.googleapis.com",
        "fonts.gstatic.com",
        "w3.org",
        "creativecommons.org",
        "wikipedia.org",
        "wikimedia.org",
        "inkscape.org",
        "sourceforge.net",
        "abstra.io",
    ]
)
PLACEHOLDER_SUFFIXES = (".example", ".test", ".invalid")
EXACT_HOSTS = ("host",)  # the whole name only: `.host` is a real top-level domain
# Vendor reverse-domain namespaces and the placeholders vendors document.
PUBLIC_IDS = ("com.unity.", "com.example.", "org.example.", "com.defaultcompany.")  # scrub:allow id
# Seconds in a day and its last one; 65001 is the Windows code page number of UTF-8.
VENDOR_NUMBERS = {"86400", "86399", "65001"}
SEQUENCES = ("0123456789", "1234567890")


def fake_guid(text: str) -> bool:
    """Few distinct digits (built-in Unity GUIDs included) or a counting run."""
    digits = text.replace("-", "").lower()
    return len(set(digits)) <= 4 or "123456789" in digits


def fake_number(text: str) -> bool:
    """Repeated, counting, round, date-shaped or a power of two."""
    value = int(text)
    return (
        len(set(text)) == 1
        or any(text in run for run in SEQUENCES)
        or re.fullmatch(r"[1-9]\d?0{3,}|0{3,}\d{1,2}", text) is not None
        or re.fullmatch(r"20\d\d(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])", text) is not None
        or value & (value - 1) == 0
        or value & (value + 1) == 0
        or text in VENDOR_NUMBERS
    )


def vendor_domain(host: str) -> bool:
    host = host.lower().rstrip(".")
    labels = host.split(".")
    if len(labels) == 2 and len(labels[0]) == 1:  # `x.io` is visibly invented
        return True
    if host in EXACT_HOSTS or host.endswith(PLACEHOLDER_SUFFIXES):
        return True
    return any(host == name or host.endswith("." + name) for name in VENDOR_DOMAINS)


def url_host(authority: str) -> str:
    """The host of `user@host:port/path`; empty when it is a template or not a name."""
    host = re.split(r"[/?#]", authority, maxsplit=1)[0].rsplit("@", 1)[-1].split(":")[0]
    return host.rstrip(".,;") if re.fullmatch(r"[\w.-]+", host) else ""


def _bare_hosts(line: str, suffix: str) -> list[str]:
    """Names with a top-level domain; in code, a dotted attribute is not a host."""
    spoken = [m.span() for m in SPOKEN.finditer(line)]
    code = suffix in CODE_SUFFIXES and CODE_SIGNS.search(line) is not None
    return [
        m.group()
        for m in UNQUALIFIED_DOMAIN.finditer(line)
        if not code
        or m.group().count(".") > 1
        or any(start < m.start() < end for start, end in spoken)
    ]


def _hosts(line: str, suffix: str) -> list[str]:
    found = [url_host(match[1]) for match in URL.finditer(line)]
    rest = URL.sub(" ", line)
    found += _bare_hosts(rest, suffix) + [m.group() for m in PRIVATE_IP.finditer(rest)]
    return [host for host in found if host and not re.fullmatch(r"127\.[\d.]+|0\.0\.0\.0", host)]


def _in_hash(line: str, number: re.Match[str]) -> bool:
    """Digits inside a short commit id such as `0b00000`, not a number a name leads into."""
    start = number.start()
    while start and line[start - 1].isascii() and line[start - 1].isalnum():
        start -= 1
    run = line[start : number.end()]
    return start < number.start() and re.fullmatch(r"\d[0-9a-f]+", run) is not None


def literals(line: str, suffix: str = "") -> list[tuple[str, str]]:
    """Every `(kind, literal)` of the line, each literal once, most specific kind first."""
    found: list[tuple[str, str]] = []
    found += [("guid", m.group()) for m in GUID.finditer(line)]
    rest = GUID.sub(" ", line)
    found += [("hex", m.group()) for m in HEX.finditer(rest)]
    rest = HEX.sub(" ", rest)
    found += [("url", m.group().rstrip(".,;:")) for m in URL.finditer(rest)]
    found += [("host", host) for host in _hosts(rest, suffix)]
    found += [("email", m.group()) for m in scrub_check.RULES["email"].finditer(rest)]
    found += [("revdns", m.group()) for m in REVDNS.finditer(rest)]
    found += [("env", m.group()) for m in ENV.finditer(rest)]
    found += [("color", m.group()) for m in COLOR.finditer(rest)]
    bare = COLOR.sub(" ", URL.sub(" ", rest))
    found += [("number", m.group()) for m in NUMBER.finditer(bare) if not _in_hash(bare, m)]
    for pattern in STRINGS:
        found += [("string", m[1].strip()) for m in pattern.finditer(line)]
    found += [
        ("dotted", m.group())
        for m in DOTTED.finditer(URL.sub(" ", line))
        if any(part[:1].isupper() for part in re.split(r"[./]", m.group()))
    ]
    seen: dict[str, str] = {}
    for kind, text in found:
        if len(text) >= 4 and re.search(r"\w", text):
            seen.setdefault(text, kind)
    return [(kind, text) for text, kind in seen.items()]


def is_identifier(
    kind: str, text: str, allow: frozenset[str] = frozenset(), own: frozenset[str] = frozenset()
) -> bool:
    """True for an identifier that is neither visibly fake nor a public vendor value."""
    if kind == "guid":
        return not fake_guid(text)
    if kind == "number":
        return not fake_number(text)
    if kind == "host":
        return not vendor_domain(text)
    if kind == "revdns":
        # `own`: the repo's public owner and name without separators; its packages are public.
        second = re.sub(r"[-_]", "", text.lower().split(".")[1])
        return not (text.lower() + ".").startswith(PUBLIC_IDS) and second not in own
    if kind == "email":
        return not scrub_check.allowed_email(text, allow)
    return False
