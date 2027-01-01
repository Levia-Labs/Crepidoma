import json
import os
import random
import subprocess

import brand_check
import brand_refs
import pytest
from PIL import Image

ROOT = "/a"  # invented paths are built from pieces


@pytest.fixture
def repo(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def image(path, side=(192, 192), mode="RGB", **options):
    path.parent.mkdir(parents=True, exist_ok=True)
    colour = (10, 20, 30, 120) if mode == "RGBA" else (10, 20, 30)
    Image.new(mode, side, colour).save(path, **options)


HEAD = """<!doctype html><head>
<link rel="icon" href="/favicon.ico" sizes="16x16 32x32">
<link rel="apple-touch-icon" href="touch.png" sizes="180x180">
<link rel="manifest" href="/site.webmanifest">
<meta property="og:image" content="https://example.com/app/card%20one.png?v=2">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
</head>"""


def page(folder, html):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "index.html").write_text(html, encoding="utf-8")


def manifest(folder, *icons):
    text = json.dumps({"icons": list(icons)})
    (folder / "site.webmanifest").write_text(text, encoding="utf-8")


def site(folder):
    page(folder, HEAD)
    image(folder / "favicon.ico", (32, 32), "RGBA", sizes=[(16, 16), (32, 32)])
    image(folder / "touch.png", (180, 180))
    image(folder / "card one.png", (1200, 630))
    image(folder / "icons" / "a.png")
    manifest(folder, {"src": "icons/a.png", "sizes": "192x192", "type": "image/png"})


def check(folder, *extra):
    return brand_check.main([str(folder), "--site-url", "https://example.com/app/", *extra])


@pytest.mark.parametrize("folder", ["public", "web apps/shop \u00e9/dist"])
def test_correct_folder_passes(repo, capsys, folder):
    site(repo / folder)
    assert check(repo / folder) == 0
    assert "4 files checked" in capsys.readouterr().out


@pytest.mark.parametrize(
    "change,expected",
    [
        (lambda f: (f / "touch.png").unlink(), "missing"),
        (lambda f: image(f / "touch.png", (100, 100)), "180x180"),
        (lambda f: image(f / "touch.png", (180, 180), "RGBA"), "transparent"),
        (lambda f: image(f / "favicon.ico", (16, 16), "RGBA", sizes=[(16, 16)]), "32x32"),
        (lambda f: image(f / "icons" / "a.png", format="JPEG"), "JPEG"),
        (lambda f: image(f / "icons" / "a.png", (192, 100)), "square"),
        (lambda f: image(f / "card one.png", (600, 315)), "1200x630"),
        (lambda f: (f / "card one.png").write_bytes(b"x"), "not a readable image"),
        (lambda f: (f / "site.webmanifest").write_text("{", encoding="utf-8"), "manifest"),
    ],
)
def test_each_fault_is_found(repo, capsys, change, expected):
    site(repo / "public")
    change(repo / "public")
    assert check(repo / "public") == 1
    assert expected in capsys.readouterr().out


def test_weight_limits_and_report(repo, capsys):
    site(repo / "public")
    assert check(repo / "public", "--max-share-kb", "1", "--report", "r.txt") == 1
    assert "KB" in capsys.readouterr().out
    assert "card one.png" in (repo / "r.txt").read_text(encoding="utf-8")
    assert check(repo / "public", "--max-icon-kb", "1000") == 0


def test_maskable_must_be_opaque(repo, capsys):
    site(repo / "public")
    image(repo / "public" / "m.png", (512, 512), "RGBA")
    manifest(repo / "public", {"src": "/m.png", "sizes": "512x512", "purpose": "maskable any"})
    assert check(repo / "public") == 1
    assert "maskable" in capsys.readouterr().out


def test_reference_outside_the_folder(repo, capsys):
    image(repo / "secret.png")
    page(repo / "public", '<link rel="icon" href="../secret.png">')
    assert check(repo / "public") == 1
    assert "outside" in capsys.readouterr().out


def test_nothing_checked_is_never_a_pass(repo, capsys):
    (repo / "empty").mkdir()
    assert check(repo / "empty") == 2
    assert check(repo / "absent") == 2
    page(repo / "empty", "<p>no icons</p>")
    assert check(repo / "empty") == 1
    assert "no image was checked" in capsys.readouterr().out
    page(repo / "empty", '<meta property="og:image" content="https://cdn.example.com/x.png">')
    assert check(repo / "empty") == 1
    assert "1 skipped" in capsys.readouterr().out


def test_build_tool_manifest_is_not_a_web_manifest(repo):
    site(repo / "public")
    (repo / "public" / "manifest.json").write_text('{"src/a.ts": {}}', encoding="utf-8")
    assert check(repo / "public") == 0


