"""Config, address rules, refused words and listing texts of the store:portal tools.

Usage: from store_portal_config import Stop, differences, load, load_texts

Everything here is pure or reads and writes only the files it is given.
"""

import difflib
import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from dev_http import UsageError, check_url
from project_root import CONFIG, repo_top
from store_common import StoreError, section
from store_portal_words import letters, refused_word

TABLE = "[store.portal]"
HOST = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)*(:[0-9]+)?")
ID = re.compile(r"[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+)*")
NAME = re.compile(r"[A-Za-z0-9_.-]+")


class Stop(Exception):
    """The site or the draft is not what was expected. Exit code 1."""


@dataclass(frozen=True)
class Page:
    name: str
    url: str
    ready: str
    save: str
    save_label: str
    saved: str
    fields: dict[str, str]


@dataclass(frozen=True)
class Settings:
    hosts: tuple[str, ...]
    login_url: str
    signed_in: str
    pages: tuple[Page, ...]
    pause: float = 2
    timeout: float = 30
    login_wait: int = 600
    headed: bool | None = None  # None: not set in the config
    listing: Path | None = None
    draft: Path | None = None
    refused: tuple[str, ...] = ()
    auto_save: bool = False
    save_wait: int = 600

    def names(self) -> set[str]:
        return {name for page in self.pages for name in page.fields}


def check_address(url: str, hosts: tuple[str, ...], source: str = "url") -> str:
    """An https URL on a named host; the message never repeats the URL."""
    problem = f"{source}: need an https:// URL on a host listed in {TABLE} hosts"
    if "\\" in url:
        raise StoreError(problem)
    try:
        parts = urlsplit(check_url(url, source))
    except (UsageError, ValueError) as error:
        raise StoreError(problem) from error
    if not url.lower().startswith("https://") or parts.netloc.lower() not in hosts:
        raise StoreError(problem)
    return url


def address_matches(actual: str, wanted: str) -> bool:
    """Whether the browser is on the configured page: same https host, path and query."""
    try:
        here, want = urlsplit(actual), urlsplit(wanted)
    except ValueError:
        return False
    return (
        here.scheme == want.scheme == "https"
        and here.netloc.lower() == want.netloc.lower()
        and here.path.rstrip("/") == want.path.rstrip("/")
        and sorted(parse_qsl(here.query)) == sorted(parse_qsl(want.query))
        and (not want.fragment or here.fragment == want.fragment)
    )


def _text(table: dict, key: str, where: str) -> str:
    value = table.get(key)
    if not isinstance(value, str) or not value.strip():
        raise StoreError(f"need {key} (text) under {where} in {CONFIG}")
    return value


def _number(table: dict, key: str, default: float, lowest: float) -> float:
    value = table.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int | float) or value < lowest:
        raise StoreError(f"{key} under {TABLE} must be a number of at least {lowest}")
    return value


def _switch(table: dict, key: str) -> bool | None:
    value = table.get(key)
    if value is not None and not isinstance(value, bool):
        raise StoreError(f"{key} under {TABLE} must be true or false")
    return value


def _filled(url: str, ids: dict, where: str) -> str:
    def value(match: re.Match) -> str:
        key = match.group(1)
        found = ids.get(key)
        if not isinstance(found, str) or not ID.fullmatch(found):
            raise StoreError(
                f"{where}: need {key} (letters, digits, _ . -) under [store.portal.ids]"
            )
        return found

    return re.sub(r"\{([^{}]*)\}", value, url)


def _extra_words(table: dict) -> tuple[str, ...]:
    """The words a project adds to the built-in ones; there is no key that takes one away."""
    words = table.get("refuse_words", [])
    if not isinstance(words, list) or not all(
        isinstance(word, str) and letters(word) for word in words
    ):
        raise StoreError(f"refuse_words under {TABLE} must be a list of words")
    return tuple(letters(word) for word in words)


def _page(table: object, ids: dict, hosts: tuple, extra: tuple, auto: bool) -> Page:
    where = "[[store.portal.pages]]"
    if not isinstance(table, dict):
        raise StoreError(f"{where} must be a table")
    name = _text(table, "name", where)
    fields = table.get("fields")
    if not isinstance(fields, dict) or not fields:
        raise StoreError(f"need a fields table under {where} in {CONFIG}")
    for field in fields:
        if not NAME.fullmatch(field):
            raise StoreError(f"field names under {where} use letters, digits, _ . -")
        _text(fields, field, where)
    save = label = ""
    if auto or "save" in table or "save_label" in table:
        save, label = _text(table, "save", where), _text(table, "save_label", where)
    word = refused_word(save, label, *fields, *fields.values(), extra=extra)
    if word:
        raise StoreError(f"page {name!r}: a listed control is refused, it reads as {word!r}")
    url = _filled(_text(table, "url", where), ids, f"page {name!r}")
    check_address(url, hosts, f"url of page {name!r}")
    saved = table.get("saved", "")
    if not isinstance(saved, str):
        raise StoreError(f"saved under {where} must be a selector")
    ready = _text(table, "ready", where)
    return Page(name, url, ready, save, label, saved, dict(fields))


