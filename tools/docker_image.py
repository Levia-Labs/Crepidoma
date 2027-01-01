"""Build an image, check it by running a command in it, tag it; push only when confirmed.

Usage: docker_image.py build --image NAME --tag T --check "CMD" [--registry HOST]
       docker_image.py push --registry HOST --image NAME --tag T --confirm yes
Exit 0 ok, 1 failure, 2 usage, 3 not confirmed or registry unreachable.
Config: [docker.image] name, registry, tags, check, context, dockerfile.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import dev_common as common
import docker_cli
from dev_common import UsageError
from project_root import repo_top

# OCI distribution grammar for registry host, repository path and tag.
HOST_RE = re.compile(r"[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?(:[0-9]{1,5})?")
PART = r"[a-z0-9]+((\.|_|__|-+)[a-z0-9]+)*"
NAME_RE = re.compile(rf"{PART}(/{PART})*")
TAG_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}")
ENV_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
DIGEST_RE = re.compile(r"sha256:[0-9a-f]{64}")
# Registry answers that clearly mean "this manifest does not exist".
ABSENT = ("manifest unknown", "no such manifest")
DENIED = ("unauthorized", "denied")
# A drive path inside an argument: how Git Bash (MSYS) rewrites a leading `/`.
DRIVE_RE = re.compile(r"(?:^|[\s=])[A-Za-z]:[/\\]")


def is_absent(ref: str, answer: str) -> bool:
    """True only for a clear "no such manifest" answer about this very reference."""
    lines = [line.strip().lower() for line in answer.splitlines()]
    if any(word in line for word in DENIED for line in lines):
        return False
    names = [ref]
    hub = ref.startswith("docker.io/")  # scrub:allow Docker Hub's official namespace
    if hub and ref.count("/") == 1:
        names.append(ref.replace("/", "/library/"))
    exact = {f"error: {name}: not found".lower() for name in names}  # buildx's own wording
    return any(line in exact or any(text in line for text in ABSENT) for line in lines)


def check_not_rewritten(check: str) -> None:
    """MSYSTEM is set by Git Bash; MSYS_NO_PATHCONV switches its path rewriting off."""
    rewriting = os.environ.get("MSYSTEM") and not os.environ.get("MSYS_NO_PATHCONV")
    if rewriting and DRIVE_RE.search(check):
        raise UsageError(
            "Git Bash rewrote a path in --check into a drive path; set MSYS_NO_PATHCONV=1 "
            "or put the command in [docker.image] check"
        )


def is_host(part: str) -> bool:
    """Docker reads a first path part with a dot, a port or `localhost` as a registry."""
    return "." in part or ":" in part or part == "localhost"


def repository(registry: str, name: str) -> str:
    """`[registry/]name`, both validated."""
    head, _, rest = name.partition("/")
    if rest and is_host(head):
        if registry and registry != head:
            raise UsageError("--image already names another registry than --registry")
        registry, name = head, rest
    if registry and not HOST_RE.fullmatch(registry):
        raise UsageError(f"not a registry host: {registry!r}")
    if not NAME_RE.fullmatch(name):
        raise UsageError(f"not an image name (lower case, no tag): {name!r}")
    return f"{registry}/{name}" if registry else name


def reference(registry: str, name: str, tag: str) -> str:
    if not TAG_RE.fullmatch(tag):
        raise UsageError(f"not an image tag: {tag!r}")
    return f"{repository(registry, name)}:{tag}"


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    sub = top.add_subparsers(dest="command", required=True)
    for command in ("build", "push"):
        cmd = sub.add_parser(command)
        cmd.add_argument("--image", help="repository name without tag")
        cmd.add_argument("--registry", help="registry host; required to push")
        cmd.add_argument("--tag", action="append", default=[], help="repeatable")
        cmd.add_argument("--docker", help="docker executable")
        cmd.add_argument("--report", help="write full output here")
        cmd.add_argument("--timeout", type=float, default=3600, help="seconds per docker step")
        if command == "build":
            cmd.add_argument("--check", help="command run in the built image")
            cmd.add_argument("--context")
            cmd.add_argument("--dockerfile")
            cmd.add_argument("--target")
            cmd.add_argument("--pull", action="store_true")
            cmd.add_argument("--build-arg", action="append", default=[])
            cmd.add_argument("--label", action="append", default=[])
            cmd.add_argument("--env", action="append", default=[], help="NAME for the check")
        else:
            cmd.add_argument("--confirm", default="")
            cmd.add_argument("--overwrite", action="append", default=[], help="tag that may move")
    return top


def names(args, config: dict) -> tuple[str, list[str]]:
    """Repository and references; nothing here has a default."""
    name = args.image or config.get("name")
    if not name:
        raise UsageError("pass --image NAME or set [docker.image] name")
    tags = args.tag or common.words(config.get("tags"))
    if not tags:
        raise UsageError("pass --tag TAG or set [docker.image] tags")
    registry = str(args.registry or config.get("registry") or "")
    refs = [reference(registry, str(name), tag) for tag in tags]
    return repository(registry, str(name)), refs


def sources(args, config: dict) -> tuple[Path, Path]:
    """Build context and Dockerfile, given or discovered."""
    cwd, top = Path.cwd(), repo_top(Path.cwd())
    context = None
    if args.context:
        context = (cwd / args.context).resolve()
    elif config.get("context"):
        context = (top / str(config["context"])).resolve()
    if context and not context.is_dir():
        raise UsageError("--context / [docker.image] context is not a folder")
    if args.dockerfile:
        dockerfile = common.given_file(args.dockerfile, cwd, "--dockerfile")
    elif config.get("dockerfile"):
        dockerfile = common.given_file(str(config["dockerfile"]), top, "[docker.image] dockerfile")
    elif context and (context / "Dockerfile").is_file():
        dockerfile = context / "Dockerfile"
    else:
        dockerfile = common.locate_dir(cwd, ("Dockerfile",), "--dockerfile") / "Dockerfile"
    return context or dockerfile.parent, dockerfile


def revision_labels(context: Path) -> list[str]:
    """Standard OCI labels for the commit and build time."""
    done = subprocess.run(
        ["git", "-C", str(context), "rev-parse", "HEAD"],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    created = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    labels = [f"org.opencontainers.image.created={created}"]  # scrub:allow OCI label
    if done.returncode == 0:
        labels.append(
            f"org.opencontainers.image.revision={done.stdout.strip()}"  # scrub:allow OCI label
        )
    return labels


def build_options(args, context: Path) -> list[str]:
    options = ["--pull"] if args.pull else []
    options += ["--target", args.target] if args.target else []
    for arg in args.build_arg:
        options += ["--build-arg", arg]
    for label in [*revision_labels(context), *args.label]:
        options += ["--label", label]
    return options


def build(args, config: dict, docker: Callable, run: docker_cli.Run) -> tuple[list[str], int]:
    _, refs = names(args, config)
    check_not_rewritten(args.check or "")
    check = common.words(args.check or config.get("check"))
    if not check:
        raise UsageError('pass --check "CMD" or set [docker.image] check; unchecked stays untagged')
    if not all(ENV_RE.fullmatch(name) for name in args.env):
        raise UsageError("--env takes a variable name only; its value comes from the environment")
    context, dockerfile = sources(args, config)
    program = docker()
    with tempfile.TemporaryDirectory() as folder:
        iidfile = Path(folder) / "iid"
        command = [program, "build", *build_options(args, context), "--iidfile", str(iidfile)]
        done = run([*command, "-f", str(dockerfile), str(context)], timeout=args.timeout)
        image = iidfile.read_text(encoding="utf-8").strip() if iidfile.is_file() else ""
    if done.code or not image:
        return [*done.tail(40), "build: FAIL, nothing tagged"], 1
    env = [part for name in args.env for part in ("--env", name)]
    name = f"crepidoma-check-{uuid.uuid4().hex}"
    command = [program, "run", "--rm", "--name", name, *env]
    command += ["--entrypoint", check[0], image, *check[1:]]
    checked, removal = None, []
    try:
        checked = run(command, timeout=args.timeout)
    finally:
        if checked is None or checked.timed_out:  # the client is gone, its container may not be
            removal = [docker_cli.remove_container(program, name, run)]
            if checked is None:
                print(removal[0], file=sys.stderr)
    output = [*checked.tail(40), *removal]
    if checked.code:
        return [*output, f"check: FAIL (exit {checked.code}), nothing tagged"], 1
    for ref in refs:
        tagged = run([program, "tag", image, ref], timeout=args.timeout)
        if tagged.code:
            return [*tagged.tail(), f"tag: FAIL {ref}"], 1
    return [*output[-5:], f"image: built, checked, tagged {' '.join(refs)}"], 0


def remote(program: str, ref: str, args, run: docker_cli.Run) -> docker_cli.Result:
    return run([program, "buildx", "imagetools", "inspect", ref], timeout=args.timeout)


def blocked(program: str, refs: list[str], args, run: docker_cli.Run) -> tuple[list[str], int]:
    """Every tag is checked before the first push; ([], 0) when all may be pushed."""
    ids = set()
    for ref in refs:
        done = run([program, "image", "inspect", "--format", "{{.Id}}", ref], timeout=args.timeout)
        if done.code:
            return [*done.tail(), f"push: FAIL, no local {ref}; build it first"], 1
        ids.add(done.out.strip())
    if len(ids) != 1:
        return ["push: FAIL, the tags name different local images; build again"], 1
    for ref in refs:
        if ref.rpartition(":")[2] in args.overwrite:
            continue
        seen = remote(program, ref, args, run)
        if seen.code == 0:
            return [f"push: FAIL, {ref} is published; pass --overwrite TAG to move it"], 1
        if not is_absent(ref, f"{seen.out}\n{seen.err}"):
            return [*seen.tail(), f"push: not now, cannot tell whether {ref} is published"], 3
    return [], 0


def push(args, config: dict, docker: Callable, run: docker_cli.Run) -> tuple[list[str], int]:
    repo, refs = names(args, config)
    head, _, rest = repo.partition("/")
    if not rest or not is_host(head):
        raise UsageError("push needs a registry: pass --registry or set [docker.image] registry")
    if args.confirm != "yes":
        return [f"push: not confirmed; would push {' '.join(refs)}; rerun with CONFIRM=yes"], 3
    program = docker()
    lines, code = blocked(program, refs, args, run)
    if code:
        return lines, code
    for ref in refs:
        done = run([program, "push", ref], timeout=args.timeout)
        if done.code:
            return [*done.tail(), f"push: FAIL {ref}"], 1
    digests = set()
    for ref in refs:
        found = DIGEST_RE.search(remote(program, ref, args, run).out)
        if not found:
            return [f"push: pushed, but no digest could be read for {ref}"], 1
        digests.add(found.group(0))
    if len(digests) != 1:
        return ["push: FAIL, remote digests differ between tags"], 1
    return [*[f"pushed {ref}" for ref in refs], f"push: ok, digest {digests.pop()}"], 0


def run_command(args, run: docker_cli.Run, which: Callable) -> int:
    config = common.section(Path.cwd(), "docker", "image")
    action = build if args.command == "build" else push
    lines, code = action(args, config, lambda: docker_cli.find_docker(args.docker, which), run)
    common.emit(lines, args.report, keep="tail")
    return code


def main(
    argv: list[str] | None = None,
    *,
    run: docker_cli.Run = docker_cli.execute,
    which: Callable = shutil.which,
) -> int:
    return common.run_main(lambda: run_command(parser().parse_args(argv), run, which))


if __name__ == "__main__":
    sys.exit(main())
