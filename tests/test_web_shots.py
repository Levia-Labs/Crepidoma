"""web_shots planning and capture loop, with a fake renderer in place of the browser."""

import random
import re
from contextlib import contextmanager
from pathlib import Path

import pytest
import web_shots

DRIVE, ETC = "C:", "/etc"  # invented paths are built from pieces


class Fake:
    """Stands in for the browser and the blank-image check."""

    def __init__(self, fail: str = "", blank: str = "") -> None:
        self.jobs: list = []
        self.fail, self.blank = fail, blank

    def render(self, job, options) -> bytes:
        self.jobs.append(job)
        if self.fail and self.fail in job.url:
            raise web_shots.ShotError("HTTP 500")
        return job.url.encode()

    def install(self, monkeypatch) -> "Fake":
        @contextmanager
        def browser(options):
            yield self.render

        monkeypatch.setattr(web_shots, "browser", browser)
        monkeypatch.setattr(
            web_shots,
            "is_blank",
            lambda data, share: bool(self.blank) and self.blank.encode() in data,
        )
        return self


@pytest.fixture(params=["shots", "sub project/screen shots"])
def out(request, tmp_path, monkeypatch) -> Path:
    monkeypatch.chdir(tmp_path)
    return tmp_path / request.param


def args(out: Path, *extra: str) -> list[str]:
    return ["--base-url", "http://127.0.0.1:1", "--out", str(out), *extra]


@pytest.mark.parametrize("seed", range(100))
def test_slug_is_always_a_safe_file_name(seed):
    rng = random.Random(seed)  # noqa: S311
    alphabet = 'ab/.?&=%\\:*<>|" é-_#'
    url = "http://h.invalid/" + "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 200)))
    assert re.fullmatch(r"[\w-]{1,80}", web_shots.slug(url))


def test_every_route_size_and_theme_is_shot(out, monkeypatch, capsys):
    fake = Fake().install(monkeypatch)
    extra = ("--routes", "/,about/team", "--sizes", "800x600,390x844", "--themes", "light,dark")
    assert web_shots.main(args(out, *extra)) == 0
    assert len(fake.jobs) == 8
    assert (out / "root-800x600-light.png").is_file()
    assert (out / "about-team-390x844-dark.png").read_bytes() == b"http://127.0.0.1:1/about/team"
    assert capsys.readouterr().out.startswith("ok 8 of 8")


def test_rejected_and_blank_pages_write_nothing(out, monkeypatch, capsys):
    Fake(fail="/broken", blank="/empty").install(monkeypatch)
    assert web_shots.main(args(out, "--routes", "broken,empty,fine")) == 1
    assert [path.name for path in out.iterdir()] == ["fine-1280x720-light.png"]
    report = capsys.readouterr().out
    assert "fail 2 of 3" in report and "HTTP 500" in report and "blank page" in report


def test_existing_files_are_kept_without_force(out, monkeypatch, capsys):
    fake = Fake().install(monkeypatch)
    out.mkdir(parents=True)
    (out / "root-1280x720-light.png").write_bytes(b"old")
    assert web_shots.main(args(out)) == 2
    assert not fake.jobs and (out / "root-1280x720-light.png").read_bytes() == b"old"
    assert "--force" in capsys.readouterr().err
    assert web_shots.main(args(out, "--force")) == 0


def test_nothing_to_shoot_is_a_usage_error(out, monkeypatch, capsys):
    Fake().install(monkeypatch)
    assert web_shots.main(["--out", str(out)]) == 2
    assert "--base-url" in capsys.readouterr().err
    assert web_shots.main(args(out, "--routes", ",")) == 2
    assert web_shots.main(args(out, "--sizes", "800")) == 2
    assert web_shots.main(args(out, "--themes", "neon")) == 2
    assert web_shots.main(["--url", f"file://{ETC}/hosts", "--out", str(out)]) == 2
    assert web_shots.main(["--url", "http://h.invalid/a"]) == 2
    assert web_shots.main(args(out, "--routes", "a/b,a-b")) == 2


def test_settings_come_from_the_config(tmp_path, monkeypatch):
    (tmp_path / "crepidoma.toml").write_text(
        '[web]\nbase_url = "http://localhost:1"\nroutes = ["/x"]\nsizes = ["10x20"]\n'
        'themes = ["dark"]\nshots_dir = "pictures"\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    fake = Fake().install(monkeypatch)
    assert web_shots.main([]) == 0
    assert (tmp_path / "pictures" / "x-10x20-dark.png").is_file()
    assert fake.jobs[0].url == "http://localhost:1/x"


def test_missing_browser_is_not_now(out, monkeypatch, capsys):
    @contextmanager
    def browser(options):
        raise web_shots.Unavailable("no browser")
        yield

    monkeypatch.setattr(web_shots, "browser", browser)
    assert web_shots.main(args(out)) == 3
    assert "playwright install" in capsys.readouterr().err


def test_routes_survive_shells_that_rewrite_slashes(out, monkeypatch, capsys):
    fake = Fake().install(monkeypatch)
    assert web_shots.main(args(out, "--routes", f"{DRIVE}/tools/git/,about")) == 2
    assert "leading slash" in capsys.readouterr().err
    assert web_shots.main(args(out, "--routes", ".,about")) == 0
    assert [job.url for job in fake.jobs] == ["http://127.0.0.1:1/", "http://127.0.0.1:1/about"]
