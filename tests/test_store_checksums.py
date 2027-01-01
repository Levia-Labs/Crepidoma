import io
import random
import sys

import pytest
import store_checksums as checksums
import store_common


@pytest.fixture(params=["dist", "nested area/out put"])
def release(request, tmp_path):
    folder = tmp_path / request.param
    (folder / "sub").mkdir(parents=True)
    (folder / "game.bin").write_bytes(b"payload")
    (folder / "sub" / "zażółć ☃.txt").write_bytes(b"other")
    return folder


def run(*argv):
    return checksums.main([str(a) for a in argv])


def test_write_then_verify(release, capsys):
    assert run("write", release) == 0
    text = (release / "SHA256SUMS.txt").read_bytes().decode("utf-8")
    assert "\r" not in text
    assert "  sub/zażółć ☃.txt\n" in text
    assert run("verify", release) == 0
    assert "2 file(s)" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("change", "word"),
    [
        (lambda f: (f / "game.bin").unlink(), "missing"),
        (lambda f: (f / "added.bin").write_bytes(b"x"), "extra"),
        (lambda f: (f / "game.bin").write_bytes(b"tampered"), "changed"),
    ],
)
def test_verify_fails_on_any_difference(release, capsys, change, word):
    run("write", release)
    change(release)
    assert run("verify", release) == 1
    assert word in capsys.readouterr().out


def test_nothing_to_check_is_never_a_pass(tmp_path):
    assert run("write", tmp_path) == 1
    assert run("verify", tmp_path) == 1
    (tmp_path / "SHA256SUMS.txt").write_text("", encoding="utf-8")
    assert run("verify", tmp_path) == 1
    assert run("verify", tmp_path / "absent") == 2


@pytest.mark.parametrize("name", ["../x", "/x", "a\\b", "C:/x", "a//b", "./a", ""])
def test_unsafe_entries_are_refused(release, name):
    line = f"{'0' * 64}  {name}\n"
    (release / "SHA256SUMS.txt").write_text(line, encoding="utf-8")
    assert run("verify", release) == 1


def test_name_must_be_a_plain_file_name(release):
    assert run("write", release, "--name", "../SUMS") == 2


def test_parser_round_trips_and_never_crashes():
    rng = random.Random(7)  # noqa: S311 - seeded test data
    alphabet = "ab .#*-_ż☃()[]"
    for _ in range(300):
        names = {"".join(rng.choices(alphabet, k=rng.randint(1, 12))) for _ in range(4)}
        names = sorted(n for n in names if checksums.safe_name(n))
        text = "".join(f"{'a' * 64}  {n}\n" for n in names)
        entries, problems = checksums.parse(text)
        assert (list(entries), problems) == (names, [])
        noise = "".join(rng.choices(alphabet + "\n\r\\/:0f", k=80))
        checksums.parse(noise)


def test_output_survives_a_narrow_console(release, monkeypatch):
    run("write", release)
    (release / "sub" / "zażółć ☃.txt").unlink()
    out = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", out)
    assert run("verify", release) == 1
    out.flush()
    assert b"\\u2603" in out.buffer.getvalue()


def test_long_findings_are_capped_and_reported(tmp_path, capsys):
    for index in range(40):
        (tmp_path / f"file{index}").write_bytes(b"x")
    run("write", tmp_path)
    for index in range(40):
        (tmp_path / f"file{index}").write_bytes(b"y")
    capsys.readouterr()
    report = tmp_path.parent / "report.txt"
    assert run("verify", tmp_path, "--report", report) == 1
    assert len(capsys.readouterr().out.splitlines()) <= store_common.LINES
    assert "file39" in report.read_text(encoding="utf-8")


def test_unknown_arguments_are_not_echoed(release, capsys):
    assert run("verify", release, "--password", "s3cret-value") == 2
    captured = capsys.readouterr()
    assert "s3cret-value" not in captured.out + captured.err


def test_sums_file_is_recognised_by_identity_not_spelling(release):
    run("write", release)
    sums = release / "SHA256SUMS.txt"
    other = release / "sha256sums.TXT"
    if other.exists():  # case-insensitive file system: one file under two spellings
        assert run("verify", release, "--name", other.name) == 0
        assert run("write", release, "--name", other.name) == 0
        assert "sha256sums" not in sums.read_text(encoding="utf-8").lower()
        sums.rename(other)
        assert run("verify", release) == 0
    else:  # two different files: the second one is extra, not the sums file
        other.write_bytes(b"another file")
        assert run("verify", release) == 1
