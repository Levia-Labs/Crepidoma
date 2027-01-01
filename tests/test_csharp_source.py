from __future__ import annotations

import random
import subprocess
from pathlib import Path

import csharp_fmt
import csharp_show
import csharp_source as cs
import csharp_statics
import pytest


def put(root, rel, text=""):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


@pytest.mark.parametrize(
    ("line", "name", "kind"),
    [
        ("public class Widget", "Widget", "type"),
        ("public readonly record struct Cell(int X);", "Cell", "type"),
        ("public delegate void Moved<T>(T at);", "Moved", "type"),
        ("public void Move(int by)", "Move", "member"),
        ("    protected T Pick<T>() where T : class", "Pick", "member"),
        ("    private int _speed = 3;", "_speed", "member"),
        ("    [SerializeField] private Widget widget;", "widget", "member"),
        ("    public bool Ready { get; private set; }", "Ready", "member"),
        ("    public bool Ready", "Ready", "member"),
        ("    int Count { get; }", "Count", "member"),
        ("    void IDisposable.Dispose()", "Dispose", "member"),
        ("    public (int, int) Bounds() => _bounds;", "Bounds", "member"),
        ("    public Widget(int id)", "Widget", "member"),
        ("        return Pick<T>();", "Pick", None),
        ("        Move(3);", "Move", None),
        ("        var next = Move(3);", "Move", None),
        ("        if (ready) Move(3);", "Move", None),
        ("        int x = a > Move(3) ? 1 : 0;", "Move", None),
        ("        Run(() => Move(3));", "Move", None),
        ("        var w = new Widget(1);", "Widget", None),
        ("        var w = new Bag { Ready = true };", "Bag", None),
        ("        await Move(3);", "Move", None),
        ("        // public void Move()", "Move", None),
        ('        Log("public void Move()");', "Move", None),
    ],
)
def test_declaration_tells_a_declaration_from_a_use(line, name, kind):
    assert cs.declaration(cs.mask(line), name) == kind


def span(text, name):
    lines = cs.mask(text).splitlines()
    start = cs.declarations(lines, name)[0]
    return start + 1, cs.extent(lines, start) + 1


@pytest.mark.parametrize(
    ("body", "last"),
    [
        ('void A()\n{\n    var s = "}";\n    // }\n}\nint b;', 5),
        ("int A => 1;\nint b;", 1),
        ("int A() => list.Sum(x =>\n{\n    return x;\n});\nint b;", 4),
        ('void A()\n{\n    var s = @"{\n}}""";\n}\n', 5),
        ('void A()\n{\n    var s = """\n    }\n    """;\n}\n', 6),
        ("public int A { get; set; } = 5;\nint b;", 1),
        ("public int[] A { get; } =\n{\n    1,\n};\nint b;", 4),
        ("public int A\n{\n    get => 1;\n}\nint b;", 4),
        ("public abstract void A(\n    int x,\n    int y);\nint b;", 3),
        ("public void A() { }\nint b;", 1),
    ],
)
def test_extent_ends_where_the_member_ends(body, last):
    assert span("public " + body if body[0] != "p" else body, "A") == (1, last)


def test_mask_keeps_shape_for_any_text():
    rng = random.Random(7)  # noqa: S311 - seeded test data
    alphabet = ["a", "{", "}", '"', "'", "@", "$", "/", "*", "\\", "\n", " "]
    for _ in range(500):
        text = "".join(rng.choice(alphabet) for _ in range(rng.randrange(60)))
        masked = cs.mask(text)
        assert len(masked) == len(text)
        assert [i for i, c in enumerate(masked) if c == "\n"] == [
            i for i, c in enumerate(text) if c == "\n"
        ]


def test_generated_strings_and_comments_never_move_a_member_end():
    rng = random.Random(11)  # noqa: S311 - seeded test data
    noise = [
        'var s = "}{";',
        "// }",
        "/* { */",
        "var c = '}';",
        'var v = @"}""{";',
        "if (x) { y(); }",
    ]
    for _ in range(200):
        body = [rng.choice(noise) for _ in range(rng.randrange(1, 8))]
        text = "\n".join(["public void A()", "{", *body, "}", "public int b;"])
        assert span(text, "A") == (1, len(body) + 3)


def test_config_defaults_and_override(tmp_path):
    assert cs.load_config(tmp_path)["max_lines"] == 300
    put(tmp_path, "crepidoma.toml", '[csharp]\nmax_lines = 200\nroots = ["Code"]\n')
    config = cs.load_config(tmp_path)
    assert (config["max_lines"], config["roots"]) == (200, ["Code"])


@pytest.mark.parametrize(
    "text", ["[csharp\n", '[csharp]\nmax_lines = "x"\n', "csharp = 1\n", "[csharp]\nroots = [1]\n"]
)
def test_bad_config_is_a_usage_error(tmp_path, text):
    put(tmp_path, "crepidoma.toml", text)
    with pytest.raises(cs.UsageError):
        cs.load_config(tmp_path)


@pytest.mark.parametrize("git", [True, False])
def test_grep_and_line_counts_with_and_without_git(tmp_path, git):
    if git:
        subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    put(tmp_path, "Assets/Game/A.cs", "class A\n{\n    A widget;\n}\n")
    put(tmp_path, "Assets/Game/B.cs", "class Ab { }")
    put(tmp_path, "Assets/Game/notes.txt", "A")
    specs = cs.specs({"roots": ["Assets"]}, "cs")
    assert cs.grep(tmp_path, ["A"], specs) == [
        ("Assets/Game/A.cs", 1, "class A"),
        ("Assets/Game/A.cs", 3, "    A widget;"),
    ]
    assert cs.line_counts(tmp_path, specs) == {"Assets/Game/A.cs": 4, "Assets/Game/B.cs": 1}
    assert sorted(cs.list_files(tmp_path, specs)) == ["Assets/Game/A.cs", "Assets/Game/B.cs"]


