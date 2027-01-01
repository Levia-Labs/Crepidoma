"""Archive type, nesting, top folders and package content: nothing hides from the deny list."""

import gzip
import io
import json
import tarfile
import zipfile
from pathlib import Path

import pkg_archive
import pkg_build
import pkg_check
import pytest


def zipped(files: dict[str, bytes], compression: int = zipfile.ZIP_DEFLATED) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def tarred(files: dict[str, bytes], mode: str = "w:gz") -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode=mode) as archive:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def check(tmp_path: Path, monkeypatch, name: str, data: bytes) -> int:
    monkeypatch.chdir(tmp_path)
    (tmp_path / name).write_bytes(data)
    return pkg_build.main(["check", name])


def test_a_zip_appended_to_a_tarball_does_not_replace_it(tmp_path, monkeypatch, capsys):
    data = tarred({"package/.env": b"A=1", "package/a.js": b"1"}) + zipped({"clean.js": b"1"})
    assert check(tmp_path, monkeypatch, "g-1.tgz", data) == 1
    assert ".env" in capsys.readouterr().out


@pytest.mark.parametrize(
    "name,data",
    [
        ("g.tgz", zipped({"a.js": b"1"})),
        ("g.tar.gz", zipped({"a.js": b"1"})),
        ("g.whl", tarred({"a.py": b"1"})),
        ("g.whl", tarred({"a.py": b"1"}, "w") + zipped({"a.py": b"1"})),
        ("g.tar", tarred({"a.py": b"1"})),
        ("g.bin", zipped({"a.py": b"1"})),
    ],
)
def test_suffix_and_content_must_agree(tmp_path, monkeypatch, name, data):
    assert check(tmp_path, monkeypatch, name, data) == 2


SECRET = [
    "prod.env",
    ".env/token",
    "a/.envrc",
    ".git-credentials",
    ".netrc",
    "x/.NPMRC",
    ".yarnrc.yml",
    ".pypirc",
    "ID_RSA",
    "id_dsa",
    "id_ecdsa",
    "id_ed25519",  # scrub:allow OpenSSH key name
    "k.PPK",
    "a.pem",
    "a.key",
    "a.p12",
    "a.PFX",
    "a.keystore",
    "a.jks",
    ".coverage",
]


@pytest.mark.parametrize("name", SECRET)
def test_wider_deny_list_ignores_case(name):
    assert pkg_check.findings([(name, 1)])
    assert pkg_check.findings([(name.upper(), 1)])


def test_the_example_env_file_is_excused_from_its_name_only():
    assert not pkg_check.findings([(".env.example", 1)])
    assert pkg_check.findings([(".env/.env.example", 1)])
    assert pkg_check.findings([(".env.example", 9)], max_bytes=5)


@pytest.mark.parametrize(
    "inner,data",
    [
        ("data.zip", zipped({".env": b"A=1"})),
        ("blob.bin", zipped({"k/server.pem": b"x"})),
        ("data.tar.gz", tarred({"tests/a.py": b"1"})),
        ("data.tar", tarred({"id_rsa": b"1"}, "w")),
        ("server.pem.gz", gzip.compress(b"x")),
        ("deep.zip", zipped({"in.zip": zipped({".env": b""})})),
    ],
)
def test_nested_archives_are_opened(tmp_path, monkeypatch, capsys, inner, data):
    assert check(tmp_path, monkeypatch, "g.whl", zipped({"g/a.py": b"1", inner: data})) == 1
    assert "!/" in capsys.readouterr().out


def test_a_clean_nested_archive_passes(tmp_path, monkeypatch):
    inner = zipped({"table.csv": b"1"})
    data = zipped({"g/a.py": b"1", "g/d.zip": inner, "g/app.js.gz": gzip.compress(b"1")})
    assert check(tmp_path, monkeypatch, "g.whl", data) == 0


def nest(levels: int) -> bytes:
    data = zipped({"a.txt": b"1"})
    for _ in range(levels):
        data = zipped({"n.zip": data})
    return data


@pytest.mark.parametrize(
    "inner,data",
    [
        ("a.7z", b"7z\xbc\xaf\x27\x1c tail"),
        ("a.rar", b"Rar!\x1a\x07\x00"),
        ("a.zip", b"not a zip"),
        ("a.tar.gz", b"not gzip"),
        ("broken.zip", b"PK\x03\x04 broken"),
        ("deep.zip", nest(5)),
    ],
)
def test_what_cannot_be_opened_is_refused(tmp_path, monkeypatch, capsys, inner, data):
    assert check(tmp_path, monkeypatch, "g.whl", zipped({"g/a.py": b"1", inner: data})) == 1
    assert "cannot be opened" in capsys.readouterr().out


