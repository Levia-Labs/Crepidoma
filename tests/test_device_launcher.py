"""cmd.exe parses the arguments of a .bat or .cmd launcher, so unsafe ones are refused."""

import random
import subprocess

import device_transport as transport
import pytest

USR = "/usr"  # invented paths are built from pieces


@pytest.fixture
def ran(monkeypatch):
    calls = []

    def run(command, **_options):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, b"", b"")

    monkeypatch.setattr(transport.subprocess, "run", run)
    return calls


def test_any_accepted_batch_argument_is_free_of_cmd_metacharacters(ran):
    rng = random.Random(6)  # noqa: S311 - seeded test data
    alphabet = 'ab =-:/\\.&|<>^%!"()\r\n'
    accepted = 0
    for _ in range(800):
        argument = "".join(rng.choice(alphabet) for _ in range(rng.randrange(1, 7)))
        try:
            transport.execute([rng.choice(["tool.bat", "TOOL.CMD", "tool.bat. "]), argument])
        except transport.DeviceError as error:
            assert error.code == 2 and set(argument) & set('&|<>^%!"()\r\n')
            continue
        accepted += 1
        assert not set(argument) & set('&|<>^%!"()\r\n')
    assert accepted and len(ran) == accepted


def test_a_program_takes_any_argument(ran):
    transport.execute(["tool.exe", "a&b"])
    transport.execute([f"{USR}/bin/tool", "(x)"])
    assert len(ran) == 2


def test_the_launcher_may_sit_in_a_folder_with_parentheses(ran):
    transport.execute(["C Programs (x86)/tool.bat", "--out=plain name"])
    assert len(ran) == 1
