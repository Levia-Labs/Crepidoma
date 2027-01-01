"""dev:env: create or complete .env without losing or printing a value."""

import os
import random
import string
import subprocess

import dev_env
import dev_envfile
import pytest

EXAMPLE = """# service settings
NAME=demo
# crepidoma:secret
APP_KEY=
# crepidoma:secret base64 24
OTHER_KEY=change-me
export PLAIN="two words"
"""


@pytest.fixture(params=["", "services/back end"])
def project(request, tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    folder = tmp_path / request.param
    folder.mkdir(parents=True, exist_ok=True)
    (tmp_path / ".gitignore").write_text(".env\n", encoding="utf-8")
    (folder / ".env.example").write_text(EXAMPLE, encoding="utf-8")
    monkeypatch.chdir(folder)
    return folder


def values(folder):
    text = (folder / ".env").read_text(encoding="utf-8")
    return {e.key: e.value for e in dev_envfile.parse(text)}


def test_new_file_gets_generated_secrets_and_prints_none(project, capsys):
    assert dev_env.main(["init"]) == 0
    found = values(project)
    assert len(found["APP_KEY"]) == 64 and len(found["OTHER_KEY"]) == 32
    assert found["NAME"] == "demo" and found["PLAIN"] == '"two words"'
    out = capsys.readouterr().out
    assert "APP_KEY" in out
    assert found["APP_KEY"] not in out and found["OTHER_KEY"] not in out
    assert "# service settings" in (project / ".env").read_text(encoding="utf-8")


def test_existing_values_are_never_overwritten(project, capsys):
    current = "# mine\nNAME=keep \u017c\nAPP_KEY=\nEXTRA=1\n"
    (project / ".env").write_text(current, encoding="utf-8")
    assert dev_env.main(["init"]) == 0
    text = (project / ".env").read_text(encoding="utf-8")
    assert text.startswith("# mine\nNAME=keep \u017c\nAPP_KEY=") and "EXTRA=1\n" in text
    assert len(values(project)["APP_KEY"]) == 64
    assert dev_env.main(["init"]) == 0
    assert (project / ".env").read_text(encoding="utf-8") == text
    assert "already complete" in capsys.readouterr().out


def test_placeholder_left_in_env_is_reported_not_replaced(project, capsys):
    (project / ".env").write_text("OTHER_KEY=change-me\n", encoding="utf-8")
    assert dev_env.main(["init"]) == 1
    assert values(project)["OTHER_KEY"] == "change-me"
    assert "OTHER_KEY" in capsys.readouterr().out


def test_refuses_when_env_is_not_ignored(project, capsys):
    assert dev_env.main(["init", "--env", "local.settings"]) == 1
    assert "gitignore" in capsys.readouterr().out
    assert not (project / "local.settings").exists()


def test_check_lists_names_only(project, capsys):
    assert dev_env.main(["check"]) == 1
    (project / ".env").write_text(
        "NAME=sekret-1\nAPP_KEY=\nOTHER_KEY=sekret-2\nMINE=sekret-3\n", encoding="utf-8"
    )
    capsys.readouterr()
    assert dev_env.main(["check"]) == 1
    out = capsys.readouterr().out
    assert "missing: PLAIN" in out and "unknown: MINE" in out and "blank secret: APP_KEY" in out
    assert "sekret" not in out


def test_check_passes_and_strict_flags_unknown(project):
    assert dev_env.main(["init"]) == 0
    assert dev_env.main(["check"]) == 0
    with (project / ".env").open("a", encoding="utf-8") as handle:
        handle.write("MINE=1\n")
    assert dev_env.main(["check"]) == 0
    assert dev_env.main(["check", "--strict"]) == 1


def test_example_without_keys_is_not_a_pass(project):
    (project / ".env.example").write_text("# nothing\n", encoding="utf-8")
    assert dev_env.main(["check"]) == 2
    assert dev_env.main(["init"]) == 2


def test_secrets_can_be_marked_by_argument_and_config(project):
    (project / ".env.example").write_text("A=\nB=\nC=\n", encoding="utf-8")
    (project / "crepidoma.toml").write_text(
        '[dev.env]\nsecrets = ["B:urlsafe:16"]\n', encoding="utf-8"
    )
    assert dev_env.main(["init", "--secret", "A"]) == 0
    found = values(project)
    assert len(found["A"]) == 64 and found["B"] and not found["C"]


@pytest.mark.parametrize("spec", ["A:rsa", "A:hex:0", "A:hex:x", "bad key", "NOPE"])
def test_wrong_secret_specs_are_usage(project, spec):
    (project / ".env.example").write_text("A=\n", encoding="utf-8")
    assert dev_env.main(["init", "--secret", spec]) == 2


def test_missing_example_names_the_argument(tmp_path, monkeypatch, capsys):
    (tmp_path / ".git").mkdir()
    monkeypatch.chdir(tmp_path)
    assert dev_env.main(["init"]) == 2
    assert "--example" in capsys.readouterr().err


def test_continuation_lines_are_not_keys_and_never_printed(project, capsys):
    (project / ".env").write_text(
        'NAME="-----BEGIN\nAbCd1234=\n-----END"\nqWeRtY99=\n', encoding="utf-8"
    )
    assert dev_env.main(["check"]) == 1
    out = capsys.readouterr().out
    assert "AbCd1234" not in out and "qWeRtY99" not in out and "line 4" in out


def test_crlf_and_bom_survive(project):
    (project / ".env").write_bytes(b"\xef\xbb\xbfNAME=x\r\nAPP_KEY=\r\n")
    assert dev_env.main(["init"]) == 0
    data = (project / ".env").read_bytes()
    assert data.startswith(b"\xef\xbb\xbfNAME=x\r\n")
    assert data.count(b"\n") == data.count(b"\r\n")


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_new_env_is_private(project):
    assert dev_env.main(["init"]) == 0
    assert (project / ".env").stat().st_mode & 0o077 == 0


def test_completing_never_changes_a_set_value():
    rng = random.Random(5)  # noqa: S311
    keys = ["A", "B", "C", "D"]
    wanted = dict.fromkeys(keys, ("hex", 8))
    for _ in range(300):
        have = {
            k: "".join(rng.choices(string.ascii_letters + " #", k=rng.randint(0, 6)))
            for k in rng.sample(keys, rng.randint(0, 4))
        }
        current = "".join(f"{k}={v}\n" for k, v in have.items())
        example = "".join(f"{k}=x\n" for k in keys)
        merged = dev_envfile.complete(example, current, wanted).text
        after = {e.key: e.value for e in dev_envfile.parse(merged)}
        assert set(after) == set(keys)
        for key, value in have.items():
            if not dev_envfile.is_blank(value):
                assert after[key] == value.strip()


@pytest.mark.parametrize(
    "example, line",
    [
        ("# crepidoma:secret hex 32 for sessions\nA=\n", 1),
        ("X=1\n# crepidoma:secret for sessions\nA=\n", 2),
        ("# Crepidoma:Secret\nA=\n", 1),
        ("A= # crepidoma:secret\n", 1),
        ("A=x\n# crepidoma:secret\n", 2),
        ("# crepidoma:secret\n# crepidoma:secret base64\nA=\n", 1),
    ],
)
def test_a_marker_that_cannot_be_honoured_is_refused_by_line(project, capsys, example, line):
    (project / ".env.example").write_text(example, encoding="utf-8")
    for command in ("init", "check"):
        assert dev_env.main([command]) == 2
        assert f"line {line}" in capsys.readouterr().err
    assert not (project / ".env").exists()


@pytest.mark.parametrize("gap", ["\n", "\n\n# signs the session cookie\n", "  \r\n"])
def test_a_marker_reaches_over_blank_and_comment_lines(project, gap):
    example = f"# crepidoma:secret\n{gap}A=\n"
    (project / ".env.example").write_text(example, encoding="utf-8")
    assert dev_env.main(["init"]) == 0
    assert len(values(project)["A"]) == 64


@pytest.mark.parametrize(
    "placeholder, current",
    [
        ("change-me", '"change-me"'),
        ('"change-me"', "change-me"),
        ("change-me # set this", "change-me"),
        ("change-me", "'change-me'  # later"),
    ],
)
def test_check_reports_a_value_equal_to_its_placeholder(project, capsys, placeholder, current):
    (project / ".env.example").write_text(
        f"# crepidoma:secret\nA={placeholder}\n", encoding="utf-8"
    )
    (project / ".env").write_text(f"A={current}\n", encoding="utf-8")
    assert dev_env.main(["check"]) == 1
    assert "still the example's value: A" in capsys.readouterr().out
    assert dev_env.main(["init"]) == 1