def load(cwd: Path) -> Settings:
    """The [store.portal] table, checked; StoreError unless the tools are switched on."""
    table = section(cwd, "portal")
    if table.get("enabled") is not True:
        raise StoreError(f"the portal tools are off; set enabled = true under {TABLE} in {CONFIG}")
    hosts = table.get("hosts")
    if (
        not isinstance(hosts, list)
        or not hosts
        or not all(isinstance(host, str) and HOST.fullmatch(host.lower()) for host in hosts)
    ):
        raise StoreError(f"need hosts (a list of host names) under {TABLE} in {CONFIG}")
    hosts = tuple(host.lower() for host in hosts)
    ids = table.get("ids", {})
    pages = table.get("pages")
    if not isinstance(ids, dict) or not isinstance(pages, list) or not pages:
        raise StoreError(f"need [[store.portal.pages]] entries in {CONFIG}; ids must be a table")
    extra = _extra_words(table)
    auto = _switch(table, "auto_save") is True
    pages = tuple(_page(page, ids, hosts, extra, auto) for page in pages)
    names = [name for page in pages for name in page.fields]
    doubled = sorted({name for name in names if names.count(name) > 1})
    if doubled:
        raise StoreError(f"field name used on two pages: {', '.join(doubled)}")
    top = repo_top(cwd)
    files = {
        key: (top / _text(table, key, TABLE)).resolve() if key in table else None
        for key in ("listing", "draft_file")
    }
    login = check_address(_text(table, "login_url", TABLE), hosts, "login_url")
    return Settings(
        hosts=hosts,
        login_url=login,
        signed_in=_text(table, "signed_in", TABLE),
        pages=pages,
        pause=_number(table, "pause_seconds", 2, 1),
        timeout=_number(table, "timeout_seconds", 30, 1),
        login_wait=int(_number(table, "login_wait_seconds", 600, 1)),
        headed=_switch(table, "headed"),
        listing=files["listing"],
        draft=files["draft_file"],
        refused=extra,
        auto_save=auto,
        save_wait=int(_number(table, "save_wait_seconds", 600, 1)),
    )


def chosen(cwd: Path, given: str | None, configured: Path | None, flag: str, key: str) -> Path:
    """The file of an argument (relative to the working folder), else of the config key."""
    path = (cwd / given).resolve() if given else configured
    if not path:
        raise StoreError(f"need {flag} FILE or {key} under {TABLE} in {CONFIG}")
    return path


def normalised(text: str) -> str:
    """One form for a text however a file or a browser field spells its line ends and spaces."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    return "\n".join(line.rstrip() for line in text.split("\n")).strip()


def load_texts(path: Path, names: set[str], allow_empty: bool = False) -> dict[str, str]:
    """The fields table of a .toml or .json file; unknown names and empty texts are refused."""
    if not path.is_file():
        raise StoreError(f"{path.name}: no such file")
    try:
        body = path.read_text(encoding="utf-8-sig")
        data = tomllib.loads(body) if path.suffix == ".toml" else json.loads(body)
    except ValueError as error:
        raise StoreError(f"{path.name}: not readable as {path.suffix or 'JSON'}") from error
    fields = data.get("fields") if isinstance(data, dict) else None
    if not isinstance(fields, dict) or not fields:
        raise StoreError(f"{path.name}: need a fields table with one text per field name")
    texts = {}
    for name, text in fields.items():
        if name not in names:
            raise StoreError(f"{path.name}: {name!r} is not a field of {TABLE}")
        if not isinstance(text, str) or not (allow_empty or normalised(text)):
            raise StoreError(f"{path.name}: {name!r} needs a text; a field is never emptied")
        texts[name] = normalised(text)
    return texts


def write_texts(path: Path, texts: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps({"fields": texts}, ensure_ascii=False, indent=2) + "\n"
    path.write_text(body, encoding="utf-8", newline="\n")


def differences(draft: dict[str, str], wanted: dict[str, str]) -> list[str]:
    return [name for name, text in wanted.items() if draft.get(name) != text]


def diff_lines(draft: dict[str, str], wanted: dict[str, str]) -> list[str]:
    lines: list[str] = []
    for name in differences(draft, wanted):
        lines += difflib.unified_diff(
            draft.get(name, "").split("\n"),
            wanted[name].split("\n"),
            f"draft {name}",
            f"listing {name}",
            n=1,
            lineterm="",
        )
    return lines
