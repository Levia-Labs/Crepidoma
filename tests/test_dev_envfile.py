"""dotenv parsing: quoting, escapes, and completing a file without touching other lines."""

import random
import subprocess

import dev_env
import dev_envfile
import pytest
from dev_common import UsageError

PIECES = ["a", "Z", "9", " ", "#", " #", "=", ":", '"', "'", "\\", "\n", "\r", "\t", "\u017c", "$"]
WANTED = {"DB_PASSWORD": ("hex", 8)}


@pytest.fixture
def project(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".gitignore").write_text(".env\n", encoding="utf-8")
    example = "WIN_DIR=\n# crepidoma:secret\nDB_PASSWORD=\n"
    (tmp_path / ".env.example").write_text(example, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.mark.parametrize(
    "raw, value",
    [
        (r'"C:\\"', "C:\\"),
        (r'"say \"hi\""', 'say "hi"'),
        (r'"a\nb" # note', "a\nb"),
        (r"'C:\'", "C:\\"),
        (r"'a\\b'", r"a\\b"),
        (r'"a\qb"', r"a\qb"),
    ],
)
def test_quotes_end_where_the_escapes_say(raw, value):
    entries = dev_envfile.parse(f"A={raw}\nB=1\n")
    assert [e.key for e in entries] == ["A", "B"]
    assert dev_envfile.plain(entries[0].raw) == value


def test_a_trailing_backslash_does_not_hide_the_next_key(project):
    current = 'WIN_DIR="C:\\\\"\nDB_PASSWORD=keep-me\n'
    (project / ".env").write_text(current, encoding="utf-8")
    assert dev_env.main(["init"]) == 0
    assert (project / ".env").read_text(encoding="utf-8") == current


@pytest.mark.parametrize("opened", ['"C:\\', '"abc', "'abc"])
def test_an_unclosed_quote_is_an_error_and_nothing_is_written(project, capsys, opened):
    current = f"# mine\nWIN_DIR={opened}\nDB_PASSWORD=keep-me\n"
    (project / ".env").write_text(current, encoding="utf-8")
    for command in ("init", "check"):
        assert dev_env.main([command]) == 2
        err = capsys.readouterr().err
        assert "env file line 2" in err and "keep-me" not in err and "abc" not in err
    assert (project / ".env").read_text(encoding="utf-8") == current


def test_an_unclosed_quote_in_the_example_names_its_line():
    with pytest.raises(UsageError, match="example file line 2"):
        dev_envfile.complete('A=1\nB="x\n', "", {})


@pytest.mark.parametrize(
    "hidden",
    [
        'WIN_DIR="first\nDB_PASSWORD=keep-me\nlast"\n',
        "WIN_DIR=x\nDB_PASSWORD: keep-me\n",
        "WIN_DIR=x\n  export DB_PASSWORD\n",
    ],
)
def test_a_key_already_in_the_text_is_never_appended(project, capsys, hidden):
    (project / ".env").write_text(hidden, encoding="utf-8")
    assert dev_env.main(["init"]) == 1
    assert (project / ".env").read_text(encoding="utf-8") == hidden
    out = capsys.readouterr().out
    assert "not added: DB_PASSWORD" in out and "keep-me" not in out


@pytest.mark.parametrize(
    "mention", ["# DB_PASSWORD=old\n", "URL=db://u:${DB_PASSWORD}@host\n", "MY_DB_PASSWORD=1\n"]
)
def test_a_mention_that_sets_nothing_does_not_block_the_key(mention):
    plan = dev_envfile.complete("DB_PASSWORD=\n", mention, WANTED)
    assert plan.added == ["DB_PASSWORD"] and plan.text.startswith(mention)


def written(value: str, rng: random.Random) -> str:
    """The value as a person may write it in a `.env` file."""
    if "'" not in value and "\r" not in value and rng.random() < 0.3:
        return f"'{value}'"
    text = value.replace("\\", "\\\\").replace('"', '\\"').replace("\r", "\\r")
    if rng.random() < 0.5:
        text = text.replace("\n", "\\n").replace("\t", "\\t")
    return f'"{text}"'


def test_any_value_reads_back_and_other_lines_stay_byte_identical():
    rng = random.Random(23)  # noqa: S311
    example = "A=\nDB_PASSWORD=\nLAST=\n"
    for _ in range(1500):
        value = "".join(rng.choices(PIECES, k=rng.randint(0, 10)))
        end = rng.choice(["\n", "\r\n"])
        head = f"# top{end}A={written(value, rng)}{end}"
        tail = f"LAST={written(value[::-1], rng)}{end}"
        blank = rng.choice(["", f"DB_PASSWORD={end}"])
        current = head + blank + tail
        plan = dev_envfile.complete(example, current, WANTED)
        found = {e.key: e for e in dev_envfile.parse(plan.text)}
        assert dev_envfile.plain(found["A"].raw) == value, current
        assert dev_envfile.plain(found["LAST"].raw) == value[::-1], current
        assert plan.generated == ["DB_PASSWORD"]
        assert len(dev_envfile.plain(found["DB_PASSWORD"].raw)) == 16
        after = plan.text.encode()
        if blank:
            assert after.startswith(head.encode()) and after.endswith(tail.encode())
        else:
            assert after.startswith(current.encode())
