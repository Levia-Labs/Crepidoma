import contextlib
import json
import random
import struct

import pytest
import store_image_size
import store_unity_check as unity

PNG = b"\x89PNG\r\n\x1a\n"


def png(width, height):
    return PNG + struct.pack(">I4sII", 13, b"IHDR", width, height) + b"\x08\x06\0\0\0"


def jpeg(width, height):
    app = b"\xff\xe0" + struct.pack(">H", 4) + b"ab"
    frame = b"\xff\xc2" + struct.pack(">HBHHB", 8, 8, height, width, 0)
    return b"\xff\xd8" + app + frame + b"\xff\xd9"


def add(package, name, data=b"x"):
    """A file with the .meta files Unity would write for it and its folders."""
    path = package / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    parts = name.split("/")
    for count in range(1, len(parts) + 1):
        item = "/".join(parts[:count])
        if not unity.hidden(item):
            (package / f"{item}.meta").write_bytes(b"guid: 0123456789abcdef")


@pytest.fixture(params=["Assets/Game", "client app/Assets/My Kit/Tool"])
def package(request, tmp_path, monkeypatch):
    folder = tmp_path / request.param
    root = tmp_path / request.param.split("Assets")[0]
    marker = root / "ProjectSettings" / "ProjectVersion.txt"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("m_EditorVersion: 0000.0.0f0", encoding="utf-8")
    add(folder, "Documentation/Guide.pdf")
    add(folder, "LICENSE.md")
    add(folder, "Samples/Scene.unity")
    add(folder, "Runtime/Thing.cs")
    (tmp_path / "icon.png").write_bytes(png(16, 16))
    monkeypatch.chdir(tmp_path)
    return folder


def run(package, *extra):
    return unity.main(["--package", str(package), "--image", "icon.png=16x16", *extra])


def test_complete_package_passes(package, capsys):
    assert run(package) == 0
    assert "ok unity check: 1 image(s)" in capsys.readouterr().out


@pytest.mark.parametrize("name", ["tool.exe", "art/photo.JPG", "clip.mp4", "legacy.js", "a.gz"])
def test_forbidden_types_fail_and_can_be_permitted(package, capsys, name):
    add(package, name)
    assert run(package) == 1
    assert "forbidden type" in capsys.readouterr().out
    assert run(package, "--permit", "." + name.rsplit(".", 1)[1]) == 0


@pytest.mark.parametrize(
    ("victim", "kind"),
    [
        ("Documentation/Guide.pdf", "docs"),
        ("LICENSE.md", "license"),
        ("Samples/Scene.unity", "samples"),
    ],
)
def test_required_content(package, capsys, victim, kind):
    (package / victim).unlink()
    (package / f"{victim}.meta").unlink()
    assert run(package) == 1
    assert f"required {kind} not found" in capsys.readouterr().out
    assert run(package, "--skip", kind) == 0


def test_meta_files_and_hidden_folders(package, capsys):
    (package / "Documentation~").mkdir()
    (package / "Documentation~" / "index.md").write_text("text", encoding="utf-8")
    assert run(package) == 0
    (package / "Runtime" / "Thing.cs.meta").unlink()
    (package / "gone.meta").write_bytes(b"x")
    assert run(package) == 1
    out = capsys.readouterr().out
    assert "no .meta file: Runtime/Thing.cs" in out
    assert "without its asset: gone.meta" in out


def test_declared_package_samples_count(package):
    for name in ("Samples/Scene.unity", "Samples/Scene.unity.meta", "Samples.meta"):
        (package / name).unlink()
    (package / "Samples").rmdir()
    add(package, "Examples/a.prefab")
    assert run(package) == 1
    add(package, "package.json", json.dumps({"samples": [{"path": "Examples"}]}).encode())
    assert run(package) == 0


def test_limits_and_their_overrides(package, capsys):
    assert run(package, "--max-bytes", "3") == 1
    assert "is over 3 B" in capsys.readouterr().out
    below_assets = len(unity.path_prefix(package) + "Documentation/Guide.pdf")
    assert run(package, "--max-path", str(below_assets)) == 1
    assert run(package, "--max-path", str(below_assets + 1)) == 0
    assert run(package, "--max-path", "x") == 2


def test_images(package, capsys, tmp_path):
    (tmp_path / "shot.jpg").write_bytes(jpeg(40, 20))
    assert run(package, "--image", "shot.jpg=30x20+") == 0
    assert run(package, "--image", "shot.jpg=30x20") == 1
    assert "is 40x20, wanted 30x20" in capsys.readouterr().out
    assert run(package, "--image", "absent.png=1x1") == 1
    assert run(package, "--image", "shot.jpg=wide") == 2


def test_unlisted_images_are_never_a_silent_pass(package, capsys):
    assert unity.main(["--package", str(package)]) == 2
    assert unity.main(["--package", str(package), "--no-images"]) == 0
    assert "NOT checked" in capsys.readouterr().out


def test_config_supplies_package_and_images(package, tmp_path):
    (tmp_path / "crepidoma.toml").write_text(
        f'[store.unity]\npackage = "{package.relative_to(tmp_path).as_posix()}"\n'
        '[store.unity.images]\n"icon.png" = "16x16"\n',
        encoding="utf-8",
    )
    assert unity.main([]) == 0


def test_empty_package_fails(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "Empty").mkdir()
    assert unity.main(["--package", "Empty", "--no-images"]) == 1
    assert "holds no file" in capsys.readouterr().out


def test_image_headers_round_trip_and_reject_noise(tmp_path):
    rng = random.Random(3)  # noqa: S311 - seeded test data
    path = tmp_path / "image"
    for _ in range(100):
        width, height = rng.randint(1, 65535), rng.randint(1, 65535)
        for make in (png, jpeg):
            data = make(width, height)
            path.write_bytes(data)
            assert store_image_size.image_size(path) == (width, height)
            cut = data[: rng.randint(0, len(data))] + rng.randbytes(rng.randint(0, 12))
            path.write_bytes(cut)
            with contextlib.suppress(ValueError):
                store_image_size.image_size(path)