def test_nested_bounds(tmp_path, monkeypatch, capsys):
    data = zipped({"g/a.py": b"1", "d.zip": zipped({f"{n}.txt": b"x" * 500 for n in range(9)})})
    monkeypatch.setattr(pkg_archive, "MAX_NESTED", 100)
    assert check(tmp_path, monkeypatch, "g.whl", data) == 1
    assert "cannot be opened" in capsys.readouterr().out
    monkeypatch.setattr(pkg_archive, "MAX_NESTED", 1_000_000)
    monkeypatch.setattr(pkg_archive, "MAX_MEMBERS", 5)
    assert check(tmp_path, monkeypatch, "g.whl", data) == 2


def test_other_compressions_are_refused(tmp_path, monkeypatch):
    data = zipped({"g/a.py": b"1"}, zipfile.ZIP_LZMA)
    assert check(tmp_path, monkeypatch, "g.whl", data) == 1


@pytest.mark.parametrize(
    "name,data",
    [
        ("g-1-py3-none-any.whl", zipped({"g-1.dist-info/METADATA": b"1"})),
        ("g-1.tar.gz", tarred({"g-1/PKG-INFO": b"1", "g-1/pyproject.toml": b"1"})),
        ("g-1.tar.gz", tarred({"g-1/README.md": b"1", "g-1/g.egg-info/SOURCES.txt": b"1"})),
        ("g-1.tgz", tarred({"package/package.json": b"{}", "package/LICENSE": b"1"})),
    ],
)
def test_only_metadata_is_a_failure(tmp_path, monkeypatch, capsys, name, data):
    assert check(tmp_path, monkeypatch, name, data) == 1
    assert "only metadata" in capsys.readouterr().out


def npm(listed: list[str]) -> bytes:
    manifest = json.dumps({"files": listed}).encode()
    names = ["package/lib/a.js", "package/lib/deep/b.js", "package/index.js"]
    return tarred({"package/package.json": manifest, **dict.fromkeys(names, b"1")})


@pytest.mark.parametrize(
    "entry",
    ["lib", "lib/", "./lib", "/lib", "lib/**", "lib/**/*.js", "lib/*.js", "**/b.js", "*.js",
     "{lib,x}/a.js", "lib/dee?", "index.[jt]s", "!gone", "package.json"],
)  # fmt: skip
def test_files_entries_that_match(tmp_path, monkeypatch, entry):
    assert check(tmp_path, monkeypatch, "g-1.tgz", npm([entry])) == 0


@pytest.mark.parametrize("entry", ["b.js", "a.js"])
def test_an_entry_without_a_folder_is_anchored_at_the_root(tmp_path, monkeypatch, entry):
    # observed with npm 11.10: such an entry packs nothing from a nested folder
    assert check(tmp_path, monkeypatch, "g-1.tgz", npm(["lib", entry])) == 1


def test_a_files_entry_that_matches_nothing_is_named(tmp_path, monkeypatch, capsys):
    assert check(tmp_path, monkeypatch, "g-1.tgz", npm(["lib", "dist/", "*.map"])) == 1
    printed = capsys.readouterr().out
    assert "'dist/' matches no packaged file" in printed and "'*.map'" in printed
    assert "'lib'" not in printed


@pytest.mark.parametrize(
    "name,top", [("g-1.tgz", "tests/"), ("g-1.tar.gz", "tests/"), ("g-1.tar", "g-1/tests/")]
)
def test_only_the_format_s_own_top_folder_is_cut(tmp_path, monkeypatch, name, top):
    data = tarred({f"{top}a.py": b"1"}, "w" if name.endswith(".tar") else "w:gz")
    assert check(tmp_path, monkeypatch, name, data) == 1


def test_the_format_s_top_folder_is_cut(tmp_path):
    for name, top in (("g-1.tgz", "package/"), ("test-1.tar.gz", "test-1/")):
        (tmp_path / name).write_bytes(tarred({f"{top}a.py": b"1"}))
        assert pkg_archive.members(tmp_path / name) == ([("a.py", 1)], [])
