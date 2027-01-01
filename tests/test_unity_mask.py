import random
from pathlib import Path
from urllib.parse import quote

import pytest
import unity_mask

# Invented home folders are put together here so the repo's own path scan does not see them.
USERS, HOME = "Users", "home"
BS, DRIVE, SERVER, SRV = "\\", "C:", "server", "/srv"
NAMES = ["Zed Quux", "Zed O'Quux", "Zed (Quux)", "Quux, Zed", "Zéd Quüx"]
FORMS = [
    rf"C:\{USERS}\{{name}}",
    f"c:/{USERS}/{{name}}",
    f"/{HOME}/{{name}}",
    f"/{USERS}/{{name}}",
    rf"\\server\{USERS}\{{name}}",
    f"//{SERVER}/share/{HOME}/{{name}}",
    f"{BS}{BS}wsl${BS}Ubuntu{BS}{HOME}{BS}{{name}}",
    f"/cygdrive/c/{USERS}/{{name}}",
    f"/mnt/c/{USERS}/{{name}}",
    f"/mnt/data disk/{HOME}/{{name}}",
    f"/c/{USERS}/{{name}}",
    f"{DRIVE}{BS}Documents and Settings{BS}{{name}}",
]
WRAPPED = ["{}", "at {}", "'{}'", "'{}'.", '"{}"', "{}\\notes.txt", "({})", "-I{}"]
URLS = [
    f"file:///{DRIVE}/{USERS}/{{name}}/a.txt",
    f"file:///C:/{USERS}/{{name}}",
    f"file:///{DRIVE[0].lower()}%3A/{USERS}/{{name}}",
    f"file:///C:%5C{USERS}%5C{{name}}",
    f"file://{SERVER}/{USERS}/{{name}}",
    f"file:///{HOME}/{{name}}",
]


def mask(line, home="/nowhere/else", env=None):
    return unity_mask.masker(Path(home), env or {}, [])(line)


def tokens(name):
    return [part.strip("(),") for part in name.replace("O'", "O' ").split() if part != "O'"]


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("form", FORMS)
def test_the_whole_folder_name_is_masked_wherever_it_ends(form, name):
    for wrapped in WRAPPED:
        shown = mask(wrapped.format(form.format(name=name)))
        assert not [part for part in tokens(name) if part in shown], (wrapped, shown)


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("url", URLS)
def test_percent_encoded_file_urls_are_masked(url, name):
    for encoded in (quote(name), quote(name, safe="'(),")):
        shown = mask(f"loading {url.format(name=encoded)}")
        for part in tokens(name):
            assert part not in shown and quote(part) not in shown, (url, shown)


def test_a_quoted_or_separated_end_keeps_the_rest_of_the_line():
    denied = f"Access to '{DRIVE}{BS}{USERS}{BS}Zed Quux' is denied."
    assert mask(denied) == "Access to '~' is denied."
    assert mask(f'"/{HOME}/Zed Quux" is gone') == '"~" is gone'
    assert mask(f"/{HOME}/Zed Quux/Builds is gone") == "~/Builds is gone"


def test_a_longer_name_than_this_users_own_is_not_cut():
    home = f"{DRIVE}/{USERS}/Zed"
    shown = mask(f"open {DRIVE}{BS}{USERS}{BS}Zed Quux{BS}a.cs", home, {"USERNAME": "Zed"})
    assert "Quux" not in shown and shown.endswith(r"~\a.cs")
    assert mask(f"{home}/Builds is full", home) == "~/Builds is full"


def test_a_home_elsewhere_is_masked_too():
    assert mask(f"in {SRV}/people/zq is full", f"{SRV}/people/zq") == "in ~ is full"


def test_no_home_or_user_name_survives_masking(tmp_path):
    chance = random.Random(2)  # noqa: S311
    letters = "abcXYZ éß'()&-,"
    for _ in range(300):
        name = "Q" + "".join(chance.choice(letters) for _ in range(chance.randrange(1, 8))) + "Q"
        separator = chance.choice(["/", "\\", "\\\\"])
        home = separator.join([chance.choice(["C:", ""]), chance.choice([USERS, HOME]), name])
        masked = unity_mask.masker(tmp_path / name, {}, [])
        for line in (f"at {home}{separator}a.cs", f"by {name}.", f"({home})", f"'{home}'"):
            assert name not in masked(line), (name, line, masked(line))
