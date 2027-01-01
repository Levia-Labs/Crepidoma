"""web_common receipts, web_serve path resolution and web_size gate."""

import json
import random
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest
import web_common
import web_serve
import web_size


@pytest.fixture(params=["out", "sub project/built site"])
def site(request, tmp_path, monkeypatch) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)
    folder = tmp_path / request.param
    (folder / "docs").mkdir(parents=True)
    (folder / "index.html").write_text("home", encoding="utf-8")
    (folder / "docs" / "index.html").write_text("docs", encoding="utf-8")
    (folder / "app.js").write_bytes(b"x" * 500_000)
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")
    return folder


@pytest.mark.parametrize("seed", range(40))
def test_bounded_never_exceeds_its_limits(seed):
    rng = random.Random(seed)  # noqa: S311
    lines = ["é" * rng.randint(0, 90) for _ in range(rng.randint(0, 60))]
    out = web_common.bounded(lines)
    assert len(out) <= 20
    assert len("\n".join(out).encode()) <= 1024
    assert out == lines or "more lines" in out[-1]


@pytest.mark.parametrize("seed", range(100))
def test_resolve_never_leaves_the_root(seed, site):
    rng = random.Random(seed)  # noqa: S311
    parts = ["..", "%2e%2e", "docs", "secret.txt", "%2f", "\\", "%5c", "c:", "", ".", "app.js"]
    path = "/" + "/".join(rng.choice(parts) for _ in range(rng.randint(1, 5)))
    kind, found = web_serve.resolve(site, path, spa=bool(seed % 2))
    if kind == "file":
        assert Path(found).resolve().is_relative_to(site.resolve())
    if kind == "redirect":
        assert not str(found).startswith("//")


def test_resolve_index_redirect_and_fallback(site):
    assert web_serve.resolve(site, "/")[1] == site.resolve() / "index.html"
    assert web_serve.resolve(site, "/docs") == ("redirect", "/docs/")
    assert web_serve.resolve(site, "//docs") == ("redirect", "/docs/")
    assert web_serve.resolve(site, "/about") == ("missing", None)
    assert web_serve.resolve(site, "/about", spa=True)[1] == site.resolve() / "index.html"
    assert web_serve.resolve(site, "/gone.png", spa=True) == ("missing", None)


def test_server_answers_over_loopback(site):
    server = web_serve.make_server(site, 0, spa=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with urllib.request.urlopen(f"{base}/some/route?q=1") as response:  # noqa: S310
            assert response.read() == b"home"
        with pytest.raises(urllib.error.HTTPError, match="404"):
            urllib.request.urlopen(f"{base}/gone.css")  # noqa: S310
    finally:
        server.shutdown()
        server.server_close()


def test_serve_refuses_a_missing_or_empty_folder(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "empty").mkdir()
    assert web_serve.main([]) == 2
    assert "--build-dir" in capsys.readouterr().err
    assert web_serve.main(["--build-dir", "empty"]) == 2
    assert web_serve.main(["--build-dir", "nowhere"]) == 2


def test_size_passes_and_fails_against_the_limit(site, capsys):
    assert web_size.main(["--build-dir", str(site), "--max-mb", "1"]) == 0
    assert capsys.readouterr().out.startswith("ok 0.50 / 1 MB, 3 files")
    assert web_size.main(["--build-dir", str(site), "--max-mb", "0.1", "--top", "1"]) == 1
    assert capsys.readouterr().out.splitlines() == [
        "over 0.50 / 0.1 MB, 3 files",
        "app.js 500 KB",
    ]
    assert web_size.main(["--build-dir", str(site), "--max-mb", "1", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["files"] == 3


def test_size_reads_folder_and_limit_from_the_config(site, tmp_path, capsys):
    relative = site.relative_to(tmp_path).as_posix()
    config = f'[web]\nbuild_dir = "{relative}"\nmax_mb = 2\n'
    (tmp_path / "crepidoma.toml").write_text(config, encoding="utf-8")
    assert web_size.main([]) == 0
    assert "/ 2 MB" in capsys.readouterr().out


def test_size_never_passes_on_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "empty").mkdir()
    assert web_size.main(["--build-dir", "empty", "--max-mb", "1"]) == 2
    assert web_size.main(["--build-dir", "empty"]) == 2
    assert "max_mb" in capsys.readouterr().err
    assert web_size.main(["--max-mb", "1"]) == 2


def test_a_port_in_use_is_reported_not_shared(site, capsys):
    first = web_serve.make_server(site, 0)
    threading.Thread(target=first.serve_forever, daemon=True).start()
    try:
        port = first.server_port
        with pytest.raises(OSError, match=""):
            web_serve.make_server(site, port).server_close()
        assert web_serve.main(["--build-dir", str(site), "--port", str(port)]) == 1
        assert "cannot listen" in capsys.readouterr().err
    finally:
        first.shutdown()
        first.server_close()
