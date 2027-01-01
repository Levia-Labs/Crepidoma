import random
import subprocess

import asset_common as ac
import asset_meta
import asset_ref
import asset_shader_dups
import pytest

G = "a" * 32


@pytest.fixture(params=("", "client app/Gra é"))
def project(request, tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    root = tmp_path / request.param
    for name, text in {
        "ProjectSettings/ProjectVersion.txt": "v\n",
        "Assets/a.mat": "%YAML 1.1\n",
        "Assets/a.mat.meta": f"guid: {G}\n",
        "Assets/Ext.meta": f"guid: {'b' * 32}\n",
    }.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    (root / "Assets/Ext").mkdir()
    entry = f"160000,{'c' * 40},{(root / 'Assets/Ext').relative_to(tmp_path).as_posix()}"
    args = ["git", "update-index", "--add", "--cacheinfo", entry]
    subprocess.run(args, cwd=tmp_path, check=True)
    monkeypatch.chdir(tmp_path)
    return root


def test_meta_never_says_clean(project, capsys):
    assert asset_meta.main([]) == 0
    out = capsys.readouterr().out
    assert "clean" not in out and "not searched: submodule Assets/Ext" in out


@pytest.mark.parametrize(
    ("tool", "argv"),
    [
        (asset_ref, ["refs", G]),
        (asset_ref, ["guid", "d" * 32]),
        (asset_shader_dups, []),
    ],
)
def test_lookups_name_what_they_did_not_search(project, capsys, tool, argv):
    tool.main(argv)
    captured = capsys.readouterr()
    assert "not searched: submodule Assets/Ext" in captured.out + captured.err


def test_chunks_keep_every_item_in_order_and_within_the_limit():
    rng = random.Random(3)  # noqa: S311 - repeatable test data
    for _ in range(300):
        items = ["x" * rng.randint(1, 60) for _ in range(rng.randint(0, 40))]
        limit = rng.randint(1, 200)
        parts = list(ac.chunks(items, limit))
        assert [i for part in parts for i in part] == items
        assert all(part for part in parts)
        assert all(len(p) == 1 or sum(len(i) + 3 for i in p) <= limit for p in parts)
