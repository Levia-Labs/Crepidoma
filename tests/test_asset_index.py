import random
import subprocess
import time

import asset_common as ac
import asset_index as ai

G1, G2 = "a" * 32, "b" * 32


def repo(root, files):
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)


def meta(guid):
    return f"fileFormatVersion: 2\nguid: {guid}\n"


def test_parse_guid_reads_only_the_declaring_line():
    rng = random.Random(3)  # noqa: S311
    for _ in range(200):
        guid = "".join(rng.choice("0123456789abcdef") for _ in range(32))
        nested = f"  remap: {{fileID: 1, guid: {G2}, type: 2}}\n"
        assert ai.parse_guid(nested + meta(guid)) == guid
    assert ai.parse_guid("guid: short\n") is None


def test_unity_ignored_paths_need_no_meta():
    for path in ("Assets/.x", "Assets/S~/a.cs", "Assets/a.tmp", "Assets/P.bundle/c/d"):
        assert not ai.needs_meta(path), path
    assert ai.needs_meta("Assets/P.bundle")
    assert ai.needs_meta("Assets/Game/a.cs")


def test_index_maps_both_ways_and_reads_a_ref(tmp_path):
    repo(tmp_path, {"Assets/a.mat": "x", "Assets/a.mat.meta": meta(G1)})
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t", "commit", "-qm", "i"],
        cwd=tmp_path,
        check=True,
    )
    (tmp_path / "Assets/a.mat.meta").write_text(meta(G2), encoding="utf-8")
    cfg = ac.load_config(tmp_path)
    assert ai.load_index(tmp_path, cfg).assets_of(G2) == ["Assets/a.mat"]
    old = ai.load_index(tmp_path, cfg, ref="HEAD")
    assert old.guid_of("Assets/a.mat") == G1
    assert old.assets_of(G2) == []


def test_references_counts_per_file(tmp_path):
    body = f"%YAML 1.1\n a: {{guid: {G1}}} b: {{guid: {G1}}}\n c: {{guid: {G2}}}\n"
    repo(tmp_path, {"Assets/s p/é.prefab": body, "Assets/n.txt": body})
    found = ai.references(tmp_path, {G1}, [":(glob)Assets/**/*.prefab"])
    assert dict(found) == {G1: {"Assets/s p/é.prefab": 2}}
    every = ai.references(tmp_path, None, [":(glob)Assets/**/*.prefab"])
    assert set(every) == {G1, G2}


def test_index_build_stays_fast_for_50000_entries():
    metas = {f"Assets/f{i % 500}/a{i}.png.meta": f"{i:032x}" for i in range(50_000)}
    start = time.perf_counter()
    index = ai.GuidIndex(metas)
    assert index.duplicates() == {}
    assert index.assets_of(f"{4999:032x}") == ["Assets/f499/a4999.png"]
    assert time.perf_counter() - start < 2.0


def test_user_grep_settings_do_not_change_the_result(tmp_path):
    repo(tmp_path, {"Assets/a.prefab": f"%YAML 1.1\n a: {{guid: {G1}}}\n"})
    for key in ("grep.lineNumber", "grep.column", "submodule.recurse"):
        subprocess.run(["git", "config", key, "true"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "color.grep", "always"], cwd=tmp_path, check=True)
    found = ai.references(tmp_path, {G1}, [":(glob)Assets/**/*.prefab"])
    assert dict(found[G1]) == {"Assets/a.prefab": 1}


def test_index_mode_reads_what_is_staged_not_the_working_tree(tmp_path):
    repo(tmp_path, {"Assets/a.meta": meta(G1), "Assets/gone.meta": meta(G2)})
    (tmp_path / "Assets/a.meta").write_text(meta("c" * 32), encoding="utf-8")
    (tmp_path / "Assets/gone.meta").unlink()
    (tmp_path / "Assets/new.meta").write_text(meta("d" * 32), encoding="utf-8")
    staged = ai.load_index(tmp_path, ac.load_config(tmp_path), index=True)
    assert staged.metas == {"Assets/a.meta": G1, "Assets/gone.meta": G2}


