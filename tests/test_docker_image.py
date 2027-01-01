"""docker:image build, verify, tag and push against an injected docker."""

import random
import string
import sys
from pathlib import Path

import docker_cli
import docker_image
import pytest

C, D = "C:", "D:"  # invented paths are built from pieces

DIGEST = "sha256:" + "0123456789abcdef" * 4
REF = ["--registry", "registry.example.com", "--image", "team/game", "--tag", "1.0.0"]


class FakeDocker:
    def __init__(
        self, check=0, remote=(), ids=None, push=0, broken="", absent="ERROR: {ref}: not found"
    ):
        self.check, self.remote, self.push, self.broken = check, set(remote), push, broken
        self.ids, self.calls, self.absent = ids, [], absent

    def __call__(self, argv, cwd=None, timeout=None):
        self.calls.append(argv)
        verb = argv[1]
        if verb == "build":
            Path(argv[argv.index("--iidfile") + 1]).write_text(DIGEST, encoding="utf-8")
        if verb == "run":
            return docker_cli.Result(self.check, "check says \u2713", "")
        if verb == "image":
            return docker_cli.Result(0, (self.ids or {}).get(argv[-1], DIGEST), "")
        if verb == "push":
            self.remote.add(argv[-1])
            return docker_cli.Result(self.push, "", "denied" if self.push else "")
        if verb == "buildx":
            if self.broken:
                return docker_cli.Result(1, "", self.broken)
            if argv[-1] in self.remote:
                return docker_cli.Result(0, f"Name: {argv[-1]}\nDigest: {DIGEST}\n", "")
            return docker_cli.Result(1, "", self.absent.format(ref=argv[-1]))
        return docker_cli.Result(0, "", "")


@pytest.fixture(params=["", "apps/back end"])
def project(request, tmp_path, monkeypatch):
    (tmp_path / ".git").mkdir()
    folder = tmp_path / request.param
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
    monkeypatch.chdir(folder)
    return folder


def go(fake, *argv):
    return docker_image.main([*argv, "--docker", "docker-x"], run=fake)


def verbs(fake):
    return [c[1] for c in fake.calls]


def test_build_runs_the_check_before_tagging(project, capsys):
    fake = FakeDocker()
    assert go(fake, "build", *REF, "--tag", "latest", "--check", "app --self-test") == 0
    assert verbs(fake) == ["build", "run", "tag", "tag"]
    name = fake.calls[1][4]
    assert name.startswith("crepidoma-check-")
    command = ["docker-x", "run", "--rm", "--name", name, "--entrypoint", "app", DIGEST]
    assert fake.calls[1] == [*command, "--self-test"]
    assert fake.calls[-1][-1] == "registry.example.com/team/game:latest"
    assert str(project.resolve()) == fake.calls[0][-1]


def test_failed_check_tags_nothing(project, capsys):
    fake = FakeDocker(check=1)
    assert go(fake, "build", *REF, "--check", "app") == 1
    assert "tag" not in verbs(fake) and "check says" in capsys.readouterr().out


@pytest.mark.parametrize("missing", ["--image", "--tag", "--check"])
def test_required_values_have_no_default(project, capsys, missing):
    argv = [*REF, "--check", "app"]
    at = argv.index(missing)
    del argv[at : at + 2]
    fake = FakeDocker()
    assert go(fake, "build", *argv) == 2
    assert missing in capsys.readouterr().err and not fake.calls


def test_config_supplies_the_values(project, capsys):
    (project / "crepidoma.toml").write_text(
        '[docker.image]\nname = "game"\ntags = ["dev"]\ncheck = ["app", "-V"]\n', encoding="utf-8"
    )
    fake = FakeDocker()
    assert go(fake, "build", "--env", "TOKEN_NAME", "--label", "a=b") == 0
    assert fake.calls[-1] == ["docker-x", "tag", DIGEST, "game:dev"]
    assert fake.calls[1][5:7] == ["--env", "TOKEN_NAME"]


def test_env_takes_names_only(project):
    assert go(FakeDocker(), "build", *REF, "--check", "app", "--env", "A=secret") == 2


@pytest.mark.parametrize("confirm", [[], ["--confirm", ""], ["--confirm", "y"]])
def test_push_needs_confirm_yes(project, capsys, confirm):
    fake = FakeDocker()
    assert go(fake, "push", *REF, *confirm) == 3
    assert "push" not in verbs(fake) and "CONFIRM=yes" in capsys.readouterr().out


def test_push_has_no_default_registry(project, capsys):
    fake = FakeDocker()
    assert go(fake, "push", "--image", "team/game", "--tag", "1", "--confirm", "yes") == 2
    assert "--registry" in capsys.readouterr().err and not fake.calls


def test_push_confirms_equal_digests(project, capsys):
    fake = FakeDocker()
    assert go(fake, "push", *REF, "--tag", "latest", "--confirm", "yes") == 0
    assert verbs(fake).count("push") == 2 and DIGEST in capsys.readouterr().out


def test_published_tag_is_not_overwritten_unless_named(project, capsys):
    ref = "registry.example.com/team/game:1.0.0"
    fake = FakeDocker(remote=[ref])
    assert go(fake, "push", *REF, "--confirm", "yes") == 1
    assert "push" not in verbs(fake)
    assert go(fake, "push", *REF, "--confirm", "yes", "--overwrite", "1.0.0") == 0