def test_bound_limits_lines_and_bytes():
    rows = ["x" * 100] * 50
    out = cs.bound(rows)
    assert len(out) <= 20 and len("\n".join(out).encode()) <= 1024 and "more" in out[-1]
    assert cs.bound(["a"]) == ["a"]


def repository(folder, *files):
    folder.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    for rel in files:
        put(folder, rel, "class Needle { }\n")
    return folder


def commit(folder):
    git = ["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "x"], check=True)


@pytest.mark.parametrize("folder", ["", "apps/the game"], ids=["root", "nested"])
def test_submodules_and_nested_repositories_are_searched(tmp_path, folder):
    top = repository(tmp_path / "top")
    project = top / folder
    put(project, "Assets/Own.cs", "class Needle { }\n")
    library = repository(tmp_path / "library", "Code/Tracked.cs")
    commit(library)
    allow = ["-c", "protocol.file.allow=always"]
    where = (Path(folder) / "Assets/Module").as_posix()
    add = ["git", "-C", str(top), *allow, "submodule", "add", "-q", str(library), where]
    subprocess.run(add, check=True)
    put(project, "Assets/Module/Code/New.cs", "class Needle { }\n")
    nested = repository(project / "Assets/Cloned", "Inner.cs", "notes.md")
    repository(nested / "Deeper", "Deep.cs")
    repository(project / "Tools", "Outside.cs")
    expected = [
        "Assets/Cloned/Deeper/Deep.cs",
        "Assets/Cloned/Inner.cs",
        "Assets/Module/Code/New.cs",
        "Assets/Module/Code/Tracked.cs",
        "Assets/Own.cs",
    ]
    assert cs.list_files(project, ["Assets/*.cs"]) == expected
    assert [path for path, *_ in cs.grep(project, ["Needle"], ["Assets/*.cs"])] == expected
    assert sorted(cs.line_counts(project, ["Assets/*.cs"])) == expected


@pytest.mark.parametrize("folder", ["", "apps/[the] game"], ids=["root", "nested"])
def test_a_root_with_glob_characters_is_a_name_not_a_pattern(tmp_path, monkeypatch, folder):
    top = repository(tmp_path / "top")
    project = top / folder
    put(project, "Assets/[Game]/Kept [1].cs", "class Needle { }\n")
    # Read as a pattern, `[Game]` matches the folder `G` and never its own.
    put(project, "Assets/G/Decoy.cs", "class Needle { }\n")
    commit(top)
    put(project, "Assets/[Game]/New.cs", "class Needle { }\n")
    specs = cs.specs({"roots": ["Assets/[Game]"]}, "cs")
    expected = ["Assets/[Game]/Kept [1].cs", "Assets/[Game]/New.cs"]
    assert cs.list_files(project, specs) == expected
    assert [path for path, *_ in cs.grep(project, ["Needle"], specs)] == expected
    assert sorted(cs.line_counts(project, specs)) == expected
    monkeypatch.chdir(project)
    assert csharp_fmt.holds_sources(project, "Assets/[Game]")
    assert csharp_fmt.sources(project, ["Assets/[Game]"]) == expected
    assert csharp_show.locate(project, {"roots": []}, "Kept [1].cs")[1] == expected[0]


def test_any_folder_name_selects_exactly_its_own_files(tmp_path):
    rng = random.Random(5)  # noqa: S311 - seeded test data

    def names(alphabet, count):
        drawn = ("".join(rng.choices(alphabet, k=rng.randrange(1, 7))) for _ in range(count))
        return sorted({name.strip(" .") for name in drawn} - {""})

    # The matcher that stands in for git takes any name, ones Windows cannot create included.
    every = names("ab[]*?!^:\\-{} .", 300)
    for name in every:
        matches = cs._matcher(cs.specs({"roots": [name]}, "cs"))
        assert [other for other in every if matches(f"{other}/x.cs")] == [name]
    top = repository(tmp_path / "top")
    made = names("ab[]!^-{} .", 25)
    for name in made:
        put(top, f"Assets/{name}/x.cs")
    for name in made:
        specs = cs.specs({"roots": [f"Assets/{name}"]}, "cs")
        assert cs.list_files(top, specs) == [f"Assets/{name}/x.cs"]


@pytest.mark.parametrize("folder", ["", "apps/the game"], ids=["root", "nested"])
def test_statics_reads_a_submodule_root(tmp_path, monkeypatch, capsys, folder):
    top = repository(tmp_path / "top")
    project = top / folder
    put(project, "ProjectSettings/ProjectVersion.txt")
    library = repository(tmp_path / "library")
    put(library, "Run/Held.cs", "class Held { static int n; }\n")
    commit(library)
    where = (Path(folder) / "Assets/[Kit]").as_posix()
    add = ["git", "-C", str(top), "-c", "protocol.file.allow=always", "submodule", "add", "-q"]
    subprocess.run([*add, str(library), where], check=True)
    monkeypatch.chdir(project)
    for argv in ([], ["--root", "Assets/[Kit]"], ["--root", "Assets/[Kit]/Run"]):
        assert csharp_statics.main(argv) == 1
        assert "Assets/[Kit]/Run/Held.cs:1 Held.n" in capsys.readouterr().out
