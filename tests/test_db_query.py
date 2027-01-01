import contextlib
import hashlib
import io
import json
import sqlite3
import sys

import db_open
import db_query
import pytest

LAYOUTS = ("", "client app/Gra é #1?%20")  # characters a file: URI would read as syntax


@pytest.fixture(params=LAYOUTS)
def work(request, tmp_path, monkeypatch):
    name = request.param.replace("?", "") if sys.platform == "win32" else request.param
    folder = tmp_path / name
    folder.mkdir(parents=True, exist_ok=True)
    monkeypatch.chdir(folder)
    return folder


def make(path, script="", rows=3):
    with contextlib.closing(sqlite3.connect(path)) as db:
        db.executescript(
            "CREATE TABLE item(id INTEGER PRIMARY KEY, name TEXT, data BLOB);"  # noqa: S608 - invented fixtures
            "CREATE VIEW names AS SELECT name FROM item;" + script
        )
        db.executemany(
            "INSERT INTO item VALUES (?, ?, x'00ff')", [(i, f"n{i}") for i in range(rows)]
        )
        db.commit()


def state(folder):
    """Every file of the folder with its bytes and change time."""
    return {
        p.name: (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
        for p in folder.iterdir()
        if p.is_file()
    }


def run(capsys, *argv):
    code = db_query.main(list(argv))
    out = capsys.readouterr()
    return code, out.out + out.err


def test_select_prints_a_table_or_json(work, capsys):
    make("a.db")
    code, out = run(capsys, "query", "a.db", "SELECT id, name, data FROM item ORDER BY id")
    assert code == 0 and "3 rows" in out and "n2" in out and "<blob 2 bytes>" in out
    code, out = run(capsys, "query", "a.db", "SELECT name FROM names ORDER BY 1", "--json")
    assert code == 0
    assert json.loads(out) == {"columns": ["name"], "rows": [["n0"], ["n1"], ["n2"]], "more": False}


def test_rows_are_bounded_and_the_output_says_so(work, capsys):
    make("a.db", rows=500)
    code, out = run(capsys, "query", "a.db", "SELECT * FROM item")
    assert code == 0 and "more rows" in out
    assert len(out.splitlines()) <= 20 and len(out.encode()) <= 1100
    code, out = run(capsys, "query", "a.db", "SELECT * FROM item", "--json", "--max-rows", "7")
    assert json.loads(out)["more"] is True and len(json.loads(out)["rows"]) == 7


def test_tables_lists_columns_and_row_counts(work, capsys):
    make("a.db", rows=5)
    code, out = run(capsys, "tables", "a.db")
    assert code == 0
    assert "item" in out and "5 rows" in out and "id, name, data" in out and "view names" in out
    code, out = run(capsys, "tables", "a.db", "--json")
    item = json.loads(out)["tables"][0]
    assert item == {"name": "item", "type": "table", "rows": 5, "columns": ["id", "name", "data"]}


def test_a_database_without_tables_is_not_a_pass(work, capsys):
    (work / "empty.db").write_bytes(b"")
    code, out = run(capsys, "tables", "empty.db")
    assert code == 1 and "no tables" in out


REFUSED = (
    "DELETE FROM item",
    "UPDATE item SET name = 'x'",
    "INSERT INTO item(id) VALUES (99)",
    "WITH a AS (SELECT 1) DELETE FROM item",
    "CREATE TABLE t(a)",
    "CREATE TEMP TABLE t(a)",
    "DROP TABLE item",
    "ALTER TABLE item ADD COLUMN x",
    "ATTACH DATABASE 'new.db' AS other",
    "DETACH DATABASE main",
    "VACUUM",
    "VACUUM INTO 'new.db'",
    "PRAGMA journal_mode = WAL",
    "PRAGMA user_version = 7",
    "PRAGMA writable_schema = ON",
    "PRAGMA query_only = OFF",
    "PRAGMA wal_checkpoint",
    "PRAGMA optimize",
    "SELECT * FROM pragma_wal_checkpoint",
    "SELECT load_extension('x')",
    "BEGIN",
    "SAVEPOINT s",
    "REINDEX",
    "ANALYZE",
    "SELECT 1; DELETE FROM item",
    "-- nothing",
    "",
)


@pytest.mark.parametrize("sql", REFUSED)
def test_anything_but_reading_is_refused(work, capsys, sql):
    make("a.db")
    before = state(work)
    code, out = run(capsys, "query", "a.db", sql)
    assert code == 2, out
    assert state(work) == before


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 'delete from item; attach' AS words",
        "SELECT count(*) FROM pragma_table_info('item')",
        "PRAGMA table_info(item)",
        "PRAGMA user_version",
        "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n LIMIT 3) SELECT * FROM n",
        "VALUES (1), (2)",
    ],
)
def test_reading_is_not_refused_by_its_words(work, capsys, sql):
    make("a.db")
    assert run(capsys, "query", "a.db", sql)[0] == 0


