import random
import subprocess

import pytest
import store_checksums
import store_release_draft as draft


class Gh:
    """Stands in for gh: no test reaches GitHub."""

    def __init__(self, refs="", releases="", fail=""):
        self.refs, self.releases, self.fail, self.calls = refs, releases, fail, []

    def __call__(self, command, **kwargs):
        self.calls.append(command[1:])
        text = " ".join(command[1:])
        if self.fail and self.fail in text:
            return subprocess.CompletedProcess(command, 1, "", "HTTP 401: denied ☃\n")
        if "matching-refs" in text:
            out = self.refs
        elif command[1] == "api":
            out = self.releases
        else:
            out = "https://example.com/releases/untagged-000000\n"
        return subprocess.CompletedProcess(command, 0, out, "")

    @property
    def created(self):
        return [call for call in self.calls if call[:2] == ["release", "create"]]


@pytest.fixture(params=["dist", "nested area/out put"])
def setup(request, tmp_path, monkeypatch):
    folder = tmp_path / request.param
    folder.mkdir(parents=True)
    (folder / "game pack.zip").write_bytes(b"payload")
    store_checksums.write(folder)
    (tmp_path / "notes.md").write_text("Fixes.", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    argv = ["v1.2.3", "--dir", str(folder), "--notes", "notes.md", "--gh", "fake-gh"]
    return argv, {"CONFIRM": "yes"}, folder


def test_creates_a_draft_with_files_and_checksums(setup, capsys):
    argv, env, folder = setup
    fake = Gh(refs="refs/tags/v1.2.30\n", releases="v1.2.2\n")
    assert draft.main(argv, run=fake, env=env) == 0
    call = fake.created[0]
    assert "--draft" in call
    assert [str(folder.resolve() / n) for n in ("game pack.zip", "SHA256SUMS.txt")] == call[3:5]
    assert "not published" in capsys.readouterr().out


def test_without_confirm_gh_is_never_called(setup):
    argv, _, _ = setup
    fake = Gh()
    assert draft.main(argv, run=fake, env={}) == 3
    assert not fake.calls


@pytest.mark.parametrize(
    "fake",
    [
        Gh(refs="refs/tags/v1.2.3\n"),
        Gh(releases="v1.2.3\n"),
        Gh(fail="matching-refs"),
        Gh(fail="/releases"),
    ],
)
def test_existing_or_unknown_remote_state_creates_nothing(setup, fake):
    argv, env, _ = setup
    assert draft.main(argv, run=fake, env=env) == 1
    assert not fake.created


def test_repo_is_passed_to_every_call(setup):
    argv, env, _ = setup
    fake = Gh()
    assert draft.main([*argv, "--repo", "example/game"], run=fake, env=env) == 0
    assert all("example/game" in " ".join(call) for call in fake.calls)


@pytest.mark.parametrize("change", ["changed", "extra", "no-sums", "folder"])
def test_unverified_folder_creates_nothing(setup, change):
    argv, env, folder = setup
    if change == "changed":
        (folder / "game pack.zip").write_bytes(b"other")
    elif change == "extra":
        (folder / "late.bin").write_bytes(b"x")
    elif change == "no-sums":
        (folder / "SHA256SUMS.txt").unlink()
    else:
        (folder / "sub").mkdir()
        (folder / "sub" / "a").write_bytes(b"x")
        store_checksums.write(folder)
    fake = Gh()
    assert draft.main(argv, run=fake, env=env) == 1
    assert not fake.calls


@pytest.mark.parametrize("tag", ["-x", "a b", "a..b", "v1/", "v1.", "v1#x"])
def test_bad_tags_exit_2(setup, tag):
    argv, env, _ = setup
    assert draft.main([*argv[1:], "--", tag], run=Gh(), env=env) == 2


def test_accepted_tags_are_safe_in_a_url():
    rng = random.Random(5)  # noqa: S311 - seeded test data
    for _ in range(2000):
        tag = "".join(rng.choices("av1._+-/ ?#%&{}\\\n", k=rng.randint(1, 8)))
        if draft.TAG.fullmatch(tag):
            assert not set(tag) & set(" ?#%&{}\\\n")
            assert ".." not in tag
            assert tag[0] not in "-/."


def test_missing_inputs_exit_2(setup, tmp_path):
    argv, env, _ = setup
    assert draft.main(["v1", "--notes", "notes.md"], run=Gh(), env=env) == 2
    (tmp_path / "notes.md").write_text("  ", encoding="utf-8")
    assert draft.main(argv, run=Gh(), env=env) == 2
    assert draft.main([*argv, "--publish"], run=Gh(), env=env) == 2
