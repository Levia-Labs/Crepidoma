"""docker:up, down, ps, health and logs against an injected docker."""

import json
import random
import string
import subprocess

import docker_cli
import docker_health
import docker_stack
import pytest


def row(service, state="running", health="", **extra):
    return {"Service": service, "State": state, "Health": health, "ID": f"id-{service}", **extra}


class FakeDocker:
    def __init__(self, rows=(), services=None, logs="", fail=(), runs=lambda look: (0, "t0")):
        self.rows, self.logs, self.fail = list(rows), logs, fail
        self.runs, self.looks = runs, 0  # restart count and start time at each inspect
        self.services = [r["Service"] for r in self.rows] if services is None else services
        self.calls = []

    def __call__(self, argv, cwd=None, timeout=None):
        self.calls.append((argv, cwd))
        verb = next((a for a in argv if a in ("ps", "config", "up", "down", "logs")), argv[-1])
        if verb in self.fail:
            return docker_cli.Result(1, "", "daemon says no \u2717")
        if verb == "ps":
            rows = self.rows
            if rows and isinstance(rows[0], list):
                rows = self.rows.pop(0) if len(self.rows) > 1 else self.rows[0]
            return docker_cli.Result(0, "\n".join(json.dumps(r) for r in rows), "")
        if verb == "config":
            return docker_cli.Result(0, "\n".join(self.services), "")
        if verb == "logs":
            return docker_cli.Result(0, self.logs, "")
        if verb == "down":
            self.rows = []
        if "inspect" in argv:
            restarts, started = self.runs(self.looks)
            self.looks += 1
            state = {"StartedAt": started, "Health": {"Log": [{"Output": "probe refused"}]}}
            found = [
                {"Id": name, "RestartCount": restarts, "State": state}
                for name in argv[argv.index("inspect") + 1 :]
            ]
            return docker_cli.Result(1 if "inspect" in self.fail else 0, json.dumps(found), "")
        return docker_cli.Result(0, "", "")


