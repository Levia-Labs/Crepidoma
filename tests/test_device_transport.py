"""Device choice and the package name that reaches the device shell."""

import random
import re

import device_transport as transport
import pytest


def device(serial, state="device"):
    return transport.Device(serial, state, "")


def test_one_ready_device_needs_no_serial():
    assert transport.select([device("a"), device("b", "offline")], None).serial == "a"
    assert transport.select([device("a"), device("b")], "b").serial == "b"


@pytest.mark.parametrize(
    ("devices", "serial", "code", "word"),
    [
        ([], None, 3, "no device"),
        ([device("a", "unauthorized")], None, 3, "unauthorized"),
        ([device("a"), device("b")], None, 2, "--serial"),
        ([device("a")], "z", 3, "z"),
        ([device("a", "offline")], "a", 3, "offline"),
    ],
)
def test_no_or_unclear_device_is_an_error(devices, serial, code, word):
    with pytest.raises(transport.DeviceError) as error:
        transport.select(devices, serial)
    assert error.value.code == code and word in str(error.value)


def test_only_dotted_identifiers_pass_as_package_names(tmp_path):
    rng = random.Random(5)  # noqa: S311 - seeded test data
    for _ in range(600):
        name = "".join(rng.choice("ab1_.;$ -/'") for _ in range(rng.randrange(1, 10)))
        try:
            accepted = transport.package_name(name, tmp_path)
        except transport.DeviceError:
            continue
        assert accepted == name
        assert re.fullmatch(r"[a-z][a-z0-9_]*(\.[a-z0-9_]+)+", name)


def test_package_comes_from_argument_then_config_never_a_default(tmp_path):
    with pytest.raises(transport.DeviceError) as error:
        transport.package_name(None, tmp_path)
    assert error.value.code == 2
    assert "--package" in str(error.value) and "[device]" in str(error.value)
    (tmp_path / "crepidoma.toml").write_text(
        '[device]\npackage = "com.example.game"\n', encoding="utf-8"
    )
    assert transport.package_name(None, tmp_path) == "com.example.game"
    assert transport.package_name("com.example.other", tmp_path) == "com.example.other"
