import random
from pathlib import Path

import program_path
import pytest


@pytest.mark.parametrize("seed", range(30))
def test_the_answer_is_the_first_absolute_folder_holding_the_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, seed: int
) -> None:
    rng = random.Random(seed)  # noqa: S311 - seeded test data, not cryptography
    relative = ["", ".", "bin", str(Path("..") / "bin")]
    absolute = [str(tmp_path / name) for name in ("a", "b c", "d")]
    folders = rng.sample(relative + absolute, k=rng.randrange(1, 8))
    holding = set(rng.sample(absolute, k=rng.randrange(0, 4)))
    monkeypatch.setattr(program_path.os, "get_exec_path", lambda: folders)
    asked: list[str] = []

    def which(path: str) -> str | None:
        asked.append(path)
        return path if str(Path(path).parent) in holding else None

    expected = next((str(Path(f) / "tool") for f in folders if f in holding), None)
    assert program_path.find_program("tool", which) == expected
    assert all(Path(path).is_absolute() for path in asked)
