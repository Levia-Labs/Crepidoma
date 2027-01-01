"""Find a program on PATH: absolute entries only, never the folder the caller stands in."""

import os
import shutil
from collections.abc import Callable
from pathlib import Path


def find_program(name: str, which: Callable = shutil.which) -> str | None:
    """Full path of `name`, with its .exe or .cmd on Windows, or None."""
    for folder in os.get_exec_path():
        place = Path(folder)
        if place.is_absolute() and (found := which(str(place / name))):
            return found
    return None
