"""Workbooks are read without unpacking, in bounded output, and hostile files are refused."""

import random
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import pytest
import xlsx_inspect
import xlsx_read

REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"  # scrub:allow XML ns
NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"  # scrub:allow namespace URL


def cell(ref: str, value: object, shared: list[str]) -> str:
    if isinstance(value, str):
        shared.append(value)
        return f'<c r="{ref}" t="s"><v>{len(shared) - 1}</v></c>'
    return f'<c r="{ref}"><v>{value}</v></c>'


def parts(sheets: dict[str, dict[str, object]]) -> dict[str, str]:
    shared: list[str] = []
    found, entries, rels = {}, "", ""
    for number, (name, cells) in enumerate(sheets.items(), 1):
        rows: dict[int, str] = {}
        for ref, value in cells.items():
            row = int(ref.lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ"))
            rows[row] = rows.get(row, "") + cell(ref, value, shared)
        body = "".join(f'<row r="{r}">{rows[r]}</row>' for r in sorted(rows))
        found[f"xl/worksheets/s{number}.xml"] = (
            f'<worksheet xmlns="{NS}"><sheetData>{body}</sheetData></worksheet>'
        )
        entries += f'<sheet name="{escape(name)}" sheetId="{number}" r:id="r{number}"/>'
        rels += (
            f'<Relationship Id="r{number}" Type="x/worksheet" Target="worksheets/s{number}.xml"/>'
        )
    rels += '<Relationship Id="s" Type="x/sharedStrings" Target="/xl/sharedStrings.xml"/>'
    items = "".join(f"<si><r><t>{escape(text)}</t></r></si>" for text in shared)
    found["xl/sharedStrings.xml"] = f'<sst xmlns="{NS}">{items}</sst>'
    found["xl/workbook.xml"] = (
        f'<workbook xmlns="{NS}" xmlns:r="{REL}"><sheets>{entries}</sheets></workbook>'
    )
    found["xl/_rels/workbook.xml.rels"] = f"<Relationships>{rels}</Relationships>"
    found["_rels/.rels"] = (
        '<Relationships><Relationship Id="a" Type="x/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    return found


def save(path: Path, content: dict[str, str | bytes]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in content.items():
            archive.writestr(name, data)
    return path


DATA = {"A1": "id", "B1": "naïve ☃", "A2": 1, "B2": "first\nline", "D3": 2.5}


def book(tmp_path: Path, **sheets) -> Path:
    return save(tmp_path / "a folder" / "book.xlsx", parts(sheets or {"Data": DATA}))


def test_lists_sheets_sizes_and_headers(tmp_path, capsys):
    path = book(tmp_path, Data=DATA, Empty={})
    assert xlsx_inspect.main([str(path)]) == 0
    printed = capsys.readouterr().out
    assert "2 sheets" in printed and "'Data': 3 rows x 4 cols, 5 values" in printed
    assert "header (row 1): id | naïve ☃" in printed and "'Empty': no values" in printed


def test_prints_a_cell_range(tmp_path, capsys):
    path = book(tmp_path)
    assert xlsx_inspect.main([str(path), "--range", "A2:B3"]) == 0
    printed = capsys.readouterr().out
    assert "2: A2=1 | B2=first\\nline" in printed and "D3" not in printed


def test_paging_and_budget(tmp_path, capsys):
    cells = {f"A{n}": "v" * 200 for n in range(1, 101)}
    path = book(tmp_path, Long=cells)
    assert xlsx_inspect.main([str(path), "--sheet", "Long"]) == 0
    printed = capsys.readouterr().out
    assert len(printed.splitlines()) <= 20 and len(printed.encode()) <= 1024
    assert "--offset" in printed
    assert xlsx_inspect.main([str(path), "--sheet", "Long", "--offset", "99"]) == 0
    assert "100: A100=" in capsys.readouterr().out


def test_report_holds_every_row(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    import subprocess

    subprocess.run(["git", "init", "-q", "."], check=True)
    path = book(tmp_path, Long={f"A{n}": n for n in range(1, 101)})
    assert xlsx_inspect.main([str(path), "--sheet", "Long", "--report", "all.txt"]) == 0
    assert "100: A100=100" in (tmp_path / "all.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize("argv", [["--range", "E1:F9"], ["--sheet", "Data", "--offset", "9"]])
def test_showing_nothing_is_not_a_pass(tmp_path, argv):
    assert xlsx_inspect.main([str(book(tmp_path)), *argv]) == 1


def test_a_workbook_without_values_is_not_a_pass(tmp_path):
    assert xlsx_inspect.main([str(book(tmp_path, Empty={}))]) == 1


@pytest.mark.parametrize(
    "argv",
    [
        ["--sheet", "Missing"],
        ["--range", "1A"],
        ["--range", "B2:A1"],
        ["--range", "A1:ZZZZ2"],
        ["--offset", "-1"],
    ],
)
def test_bad_selections_are_usage_errors(tmp_path, argv):
    assert xlsx_inspect.main([str(book(tmp_path)), *argv]) == 2


def test_a_range_needs_a_sheet_when_there_are_several(tmp_path, capsys):
    path = book(tmp_path, One=DATA, Two=DATA)
    assert xlsx_inspect.main([str(path), "--range", "A1:B2"]) == 2
    assert "--sheet" in capsys.readouterr().err


BOMB = '<?xml version="1.0"?><!DOCTYPE s [<!ENTITY a "aaaa">]><sst><si><t>&a;</t></si></sst>'


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
@pytest.mark.parametrize("part", ["xl/sharedStrings.xml", "xl/workbook.xml"])
def test_entity_declarations_are_refused(tmp_path, capsys, encoding, part):
    content = parts({"Data": DATA})
    content[part] = BOMB.encode(encoding)
    assert xlsx_inspect.main([str(save(tmp_path / "b.xlsx", content))]) == 2
    assert "DTD" in capsys.readouterr().err


def test_zip_bombs_are_refused_by_the_size_limit(tmp_path, capsys):
    content = parts({"Data": DATA})
    content["xl/sharedStrings.xml"] = "<sst>" + " " * 3_000_000 + "</sst>"
    path = save(tmp_path / "b.xlsx", content)
    assert xlsx_inspect.main([str(path), "--max-bytes", "1000000"]) == 2
    assert "--max-bytes" in capsys.readouterr().err


def test_too_many_members_are_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(xlsx_read, "MAX_MEMBERS", 3)
    assert xlsx_inspect.main([str(book(tmp_path))]) == 2


@pytest.mark.parametrize("name", ["../up.xml", "/abs.xml", "a/../../b", "c:\\x", "a\\b"])
def test_member_path_tricks_are_refused(tmp_path, name):
    content = {**parts({"Data": DATA}), name: "x"}
    path = save(tmp_path / "b.xlsx", content)
    with zipfile.ZipFile(path) as archive:
        stored = archive.namelist()[-1]
    if stored == name:  # some platforms rewrite separators while writing
        assert xlsx_inspect.main([str(path)]) == 2
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("target", ["../../outside.xml", "http://example.com/s.xml", "missing.xml"])
def test_relationship_targets_stay_inside_the_archive(tmp_path, target):
    content = parts({"Data": DATA})
    rels = content["xl/_rels/workbook.xml.rels"]
    content["xl/_rels/workbook.xml.rels"] = rels.replace("worksheets/s1.xml", target)
    assert xlsx_inspect.main([str(save(tmp_path / "b.xlsx", content))]) == 2


@pytest.mark.parametrize("data", [b"", b"plain text", b"PK\x03\x04broken"])
def test_not_a_workbook(tmp_path, data):
    path = tmp_path / "b.xlsx"
    path.write_bytes(data)
    assert xlsx_inspect.main([str(path)]) == 2


def test_column_names_round_trip():
    for number in range(1, xlsx_read.MAX_COLUMN + 1):
        assert xlsx_read.column_number(xlsx_read.column_name(number)) == number


@pytest.mark.parametrize("seed", range(15))
def test_random_grids_read_back(tmp_path, seed):
    pick = random.Random(seed)  # noqa: S311
    cells = {
        f"{xlsx_read.column_name(pick.randint(1, 40))}{pick.randint(1, 60)}": pick.choice(
            ["a<b&c", " padded ", "ž", 0, -3, 1.25]
        )
        for _ in range(30)
    }
    workbook = xlsx_read.Workbook(book(tmp_path, S=cells))
    read = {
        f"{xlsx_read.column_name(column)}{number}": value
        for number, row in workbook.rows(workbook.sheets[0])
        for column, value in row.items()
    }
    assert read == {ref: str(value) for ref, value in cells.items()}


@pytest.mark.parametrize("method", [zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA])
def test_only_stored_and_deflate_members_are_read(tmp_path, capsys, method):
    path = tmp_path / "b.xlsx"
    with zipfile.ZipFile(path, "w", method) as archive:
        for name, data in parts({"Data": DATA}).items():
            archive.writestr(name, data)
    assert xlsx_inspect.main([str(path)]) == 2
    assert "stored and deflate" in capsys.readouterr().err


def test_a_cached_empty_string_is_an_empty_value(tmp_path):
    content = parts({"S": {"A1": 1}})
    extra = (
        '<c r="B1" t="str"><f>IF(1,"")</f><v></v></c>'
        '<c r="C1" t="str"><f>T(A1)</f><v/></c>'
        '<c r="D1"><f>A1*2</f><v></v></c>'
    )
    sheet = content["xl/worksheets/s1.xml"]
    content["xl/worksheets/s1.xml"] = sheet.replace("</row>", extra + "</row>")
    book_ = xlsx_read.Workbook(save(tmp_path / "b.xlsx", content))
    assert book_.rows(book_.sheets[0]) == [(1, {1: "1", 4: "=A1*2"})]
