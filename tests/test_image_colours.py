"""Share of given colours in PNG files, and the limits on it."""

import struct
import zlib

import image_colours
import image_png
import pytest

MAGENTA, GREY = (255, 0, 255), (90, 90, 90)


def write(path, pixels, width):
    rows = [pixels[i : i + width] for i in range(0, len(pixels), width)]
    body = b"".join(b"\0" + bytes(v for pixel in row for v in pixel) for row in rows)
    head = struct.pack(">IIBBBBB", width, len(rows), 8, 2, 0, 0, 0)
    out = image_png.SIGNATURE
    for tag, data in ((b"IHDR", head), (b"IDAT", zlib.compress(body)), (b"IEND", b"")):
        out += struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(out)
    return path


@pytest.fixture
def repo(tmp_path, monkeypatch):
    (tmp_path / ".git").mkdir()
    monkeypatch.chdir(tmp_path)
    write(tmp_path / "Shots A" / "quarter.png", [MAGENTA, GREY, GREY, GREY], 2)
    write(tmp_path / "Shots A" / "clean.png", [GREY] * 4, 2)
    return tmp_path


def test_shares_are_reported_without_a_limit(repo, capsys):
    assert image_colours.main(["Shots A", "--colour", "broken=ff00ff"]) == 0
    out = capsys.readouterr().out
    assert "quarter.png 2x2 broken=25.00%" in out and "clean.png 2x2 broken=0.00%" in out
    assert "files=2 failed=0" in out


def test_maximum_fails_the_file_over_it(repo, capsys):
    assert image_colours.main(["Shots A", "--colour", "broken=ff00ff", "--max", "1"]) == 1
    out = capsys.readouterr().out
    assert "broken=25.00% over max 1" in out and "failed=1" in out


def test_minimum_and_tolerance_and_box(repo, capsys):
    args = ["Shots A/quarter.png", "--colour", "fe01fe", "--tolerance", "1"]
    assert image_colours.main([*args, "--box", "0,0,1,1", "--min", "fe01fe=99"]) == 0
    assert "fe01fe=100.00%" in capsys.readouterr().out


def test_colours_and_limits_from_config(repo, capsys):
    (repo / "crepidoma.toml").write_text(
        '[image.colours]\nbroken = "ff00ff"\n[image.colour_max]\nbroken = 50\n', encoding="utf-8"
    )
    assert image_colours.main(["Shots A"]) == 0
    assert image_colours.main(["Shots A", "--max", "broken=10"]) == 1


@pytest.mark.parametrize(
    ("argv", "code", "word"),
    [
        (["Shots A"], 2, "[image.colours]"),
        (["Shots A", "--colour", "ff00ff", "--max", "typo=1"], 2, "typo"),
        (["Empty", "--colour", "ff00ff"], 1, "no PNG"),
        (["gone.png", "--colour", "ff00ff"], 1, "gone.png"),
    ],
)
def test_errors(repo, capsys, argv, code, word):
    (repo / "Empty").mkdir()
    assert image_colours.main(argv) == code
    captured = capsys.readouterr()
    assert word in captured.err + captured.out


def test_report_holds_every_line_and_output_stays_short(repo, capsys):
    for index in range(40):
        write(repo / "Many" / f"{index:02}.png", [GREY], 1)
    assert image_colours.main(["Many", "--colour", "ff00ff", "--report", "all.txt"]) == 0
    out = capsys.readouterr().out
    assert len(out.splitlines()) <= 20 and len(out) <= 1024
    assert len((repo / "all.txt").read_text(encoding="utf-8").splitlines()) == 41
