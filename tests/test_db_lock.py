"""Reading beside a second process that writes: it is noticed, and never gets in its way."""

import contextlib
import shutil
import sqlite3
import subprocess
import sys
import threading

import db_lock
import db_open
import db_query
import pytest

# argv: database, journal mode. Starts a large write that spills into the file, then waits.
WRITER = """
import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1], isolation_level=None)
db.execute("PRAGMA journal_mode=" + sys.argv[2])
db.execute("PRAGMA cache_size=5")
db.execute("BEGIN IMMEDIATE")
db.execute("UPDATE item SET name = 'pending'")
print("ready", flush=True)
if sys.stdin.readline().strip() == "die":
    os._exit(0)
db.execute("COMMIT")
print("done", flush=True)
sys.stdin.readline()
"""
MODES = ("delete", "truncate", "persist", "memory", "off")
ROWS = 3000


@pytest.fixture
def work(tmp_path, monkeypatch):
    folder = tmp_path / "Gra é"
    folder.mkdir()
    monkeypatch.chdir(folder)
    with contextlib.closing(sqlite3.connect("a.db")) as db:
        db.execute("CREATE TABLE item(id INTEGER PRIMARY KEY, name TEXT, pad BLOB)")
        rows = ((i, "committed") for i in range(ROWS))
        db.executemany("INSERT INTO item VALUES (?, ?, zeroblob(900))", rows)
        db.commit()
    return folder


@contextlib.contextmanager
def writer(mode):
    child = subprocess.Popen(
        [sys.executable, "-c", WRITER, "a.db", mode],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout.readline().strip() == "ready"
        yield child
    finally:
        with contextlib.suppress(OSError):
            child.stdin.close()
        assert child.wait(timeout=30) == 0


def tell(child, word="go"):
    child.stdin.write(f"{word}\n")
    child.stdin.flush()


def run(capsys, *argv):
    code = db_query.main(list(argv))
    out = capsys.readouterr()
    return code, out.out + out.err


NAMES = "SELECT DISTINCT name FROM item"


@pytest.mark.parametrize("mode", MODES)
def test_an_open_writer_is_refused_and_can_still_commit(work, capsys, mode):
    with writer(mode) as child:
        code, out = run(capsys, "query", "a.db", NAMES, "--wait", "0.3")
        assert code == 3 and "writing" in out, out
        tell(child)
        assert child.stdout.readline().strip() == "done"
        code, out = run(capsys, "query", "a.db", NAMES)
        assert code == 0 and "pending" in out and "could not check" not in out


def test_a_writer_that_finishes_in_time_is_waited_for(work, capsys):
    with writer("off") as child:
        timer = threading.Timer(0.6, tell, [child])
        timer.start()
        code, out = run(capsys, "query", "a.db", NAMES, "--wait", "20")
        timer.join()
        assert code == 0 and "pending" in out and "committed" not in out


def test_the_journal_of_a_dead_writer_is_recovered_in_the_copy(work, capsys):
    with writer("delete") as child:
        tell(child, "die")
    journal = work / "a.db-journal"
    assert journal.stat().st_size > 1_000_000
    before = (journal.read_bytes(), (work / "a.db").read_bytes())
    code, out = run(capsys, "query", "a.db", NAMES)
    assert code == 0 and "committed" in out and "pending" not in out
    assert (journal.read_bytes(), (work / "a.db").read_bytes()) == before


def test_a_commit_succeeds_while_the_tool_holds_the_files_open(work):
    with writer("delete") as child:
        journal = work / "a.db-journal"
        assert journal.stat().st_size > 1_000_000
        with db_lock.shared_open(work / "a.db"), db_lock.shared_open(journal):
            tell(child)
            assert child.stdout.readline().strip() == "done"
        assert not journal.exists()


@pytest.mark.parametrize("step", ["copy", "digest"])
def test_reading_never_forbids_deleting(tmp_path, monkeypatch, step):
    source = tmp_path / "file"
    source.write_bytes(b"x" * 1000)

    def unlinking(real):
        def run_it(handle, *rest):
            source.unlink()  # refused on Windows unless the handle shares deletion
            return real(handle, *rest)

        return run_it

    if step == "copy":
        monkeypatch.setattr(shutil, "copyfileobj", unlinking(shutil.copyfileobj))
        db_open.copy_once(source, tmp_path / "copy")
        assert (tmp_path / "copy").stat().st_size == 1000
    else:
        monkeypatch.setattr(db_open.hashlib, "file_digest", unlinking(db_open.hashlib.file_digest))
        assert db_open._digest(source)


def test_a_missing_file_stays_a_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        db_lock.shared_open(tmp_path / "gone")


def test_when_the_check_is_impossible_the_output_says_so(work, capsys, monkeypatch):
    monkeypatch.setattr(db_lock, "writing", lambda path: None)
    code, out = run(capsys, "query", "a.db", NAMES)
    assert code == 0 and "could not check" in out
    assert "could not check" in run(capsys, "tables", "a.db")[1]
    assert '"writer_check": "impossible"' in run(capsys, "tables", "a.db", "--json")[1]