def test_unreachable_registry_is_not_now(project):
    fake = FakeDocker(broken="dial tcp: timeout")
    assert go(fake, "push", *REF, "--confirm", "yes") == 3
    assert "push" not in verbs(fake)


def test_push_refuses_tags_naming_different_images(project):
    ids = {"registry.example.com/team/game:latest": "sha256:" + "f" * 64}
    fake = FakeDocker(ids=ids)
    assert go(fake, "push", *REF, "--tag", "latest", "--confirm", "yes") == 1
    assert "push" not in verbs(fake)


def test_references_are_validated():
    assert docker_image.reference("localhost:5000", "a/b", "v1") == "localhost:5000/a/b:v1"
    rng = random.Random(3)  # noqa: S311
    alphabet = string.ascii_letters + string.digits + "-_./: ;$"
    for _ in range(800):
        parts = ["".join(rng.choices(alphabet, k=rng.randint(1, 8))) for _ in range(3)]
        try:
            ref = docker_image.reference(*parts)
        except docker_cli.UsageError:
            continue
        assert not ref.startswith("-") and not set(ref) & set(" ;$")


@pytest.mark.parametrize(
    "answer",
    ["manifest unknown: manifest unknown", "no such manifest: x", "ERROR: {ref}: not found"],
)
def test_a_clear_absent_answer_allows_the_push(project, answer):
    fake = FakeDocker(absent=answer)
    assert go(fake, "push", *REF, "--confirm", "yes") == 0


@pytest.mark.parametrize(
    "answer",
    [
        "docker: 'buildx' command not found",
        "ERROR: dial tcp: lookup registry.example.com: host not found",
        "ERROR: {ref}: unexpected status: 404 Not Found",
        "name unknown: repository name not known to registry",
        "unauthorized: manifest unknown",
        "ERROR: registry.example.com/team/game:other: not found",
    ],
)
def test_any_other_answer_stops_the_push(project, answer):
    fake = FakeDocker(absent=answer)
    assert go(fake, "push", *REF, "--confirm", "yes") == 3
    assert "push" not in verbs(fake)


@pytest.mark.parametrize(
    "check", [f"{C}/Program Files/Git/app/bin --x", f"app --root={D}/Git/data", rf"app {C}\x"]
)
def test_a_check_rewritten_by_git_bash_is_refused(project, monkeypatch, capsys, check):
    monkeypatch.setenv("MSYSTEM", "MINGW64")
    monkeypatch.delenv("MSYS_NO_PATHCONV", raising=False)
    fake = FakeDocker()
    assert go(fake, "build", *REF, "--check", check) == 2
    assert "MSYS_NO_PATHCONV=1" in capsys.readouterr().err and not fake.calls
    monkeypatch.setenv("MSYS_NO_PATHCONV", "1")
    assert go(fake, "build", *REF, "--check", check) == 0


def test_a_url_in_the_check_is_not_a_rewritten_path(project, monkeypatch):
    monkeypatch.setenv("MSYSTEM", "MINGW64")
    monkeypatch.delenv("MSYS_NO_PATHCONV", raising=False)
    assert go(FakeDocker(), "build", *REF, "--check", "app http://localhost/x") == 0


class Stuck(FakeDocker):
    """The check never returns: it times out, or the user interrupts it."""

    def __init__(self, interrupt=False, removal=0):
        super().__init__()
        self.interrupt, self.removal = interrupt, removal

    def __call__(self, argv, cwd=None, timeout=None):
        done = super().__call__(argv, cwd, timeout)
        if argv[1] == "run":
            if self.interrupt:
                raise KeyboardInterrupt
            return docker_cli.Result(124, "", "timed out after 5s", timed_out=True)
        if argv[1] == "rm" and self.removal:
            return docker_cli.Result(1, "", "cannot remove: daemon busy")
        return done


def check_name(fake):
    run = fake.calls[1]
    return run[run.index("--name") + 1]


def test_a_timed_out_check_removes_exactly_its_own_container(project, capsys):
    fake = Stuck()
    assert go(fake, "build", *REF, "--check", "app") == 1
    name = check_name(fake)
    assert fake.calls[2:] == [["docker-x", "stop", name], ["docker-x", "rm", "--force", name]]
    assert "timed out" in capsys.readouterr().out
    other = Stuck()
    go(other, "build", *REF, "--check", "app")
    assert check_name(other) != name


def test_an_interrupted_check_removes_its_container(project):
    fake = Stuck(interrupt=True)
    with pytest.raises(KeyboardInterrupt):
        go(fake, "build", *REF, "--check", "app")
    assert fake.calls[-1] == ["docker-x", "rm", "--force", check_name(fake)]


def test_a_container_that_cannot_be_removed_is_named(project, capsys):
    fake = Stuck(removal=1)
    assert go(fake, "build", *REF, "--check", "app") == 1
    assert f"remove it: docker rm --force {check_name(fake)}" in capsys.readouterr().out


@pytest.mark.parametrize("code", [1, 124])
def test_a_check_that_ended_by_itself_is_not_removed(project, code):
    fake = FakeDocker(check=code)
    assert go(fake, "build", *REF, "--check", "app") == 1
    assert verbs(fake) == ["build", "run"]


def test_a_real_timeout_is_marked():
    done = docker_cli.execute([sys.executable, "-c", "import time; time.sleep(30)"], timeout=1)
    assert done.timed_out and done.code == 124