def test_output_survives_a_piped_console(repo):
    page(repo / "d", '<link rel="icon" href="\u4e2d\U0001f600.png">')
    done = subprocess.run(
        ["uv", "run", "--no-project", "--python", ">=3.12", brand_check.__file__, "d"],
        capture_output=True,
        env={**os.environ, "PYTHONIOENCODING": "cp1252:strict"},
        check=False,
    )
    assert done.returncode == 1, done.stderr
    assert "\u4e2d" in done.stdout.decode("utf-8")


def test_local_paths_never_leave_the_folder(tmp_path):
    root = tmp_path.resolve()
    rng = random.Random(3)  # noqa: S311 - repeatable inputs
    parts = ["..", ".", "a", "%2e%2e", "%2F", "\\", "/", "c:", "?q", "#f", " ", "%00"]
    for _ in range(600):
        url = "".join(rng.choice(parts) + rng.choice(["/", ""]) for _ in range(rng.randrange(1, 7)))
        kind, path = brand_refs.local_path(url, root / "sub", root, None)
        assert kind in ("local", "outside", "remote")
        if kind == "local":
            assert path == root or root in path.parents


def test_report_replaces_a_file_only_with_force(repo, capsys):
    site(repo / "public")
    assert check(repo / "public", "--report", "public/index.html") == 1
    assert "--force" in capsys.readouterr().err
    assert (repo / "public" / "index.html").read_text(encoding="utf-8") == HEAD
    assert check(repo / "public", "--report", "public/index.html", "--force") == 0


def test_missing_folder_names_the_argument_and_key(repo, capsys):
    assert brand_check.main([]) == 2
    assert "DIR or [brand.check] dir" in capsys.readouterr().err


def test_broken_svg_and_control_characters(repo, capsys):
    page(repo / "d", '<link rel="icon" href="a.svg"><link rel="icon" href="b&#27;[2J&#10;.png">')
    (repo / "d" / "a.svg").write_text("<html></html>", encoding="utf-8")
    assert check(repo / "d") == 1
    out = capsys.readouterr().out
    assert "is not an SVG" in out and "\x1b" not in out


def test_each_share_image_keeps_its_own_size(repo, capsys):
    metas = '<meta property="og:image" content="{}"><meta property="og:image:width" content="{}">'
    metas += '<meta property="og:image:height" content="{}">'
    page(repo / "d", metas.format("wide.png", 1200, 630) + metas.format("square.png", 600, 600))
    image(repo / "d" / "wide.png", (1200, 630))
    image(repo / "d" / "square.png", (600, 600))
    assert check(repo / "d") == 0
    page(repo / "d", metas.format("wide.png", 600, 600) + metas.format("square.png", 600, 600))
    assert check(repo / "d") == 1
    assert "wide.png: is declared 600x600" in capsys.readouterr().out


@pytest.mark.parametrize(
    "base,folder",
    [
        ("assets/", "docs/assets"),
        ("../shared/", "shared"),
        ("/static/", "static"),
        ("https://example.com/app/cdn/", "cdn"),
    ],
)
def test_base_href_applies_to_relative_references(repo, base, folder):
    head = f'<base href="{base}"><link rel="icon" href="i.png">'
    head += '<link rel="manifest" href="m.webmanifest">'
    head += '<meta property="og:image" content="card.png">'
    page(repo / "d" / "docs", head)
    target = repo / "d" / folder
    image(target / "i.png")
    image(target / "card.png", (1200, 630))
    (target / "m.webmanifest").write_text('{"icons": [{"src": "i.png"}]}', encoding="utf-8")
    assert check(repo / "d") == 0


@pytest.mark.parametrize(
    "base,url,expected",
    [
        ("..", "i.png", "/i.png"),
        (".", "i.png", "/docs/i.png"),
        ("sub", "i.png", "/docs/i.png"),
        ("../..", "i.png", "/i.png"),
        ("/a/b/..", "i.png", f"{ROOT}/i.png"),
        ("/a/./b/", "i.png", "/a/b/i.png"),
        ("?v=1", "i.png", "/docs/i.png"),
        ("sub/?x=a/b", "../i.png?v=2", "/docs/i.png?v=2"),
        ("https://example.com/app/x/..", "i.png", "https://example.com/app/i.png"),
        ("//cdn.example.com/a/b/..", "i.png", "//cdn.example.com/a/i.png"),
    ],
)
def test_base_and_reference_follow_url_rules(tmp_path, base, url, expected):
    page_path = tmp_path / "docs" / "index.html"
    assert brand_refs.rebased(url, base, page_path, tmp_path, None) == expected
