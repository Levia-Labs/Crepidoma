"""Tests for `scrub_hidden_paths`. Real-looking absolute paths are built from pieces."""

import random

import pytest
import scrub_hidden_paths as paths

KNOWN = paths.known_paths(["tools/run.py", "docs/adr/one.md", ".state/x.baseline", "README.md"])
SLASH = "/"


def found(line: str, file: str = "tools/x.py") -> list[str]:
    return paths.findings(line, file, KNOWN)


@pytest.mark.parametrize(
    "path",
    [
        "Q:" + "/Unity/Rocket",
        "Q:" + "\\Team Items\\Rocket",
        SLASH + "q/Unity/Rocket",
        SLASH + "home/kim/rocket",
        SLASH + "Users/kim/rocket",
        SLASH + "Volumes/Disk/rocket",
        SLASH + "opt/rocket/bin",
        "\\\\" + "nas01\\builds\\rocket",
        "file://" + "/Q:" + "/Unity",
    ],
)
def test_absolute_paths_are_found_in_code_tests_and_docs(path: str):
    for file in ("tools/x.py", "tests/test_x.py", "docs/x.md"):
        assert found(f"root = {path}", file), (file, path)


def test_visibly_fake_absolute_paths_pass_in_tests_and_docs_only():
    line = "open /tmp" + "/work/repo/a.md"
    assert found(line, "tests/test_x.py") == []
    assert found(line, "README.md") == []
    assert found(line, "taskfiles/x/Taskfile.yml")


@pytest.mark.parametrize(
    "line",
    [
        "#!/usr/bin/env python3",
        "see https://example.com/home/page",
        "usage: tool --out C:/... <root>" + SLASH + "home/x",
        'print(f"{name}:\\n")',
        'pattern = r"\\bword\\b"',
        'scheme = "file://"',
    ],
)
def test_text_that_only_looks_absolute_passes(line: str):
    assert found(line) == []


def test_user_and_program_folders_count_in_shipped_files():
    assert found('os.environ["X"] + "App' + 'Data"')
    assert found("cd ~" + "/Documents")
    assert found("read ~/.claude/settings.json") == []
    assert found("needs App" + "Data", "docs/x.md") == []


@pytest.mark.parametrize(
    "line",
    [
        'SOURCE = "Assets/Rocket"',
        'SOURCE = "rocket/scripts"',
        'run(["find", "Assets/Rocket/Scripts"])',
        'out = root / "Builds" / "Players"',
        "- python ci/steps/build.py",
        'cmd = f"{root}/Assets/Rocket"',
        'path = "Assets\\\\Rocket\\\\Data"',
        "x = 'web app/src/Rocket.tsx'.split()",
    ],
)
def test_project_layouts_in_shipped_files_are_found(line: str):
    assert found(line, "taskfiles/x/Taskfile.yml"), line


@pytest.mark.parametrize(
    "line",
    [
        'a = "Assets/Editor"',
        'a = "ProjectSettings/ProjectVersion.txt"',
        'a = "Assets/**/*.meta"',
        'a = "tools/run.py"',
        'a = "docs/adr"',
        'a = "docs/new.md"',
        'a = ".claude/agents" or ".state/x.baseline"',
        'a = "origin/main refs/heads/x application/json n/a OWNER/NAME"',
        'help="pass/fail and/or count"',
        'url = f"{api}/v1/messages"',
        '"repo": "Owner/Name"',
        'note = "use Parse/TryParse or Convert.ToInt32/ToDouble"',
        '"""Read and/or Write."""',
    ],
)
def test_vendor_names_own_paths_and_prose_pass(line: str):
    assert found(line) == [], line


def test_layouts_are_not_checked_in_tests_and_docs():
    for file in ("tests/test_x.py", "docs/x.md", "plugins/p/tests/test_y.py"):
        assert found('a = "Assets/Rocket"', file) == []
    assert paths.reaches_consumers("templates/README.md")
    assert not paths.reaches_consumers("tools/README.md")


BACK = "\\"
FORWARD = [
    "D:" + BACK + "work" + BACK + "<x>",
    "C:" + BACK + "src" + BACK + "<x>",
    BACK * 2 + "wsl$" + BACK + "...",
    BACK * 2 + "10.0." + "0.7" + BACK + "builds",
    BACK * 2 + "nas" + BACK + "2024out",
    "D:" + BACK + "@x",
    "D:" + BACK + "#x",
    "D:" + BACK + "[x]",
    SLASH + SLASH + "server/share",
    SLASH + "cygdrive/d/...",
]


@pytest.mark.parametrize("path", FORWARD)
def test_drive_and_share_paths_are_findings_wherever_they_stand(path: str):
    for file in ("tools/x.py", "tests/test_x.py", "docs/x.md", "commit-message.md"):
        assert found(f"see {path} for it", file), (file, path)


def test_links_without_a_scheme_and_comments_are_no_share():
    for line in ("src=" + '"//cdn.jsdelivr.net/npm/x"', "a //= b", "x = y // 2", "//! note"):
        assert paths.absolute_paths(line) == [], line


@pytest.mark.parametrize("pair", ["Windows/Linux", "Client/Server", "Read/Write"])
def test_a_pair_of_plain_words_is_no_path(pair: str):
    assert found(f'MODE = "{pair}"') == []
    assert found(f'MODE = "{pair}/Rocket"')


@pytest.mark.parametrize("unit", ["ns/op", "MB/s", "allocs/op", "B/op", "KiB/s", "req/s"])
def test_a_unit_of_measure_is_no_path(unit: str):
    assert found(f'METRIC = "{unit}"') == [], unit


def test_a_folder_that_only_looks_like_a_unit_is_still_found():
    assert found('a = "rocket/s.py"')
    assert found('a = "Rocket/op"')


def test_a_drive_alone_is_no_private_path():
    for letter in "CQZ":
        for drive in (letter + ":" + BACK, letter + ":" + BACK * 2, letter + ":" + SLASH):
            for line in (f'"{drive}"', f"WIN='{drive}'", f"see {drive} now", f"on {drive}"):
                assert found(line, "tests/test_x.py") == [], line


def test_a_drive_with_any_folder_is_found():
    rng = random.Random(7)  # noqa: S311
    for _ in range(30):
        name = "".join(rng.choices("qwxzkv", k=rng.randint(2, 9)))
        drive = rng.choice("CDEFQXZ") + ":" + rng.choice([BACK, BACK * 2, SLASH])
        assert found(f'"{drive}{name}"', "tests/test_x.py"), drive + name
    drive = "Q:" + BACK * 2
    joined = f'Path("{drive}") / "Team" / "Rocket"'
    assert found(joined, "tests/test_x.py")


@pytest.mark.parametrize(
    "line",
    [
        '<a href="//cdn/x.js">',
        "<script src='//host/lib/x.js'>",
        "<form action=//host/send>",
        "body { background: url(//host/a.png) }",
        "PAGE = '<link href=" + BACK + '"//host/b.css' + BACK + "\">'",
    ],
)
def test_a_link_without_a_scheme_in_html_or_css_is_no_share(line: str):
    assert found(line, "tests/test_x.py") == [], line


def test_a_share_outside_a_link_is_still_found():
    share = SLASH * 2 + "nas/builds"
    for line in (f'root = "{share}"', f"copy from {share}", f"srcdir={share}"):
        assert found(line, "tests/test_x.py"), line