def test_the_refusal_is_the_authorizer_itself():
    allowed = db_open.authorize(sqlite3.SQLITE_READ, "item", "name", "main", None)
    assert allowed == sqlite3.SQLITE_OK
    for action in range(40):
        if action not in db_open.READING and action != sqlite3.SQLITE_PRAGMA:
            assert db_open.authorize(action, None, None, None, None) == sqlite3.SQLITE_DENY


def test_a_slow_query_is_stopped(work, capsys):
    make("a.db")
    sql = "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n) SELECT count(*) FROM n"
    code, out = run(capsys, "query", "a.db", sql, "--timeout", "0.2")
    assert code == 1 and "0.2 s" in out


def test_a_huge_value_is_refused(work, capsys):
    make("a.db")
    assert run(capsys, "query", "a.db", "SELECT zeroblob(500000000)")[0] == 2


def test_a_live_wal_database_is_read_without_touching_it(work, capsys):
    make("a.db")
    with contextlib.closing(sqlite3.connect("a.db", isolation_level=None)) as game:
        game.execute("PRAGMA journal_mode=wal")
        game.execute("INSERT INTO item(id, name) VALUES (10, 'committed')")
        game.execute("BEGIN IMMEDIATE")
        game.execute("INSERT INTO item(id, name) VALUES (11, 'pending')")
        names = sorted(p.name for p in work.iterdir() if p.is_file())
        assert len(names) == 3  # the -wal and -shm sit beside it
        before = {n: ((work / n).stat().st_size, (work / n).stat().st_mtime_ns) for n in names}
        code, out = run(capsys, "query", "a.db", "SELECT name FROM item ORDER BY id")
        assert code == 0 and "committed" in out and "pending" not in out
        after = {n: ((work / n).stat().st_size, (work / n).stat().st_mtime_ns) for n in names}
        assert after == before
        assert sorted(p.name for p in work.iterdir() if p.is_file()) == names
        game.execute("COMMIT")  # nothing was locked


def test_a_quiet_database_gets_no_side_files(work, capsys):
    make("a.db")
    with contextlib.closing(sqlite3.connect("a.db")) as db:
        db.execute("PRAGMA journal_mode=wal")
    before = state(work)
    assert run(capsys, "query", "a.db", "SELECT * FROM item")[0] == 0
    assert run(capsys, "tables", "a.db")[0] == 0
    assert state(work) == before


def test_a_database_that_keeps_changing_is_not_read(work, capsys, monkeypatch):
    make("a.db")
    real = db_open.copy_once

    def racing(source, target):
        real(source, target)
        with source.open("ab") as handle:
            handle.write(b"\0")

    monkeypatch.setattr(db_open, "copy_once", racing)
    monkeypatch.setattr(db_open, "PAUSE", 0)
    monkeypatch.setattr(db_query, "WAIT", 0)
    code, out = run(capsys, "query", "a.db", "SELECT 1")
    assert code == 3 and "changing" in out


def test_a_missing_or_foreign_file_is_a_usage_error(work, capsys):
    (work / "a.txt").write_bytes(b"not a database, but long enough to have a header " * 5)
    assert run(capsys, "query", "a.txt", "SELECT 1")[0] == 2
    assert run(capsys, "tables", "a.txt")[0] == 2
    assert run(capsys, "query", "gone.db", "SELECT 1")[0] == 2
    assert not (work / "gone.db").exists()
    assert run(capsys, "query", ".", "SELECT 1")[0] == 2


def test_a_report_never_overwrites_the_database(work, capsys, monkeypatch):
    make("a.db")
    monkeypatch.setattr(db_query.ac, "checked", lambda path: path.resolve())
    before = state(work)
    for name in ("a.db", "a.db-wal", "a.db-shm", "a.db-journal"):
        assert run(capsys, "query", "a.db", "SELECT 1", "--report", name)[0] == 2
    assert state(work) == before
    code, _ = run(capsys, "query", "a.db", "SELECT name FROM item", "--report", "out.txt")
    assert code == 0 and "n2" in (work / "out.txt").read_text(encoding="utf-8")


def test_output_survives_a_console_that_cannot_encode(work, monkeypatch):
    make("a.db", 'CREATE TABLE "żółw"(a); INSERT INTO "żółw" VALUES (\'\u4e2d\' || char(27));')
    buffer = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(buffer, encoding="cp1252"))
    assert db_query.main(["tables", "a.db"]) == 0
    assert db_query.main(["query", "a.db", 'SELECT a FROM "żółw"']) == 0
    sys.stdout.flush()
    assert b"\\u4e2d\\x1b" in buffer.getvalue()


@pytest.mark.parametrize("module", ["fts5(a, b)", "rtree(a, b, c)"])
def test_a_virtual_table_can_be_read(work, capsys, module):
    make("a.db", f"CREATE VIRTUAL TABLE v USING {module}; INSERT INTO v(a) VALUES (1);")  # noqa: S608
    code, out = run(capsys, "query", "a.db", "SELECT a FROM v")
    assert code == 0 and "1 rows" in out, out
    assert run(capsys, "tables", "a.db")[0] == 0
    assert run(capsys, "query", "a.db", "DELETE FROM v")[0] == 2