def test_tracked_files_that_match_gitignore_are_read(tmp_path):
    repo(tmp_path, {"Assets/Build/a.meta": meta(G1), "Assets/Build/p.prefab": f" guid: {G1}\n"})
    (tmp_path / ".gitignore").write_text("Build/\n", encoding="utf-8")
    cfg = ac.load_config(tmp_path)
    assert ai.load_index(tmp_path, cfg).metas == {"Assets/Build/a.meta": G1}
    assert ai.load_index(tmp_path, cfg, index=True).metas == {"Assets/Build/a.meta": G1}
    assert dict(ai.references(tmp_path, {G1}, [":(literal)Assets"])[G1]) == {
        "Assets/Build/a.meta": 1,
        "Assets/Build/p.prefab": 1,
    }


def test_index_takes_unstaged_and_untracked_metas_from_the_working_tree(tmp_path):
    repo(tmp_path, {"Assets/a.meta": meta(G1), "Assets/gone.meta": meta(G2)})
    (tmp_path / "Assets/a.meta").write_text(meta("c" * 32), encoding="utf-8")
    (tmp_path / "Assets/gone.meta").unlink()
    (tmp_path / "Assets/new.meta").write_text(meta("d" * 32), encoding="utf-8")
    found = ai.load_index(tmp_path, ac.load_config(tmp_path)).metas
    assert found == {"Assets/a.meta": "c" * 32, "Assets/new.meta": "d" * 32}


def test_unity_ignored_folders_are_skipped_everywhere(tmp_path):
    hidden = ["Assets/S~/a.meta", "Assets/.h/a.meta", "Assets/cvs/a.meta", "Assets/x~.meta"]
    body = f" guid: {G1}\n"
    repo(tmp_path, {**{p: meta(G1) for p in hidden}, "Assets/S~/p.prefab": body})
    (tmp_path / "Assets/S~/new.meta").write_text(meta(G2), encoding="utf-8")
    (tmp_path / "Library/PackageCache/p@1/Samples~").mkdir(parents=True)
    (tmp_path / "Library/PackageCache/p@1/Samples~/s.meta").write_text(meta(G2), encoding="utf-8")
    (tmp_path / ".gitignore").write_text("Library/\n", encoding="utf-8")
    cfg = ac.load_config(tmp_path)
    assert ai.load_index(tmp_path, cfg).metas == {}
    assert ai.load_index(tmp_path, cfg, index=True).metas == {}
    assert ai.present(tmp_path, "Assets") == set()
    assert ai.references(tmp_path, {G1}, [":(literal)Assets"]) == {}
    assert ai.packaged_guids(tmp_path, cfg) == set()


def test_text_behind_a_content_filter_is_read_from_the_working_tree(tmp_path):
    repo(tmp_path, {".gitattributes": "*.asset filter=stub\n"})
    for key, value in (("clean", "echo version pointer"), ("smudge", "cat")):
        subprocess.run(["git", "config", f"filter.stub.{key}", value], cwd=tmp_path, check=True)
    (tmp_path / "Assets").mkdir()
    (tmp_path / "Assets/a.asset").write_text(f"%YAML 1.1\n a: {{guid: {G1}}}\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
    for index in (False, True):
        found = ai.references(tmp_path, {G1}, [":(literal)Assets"], index=index)
        assert dict(found[G1]) == {"Assets/a.asset": 1}


def test_many_guids_are_found_the_same_way_as_one(tmp_path):
    rng = random.Random(5)  # noqa: S311
    guids = ["".join(rng.choice("0123456789abcdef") for _ in range(32)) for _ in range(40)]
    forms = ("guid: {}", "GUID:{}", "guid={}&t=3", '\\"guid\\":\\"{}\\"', "{}", "a,{},b")
    lines = [rng.choice(forms).format(g) for g in guids[:30] for _ in range(rng.randint(1, 3))]
    blob = "  _typelessdata: " + guids[30] * 20
    body = "\n".join([*lines, f"{guids[0]},{guids[1]}", blob]) + "\n"
    repo(tmp_path, {"Assets/a.asset": body})
    spec = [":(literal)Assets"]
    many = ai.references(tmp_path, set(guids[:30] + guids[31:]), spec)
    one = {}
    for guid in guids[:30]:
        one.update(ai.references(tmp_path, {guid}, spec))
    assert many == one


def test_a_json_settings_file_is_searched_not_binary(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "Assets").mkdir()
    (tmp_path / "Assets/json.asset").write_text('{\n "a": 1\n}\n', encoding="utf-8")
    (tmp_path / "Assets/binary.asset").write_bytes(b"{\0\1")
    assert ai.unsearched(tmp_path, ("Assets",)) == ["Assets/binary.asset"]
