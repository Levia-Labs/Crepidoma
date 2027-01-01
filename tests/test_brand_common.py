import os
import random
import subprocess
from pathlib import Path

import brand_common
import pytest
from brand_common import BrandError


def test_parsers_accept_valid_and_reject_everything_else():
    rng = random.Random(1)  # noqa: S311 - repeatable inputs
    for _ in range(300):
        rgb = tuple(rng.randrange(256) for _ in range(3))
        assert brand_common.parse_color(f"#{rgb[0]:02x}{rgb[1]:02X}{rgb[2]:02x}") == rgb
        sizes = [rng.randrange(1, 1025) for _ in range(rng.randrange(1, 5))]
        parsed = brand_common.parse_sizes(",".join(map(str, sizes)), "sizes", 1024)
        assert parsed == tuple(sorted(set(sizes))) == brand_common.parse_sizes(sizes, "sizes", 1024)
        junk = "".join(rng.choice("#0fg ,-.x\u00e9\u0661") for _ in range(rng.randrange(1, 8)))
        for parse in (brand_common.parse_color, brand_common.parse_share):
            try:
                value = parse(junk, "value")
            except BrandError:
                continue
            assert parse is not brand_common.parse_color or len(value) == 3
            assert parse is not brand_common.parse_share or 0 <= value < 0.5


@pytest.mark.parametrize("value", [[0], [1025], [True], ["16"], 16, "16;32", "-1"])
def test_bad_sizes_are_usage_errors(value):
    with pytest.raises(BrandError) as error:
        brand_common.parse_sizes(value, "sizes", 1024)
    assert error.value.code == 2


def test_guarded_write(tmp_path, monkeypatch):
    repo = tmp_path / "my repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    monkeypatch.chdir(repo)
    source = repo / "art.png"
    source.write_bytes(b"source")
    out = repo / "web" / "a.png"

    brand_common.write_outputs({out: b"one"}, [source], force=False)
    assert out.read_bytes() == b"one"
    with pytest.raises(BrandError) as error:
        brand_common.write_outputs({repo / "web" / "b.png": b"x", out: b"two"}, [source], False)
    assert error.value.code == 1
    assert not (repo / "web" / "b.png").exists()
    brand_common.write_outputs({out: b"two"}, [source], force=True)
    assert out.read_bytes() == b"two"
    for bad in (source, tmp_path / "outside.png", repo / ".git" / "x.png"):
        with pytest.raises(BrandError):
            brand_common.write_outputs({bad: b"x"}, [source], force=True)
    assert source.read_bytes() == b"source"
    assert list((repo / "web").iterdir()) == [out]


@pytest.fixture
def old_set(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "web"
    out.mkdir()
    for name in ("a.png", "b.png"):
        (out / name).write_bytes(b"old")
    return out


def refused(out, extra=()):
    planned = {out / name: b"new" for name in ("a.png", "new.png", "b.png")}
    planned |= {path: b"new" for path in extra}
    with pytest.raises(BrandError) as error:
        brand_common.write_outputs(planned, [], force=True)
    assert error.value.code == 1
    assert {p.name: p.read_bytes() for p in out.iterdir()} == {"a.png": b"old", "b.png": b"old"}
    return str(error.value)


@pytest.mark.parametrize("stage", ["moving the old file away", "putting the new file in"])
def test_a_failing_replace_restores_the_old_set(old_set, monkeypatch, stage):
    real = Path.replace

    def replace(self, target):
        blocked = (
            self.name == "b.png" if stage.startswith("moving") else Path(target).name == "b.png"
        )
        if blocked and (stage.startswith("moving") or self.suffix == ".tmp"):
            raise PermissionError("in use")
        return real(self, target)

    monkeypatch.setattr(Path, "replace", replace)
    assert "b.png" in refused(old_set)


def test_a_read_only_target_blocks_the_whole_set(old_set):
    (old_set / "b.png").chmod(0o444)
    try:
        if os.access(old_set / "b.png", os.W_OK):
            pytest.skip("this account writes read-only files")
        assert "b.png" in refused(old_set)
    finally:
        (old_set / "b.png").chmod(0o666)


def test_a_file_where_a_folder_is_needed_blocks_the_whole_set(old_set, tmp_path):
    (tmp_path / "blocker").write_bytes(b"x")
    assert "x.png" in refused(old_set, [tmp_path / "blocker" / "x.png"])