@pytest.fixture
def stack(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    folder = tmp_path / "deploy stack"
    folder.mkdir()
    (folder / "compose.yaml").write_text("services: {}\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("COMPOSE_FILE", raising=False)
    monkeypatch.delenv("CREPIDOMA_COMPOSE", raising=False)
    monkeypatch.delenv("CREPIDOMA_DOCKER", raising=False)
    return folder


def go(fake, *argv):
    ticks = iter(range(0, 100000, 10))
    return docker_stack.main(
        [*argv, "--docker", "docker-x"],
        run=fake,
        sleep=lambda _: None,
        clock=lambda: next(ticks),
    )


def verbs(fake):
    return [argv[2] for argv, _ in fake.calls if argv[:2] == ["docker-x", "compose"]]


def test_found_compose_folder_is_the_working_directory(stack):
    fake = FakeDocker([row("web")])
    assert go(fake, "ps") == 0
    argv, cwd = fake.calls[-1]
    assert cwd == stack.resolve() and "-f" not in argv


def test_given_files_and_project_name_reach_compose(stack):
    fake = FakeDocker([row("web")])
    assert go(fake, "ps", "--file", "deploy stack/compose.yaml", "--project-name", "demo") == 0
    argv = fake.calls[-1][0]
    assert argv[argv.index("-f") + 1].endswith("compose.yaml")
    assert argv[argv.index("-p") + 1] == "demo"


def test_missing_given_file_is_usage(stack, capsys):
    assert go(FakeDocker(), "ps", "--file", "nope.yml") == 2


def test_health_passes_only_when_every_service_is_ready(stack, capsys):
    assert go(FakeDocker([row("web", health="healthy"), row("db")]), "health") == 0
    fake = FakeDocker([row("web", health="unhealthy"), row("db", "exited")], logs="boom \u0105")
    assert go(fake, "health") == 1
    out = capsys.readouterr().out
    assert "probe: probe refused" in out and "boom \u0105" in out


@pytest.mark.parametrize("command", ["health", "ps", "logs", "up"])
def test_looking_at_nothing_is_not_a_pass(stack, command):
    assert go(FakeDocker([], services=[]), command) == 1


def test_defined_service_without_a_container_fails(stack, capsys):
    assert go(FakeDocker([row("web")], services=["web", "worker"]), "health") == 1
    assert "worker: no container" in capsys.readouterr().out


def test_one_shot_service_must_be_named(stack):
    rows = [row("web"), row("migrate", "exited", ExitCode=0)]
    assert go(FakeDocker(rows), "health") == 1
    assert go(FakeDocker(rows), "health", "--one-shot", "migrate") == 0
    rows[1]["ExitCode"] = 3
    assert go(FakeDocker(rows), "health", "--one-shot", "migrate") == 1


def test_up_waits_while_starting_then_passes(stack, capsys):
    fake = FakeDocker(
        [[row("web", health="starting")], [row("web", health="healthy")]], services=["web"]
    )
    assert go(fake, "up", "--build") == 0
    assert fake.calls[1][0] == ["docker-x", "compose", "up", "-d", "--build"]
    assert verbs(fake).count("ps") >= 3


def test_up_that_never_becomes_healthy_fails(stack, capsys):
    assert go(FakeDocker([row("web", health="starting")]), "up", "--timeout", "30") == 1
    assert "still starting" in capsys.readouterr().out


def test_up_failure_is_reported(stack, capsys):
    assert go(FakeDocker([row("web")], fail=("up",)), "up") == 1
    assert "daemon says no" in capsys.readouterr().out


def test_down_never_asks_for_volumes_or_images(stack, capsys):
    fake = FakeDocker([row("web")])
    assert go(fake, "down") == 0
    assert fake.calls[-2][0] == ["docker-x", "compose", "down"]
    assert "volumes kept" in capsys.readouterr().out


@pytest.mark.parametrize("argv", [["down", "--", "-v"], ["up", "--", "--volumes"]])
def test_options_cannot_be_smuggled_as_service_names(stack, argv):
    fake = FakeDocker([row("web")])
    assert go(fake, *argv) == 2
    assert not any("-v" in a or "--volumes" in a for a, _ in fake.calls)


def test_service_names_never_start_with_a_dash():
    rng = random.Random(7)  # noqa: S311
    alphabet = string.ascii_letters + string.digits + "-_. ;&$\n"
    for _ in range(500):
        name = "".join(rng.choices(alphabet, k=rng.randint(0, 8)))
        try:
            docker_cli.service_name(name)
        except docker_cli.UsageError:
            continue
        assert name and name[0] not in "-." and not set(name) & set(" ;&$\n")


def test_logs_are_bounded(stack, capsys, tmp_path):
    logs = "\n".join(f"web | line {n}" for n in range(200))
    fake = FakeDocker([row("web")], logs=logs)
    assert go(fake, "logs", "web", "--tail", "200", "--report", str(tmp_path / "l.txt")) == 0
    out = capsys.readouterr().out
    assert len(out.splitlines()) <= 20 and "line 199" in out
    assert fake.calls[-1][0][-4:] == ["--no-color", "--tail", "200", "web"]
    assert go(fake, "logs", "--tail", "0") == 2


def test_ps_shows_published_ports(stack, capsys):
    ports = [{"PublishedPort": 8192, "TargetPort": 80, "Protocol": "tcp"}]
    assert go(FakeDocker([row("web", Publishers=ports)]), "ps") == 0
    assert "8192->80/tcp" in capsys.readouterr().out


def test_parse_ps_reads_both_shapes():
    rows = [row("a"), row("b")]
    lines = "\n".join(json.dumps(r) for r in rows)
    assert docker_health.parse_ps(json.dumps(rows)) == docker_health.parse_ps(lines) == rows
    assert docker_health.parse_ps(" \n") == []


def test_missing_docker_names_the_argument_and_variable(stack, capsys):
    assert docker_stack.main(["ps"], run=FakeDocker(), which=lambda _: None) == 2
    err = capsys.readouterr().err
    assert "--docker" in err and "CREPIDOMA_DOCKER" in err


def test_standalone_compose_when_the_plugin_is_absent(stack):
    fake = FakeDocker([row("web")], fail=("version",))
    assert docker_stack.main(["ps"], run=fake, which=lambda name: f"bin-{name}") == 0
    assert fake.calls[-1][0][0] == "bin-docker-compose"


def test_leftover_run_containers_are_not_services(stack):
    oneoff = row(
        "web",
        "exited",
        Labels="a=1,com.docker.compose.oneoff=True",  # scrub:allow Docker label
    )
    assert go(FakeDocker([row("web"), oneoff], services=["web"]), "health") == 0


def test_a_timeout_that_is_not_a_number_is_usage(stack, capsys):
    (stack.parent / "crepidoma.toml").write_text('[docker]\ntimeout = "soon"\n', encoding="utf-8")
    fake = FakeDocker([row("web")])
    assert go(fake, "up") == 2
    assert "timeout" in capsys.readouterr().err and "up" not in verbs(fake)


@pytest.mark.parametrize("command", ["up", "health"])
def test_a_crash_loop_that_looks_ready_never_passes(stack, capsys, command):
    fake = FakeDocker([row("web")], runs=lambda look: (look, f"t{look}"))
    assert go(fake, command) == 1
    assert "restarted during the check" in capsys.readouterr().out


def test_a_new_start_time_alone_is_a_restart(stack):
    fake = FakeDocker([row("web")], runs=lambda look: (0, f"t{look}"))
    assert go(fake, "health") == 1


def test_one_restart_then_stable_passes(stack):
    fake = FakeDocker([row("web")], runs=lambda look: (min(look, 1), "t0"))
    assert go(fake, "up") == 0


def test_a_restart_after_looking_settled_starts_over(stack):
    up, loop = [row("web")], [row("web", "restarting")]
    fake = FakeDocker([up, loop, up, up], services=["web"])
    assert go(fake, "up") == 0
    assert verbs(fake).count("ps") >= 4


def test_restart_counts_that_cannot_be_read_are_not_a_pass(stack, capsys):
    assert go(FakeDocker([row("web")], fail=("inspect",)), "health") == 1
    assert "restart" in capsys.readouterr().out


@pytest.mark.parametrize("settle, looks", [("0", 2), ("40", 5)])
def test_ready_must_hold_for_the_settle_time(stack, settle, looks):
    fake = FakeDocker([row("web")])
    assert go(fake, "health", "--settle", settle) == 0
    assert verbs(fake).count("ps") == looks
