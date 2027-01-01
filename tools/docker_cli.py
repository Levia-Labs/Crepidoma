"""Find docker and compose, run them without a shell, and validate names passed to them.

Usage: import docker_cli
"""

import os
import re
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import dev_common as common
import docker_proc
from dev_common import UsageError
from project_root import repo_top

DOCKER_ENV = "CREPIDOMA_DOCKER"
COMPOSE_ENV = "CREPIDOMA_COMPOSE"
# Default file names fixed by Docker Compose (documented by the vendor).
COMPOSE_NAMES = ("compose.yaml", "compose.yml", "docker-compose.yaml", "docker-compose.yml")
SERVICE_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")  # Compose service name syntax
PROJECT_RE = re.compile(r"[a-z0-9][a-z0-9_-]*")  # Compose project name syntax


@dataclass
class Result:
    code: int
    out: str = ""
    err: str = ""
    timed_out: bool = False

    def tail(self, count: int = 8) -> list[str]:
        return [line for line in f"{self.out}\n{self.err}".splitlines() if line.strip()][-count:]


Run = Callable[..., Result]


def execute(argv: list[str], cwd: Path | None = None, timeout: float | None = None) -> Result:
    """Run argv; output is decoded as UTF-8 whatever the console code page is."""
    try:
        return Result(*docker_proc.run(argv, cwd, timeout))
    except subprocess.TimeoutExpired:
        return Result(124, "", f"timed out after {timeout:.0f}s", timed_out=True)
    except OSError as error:
        return Result(127, "", f"{type(error).__name__}: {error}")


def remove_container(program: str, name: str, run: Run) -> str:
    """Stop and remove the one container of this name, which the caller started."""
    run([program, "stop", name], timeout=60)
    done = run([program, "rm", "--force", name], timeout=60)
    if done.code == 0 or "no such container" in done.err.lower():
        return f"container {name} stopped and removed"
    return f"container {name} may still run; remove it: docker rm --force {name}"


def service_name(name: str) -> str:
    """A service name that cannot be read as an option such as `--volumes`."""
    if not SERVICE_RE.fullmatch(name):
        raise UsageError(f"not a compose service name: {name!r}")
    return name


def find_docker(given: str | None, which: Callable = shutil.which) -> str:
    found = given or os.environ.get(DOCKER_ENV) or which("docker")
    if not found:
        raise UsageError(f"docker not found; pass --docker PATH or set {DOCKER_ENV}")
    return found


def compose_command(
    docker: str | None, compose: str | None, run: Run, which: Callable
) -> list[str]:
    """`--compose`, its variable, the docker plugin, then a standalone docker-compose."""
    standalone = compose or os.environ.get(COMPOSE_ENV)
    if standalone:
        return [standalone]
    binary = docker or os.environ.get(DOCKER_ENV) or which("docker")
    if binary and run([binary, "compose", "version"], timeout=30).code == 0:
        return [binary, "compose"]
    standalone = which("docker-compose")
    if standalone:
        return [standalone]
    raise UsageError(
        "docker compose not found; pass --docker or --compose PATH, "
        f"or set {DOCKER_ENV} or {COMPOSE_ENV}"
    )


def compose_target(
    cwd: Path, files: list[str], project: str | None, config: dict
) -> tuple[list[str], Path]:
    """Global compose options and working folder.

    A discovered file is used by running in its folder, so that Compose also loads its
    override file, which `-f` would skip.
    """
    options: list[str] = []
    top = repo_top(cwd)
    chosen = [common.given_file(name, cwd, "--file") for name in files]
    if not chosen:
        configured = common.words(config.get("files"))
        chosen = [common.given_file(name, top, "[docker] files") for name in configured]
    for path in chosen:
        options += ["-f", str(path)]
    project = project or config.get("project_name")
    if project:
        if not PROJECT_RE.fullmatch(str(project)):
            raise UsageError("--project-name: lower-case letters, digits, - and _ only")
        options += ["-p", str(project)]
    if chosen or os.environ.get("COMPOSE_FILE"):  # COMPOSE_FILE is Compose's own variable
        return options, cwd
    return options, common.locate_dir(cwd, COMPOSE_NAMES, "--file")
