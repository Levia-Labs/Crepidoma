import os
import random

import harvest_calls
import pytest


def names(command):
    return [name for _, name in harvest_calls.calls(command)]


def test_task_calls_reads_command_positions_only():
    command = "cd x && rtk task build -- task no\nFOO=1 task -s test:file F=a; echo task nope"

    assert harvest_calls.calls(command) == [("x", "build"), ("x", "test:file")]


@pytest.mark.parametrize(
    "command",
    [
        "# then; task build",
        "ls # && task build",
        "echo 'a; task build'",
        'git commit -m "fix\ntask build"',
        "cat > notes.txt <<'END'\ntask build\nEND",
        "cat <<-END >> notes.txt\n\ttask build\n\tEND",
        "x = @'\nit's\ntask build\n'@",
        "bash -c 'task build'",
        "task --summary build",
        "grep task build.log",
    ],
)
def test_text_that_only_mentions_a_task_is_not_a_call(command):
    assert names(command) == []


@pytest.mark.parametrize(
    "command",
    [
        "if task build; then echo; fi",
        "while ! task build; do sleep 1; done",
        "x && { task build; }",
        'out="$(task build)"',
        "OUT=$(task build 2>&1 | tail -3)",
        "timeout 600 task build > log.txt",
        "rtk proxy task build",
        "echo $((1<<2))\ntask build",
        "cat <<END\ntext\nEND\ntask build",
        "task -o prefixed build",
    ],
)
def test_every_way_of_running_a_task_is_a_call(command):
    assert names(command) == ["build"]


@pytest.mark.parametrize(
    ("command", "where"),
    [
        ("cd ../other && task x", "../other"),
        ("cd a; cd b && task x", "a/b"),
        ("task -d ../other x", "../other"),
        ("task --dir ../other x", "../other"),
        ("task --dir=../other x", "../other"),
        ('cd "../a b" && task x', "../a b"),
        ("(cd ../other && ls); task x", None),
        ("task -t ../other/Taskfile.yml x", "../other"),
        ("cd $SOMEWHERE && task x", harvest_calls.UNKNOWN),
        ("task -g x", harvest_calls.UNKNOWN),
        ("pushd ../other && task x", "../other"),
        ("Push-Location ../other; task x", "../other"),
        ("set-location -Path ../other; task x", "../other"),
        ("Push-Location -StackName s -Path ../other; task x", "../other"),
        ("sl ../other; task x", "../other"),
        ("pushd ../other; popd; task x", None),
        ("Push-Location a; Pop-Location; task x", None),
        ("cd a; pushd b; popd; task x", "a"),
        ("pushd a; pushd b; popd; task x", "a"),
        ("cd a; popd; task x", "a"),
        ("pushd a; (popd; ls); task x", "a"),
    ],
)
def test_the_directory_a_call_runs_in(command, where):
    assert harvest_calls.calls(command) == [(where, "x")]


def test_calls_survive_any_mix_of_noise_and_separators():
    rng = random.Random(7)  # noqa: S311
    noise = ["echo 'task no; x'", "# task no", 'printf "%s" "a && task no"', "ls -la", "true"]
    for _ in range(300):
        expected, parts = [], []
        for _ in range(rng.randrange(1, 8)):
            if rng.random() < 0.5:
                name = f"n{rng.randrange(9)}:s{rng.randrange(9)}"
                expected.append(name)
                parts.append(rng.choice(["", "if ", "FOO=1 ", "rtk "]) + f"task {name}")
            else:
                parts.append(rng.choice(noise))
        command = "".join(
            part + ("\n" if part.startswith("#") else rng.choice([" && ", "; ", " | ", "\n"]))
            for part in parts
        )
        assert names(command) == expected, command


def test_directory_keeps_deleted_places_and_refuses_unknown_ones(tmp_path):
    base = (tmp_path / "a dir").resolve()
    (base / "b").mkdir(parents=True)

    assert harvest_calls.directory(None, base) == base
    assert harvest_calls.directory("b", base) == base / "b"
    assert harvest_calls.directory("b/../gone", base) == base / "gone"
    assert harvest_calls.directory(harvest_calls.UNKNOWN, base) is None


@pytest.mark.skipif(os.name != "nt", reason="Git Bash drive paths")
def test_directory_reads_git_bash_drive_paths(tmp_path):
    drive, rest = tmp_path.resolve().as_posix().split(":", 1)
    spelled = f"/{drive.lower()}{rest}"

    assert harvest_calls.directory(spelled, tmp_path) == tmp_path.resolve()
