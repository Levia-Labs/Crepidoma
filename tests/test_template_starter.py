import json
import re
import tomllib

import pytest
import template_starter as starter

NAMES = ["unity-game", "unity-package", "web-react", "web-static", "web-fullstack"]
VALUES = {
    "title": "Bob's Zażółć (demo)",
    "company": "O'Example Studio",
    "name": "my-game",
    "namespace": "Example.Game",
    "package": "com.example.game",
    "unity_version": "6000.0.1f1",
    "unity_min": "6000.0",
    "web_port": "18080",
    "api_port": "18000",
    "port": "15173",
}


def values_for(name):
    return {i.name: VALUES[i.name] for i in starter.load(name).inputs}


def test_the_five_starters_are_listed():
    assert starter.names() == sorted(NAMES)


@pytest.mark.parametrize("name", ["", "nope", "..", "web-react/..", "../rules"])
def test_unknown_starter_is_refused(name):
    with pytest.raises(starter.StarterError):
        starter.load(name)


@pytest.mark.parametrize("name", NAMES)
def test_rendered_files_parse_and_hold_no_placeholder(name):
    yaml = pytest.importorskip("yaml")
    loaded = starter.load(name)
    outputs = starter.render(loaded, starter.collect(loaded, values_for(name)))
    for need in ("README.md", "CLAUDE.md", "Taskfile.yml", ".gitignore", "crepidoma.toml"):
        assert need in outputs, need
    assert ".pre-commit-config.yaml" in outputs
    for path, data in outputs.items():
        text = data.decode("utf-8")
        assert not re.search(r"@@\w+@@", text + path), path
        assert "\r" not in text
        if path.endswith((".json", ".asmdef")):
            json.loads(text)
        elif path.endswith(".toml"):
            tomllib.loads(text)
        elif path.endswith((".yml", ".yaml")):
            assert yaml.safe_load(text)


@pytest.mark.parametrize("name", NAMES)
def test_shared_templates_are_reused_not_copied(name):
    loaded = starter.load(name)
    outputs = starter.render(loaded, starter.collect(loaded, values_for(name)))
    shared = starter.TEMPLATES / ".pre-commit-config.yaml"
    wanted = shared.read_bytes().replace(b"\r\n", b"\n")
    for hook in loaded.without_hooks:
        wanted = wanted.replace(f"      - id: {hook}\n".encode(), b"")
    assert outputs[".pre-commit-config.yaml"] == wanted
    assert b"claude: .crepidoma/taskfiles/claude" in outputs["Taskfile.yml"]
    assert b"crepidoma plugin" in outputs["CLAUDE.md"]
    assert b"Project name" not in outputs["CLAUDE.md"]
    assert b"Purpose, one line" not in outputs["CLAUDE.md"]
    assert not (loaded.folder / ".pre-commit-config.yaml").exists()


def test_missing_inputs_are_listed_together():
    loaded = starter.load("unity-package")
    with pytest.raises(starter.StarterError) as error:
        starter.collect(loaded, {"title": "Game"})
    for need in ("package", "company", "namespace", "unity_min"):
        assert need in str(error.value)


def test_unknown_and_invalid_inputs_are_refused():
    loaded = starter.load("web-react")
    with pytest.raises(starter.StarterError, match="naem"):
        starter.collect(loaded, {"naem": "x", "name": "game", "title": "Game"})
    with pytest.raises(starter.StarterError, match="port"):
        starter.collect(loaded, {"name": "game", "title": "Game", "port": "80"})


def test_two_ports_must_differ():
    loaded = starter.load("web-fullstack")
    given = {"name": "game", "title": "Game", "web_port": "18000", "api_port": "18000"}
    with pytest.raises(starter.StarterError, match="differ"):
        starter.collect(loaded, given)


def test_no_port_is_published_on_all_interfaces():
    yaml = pytest.importorskip("yaml")
    loaded = starter.load("web-fullstack")
    outputs = starter.render(loaded, starter.collect(loaded, values_for("web-fullstack")))
    compose = yaml.safe_load(outputs["compose.yaml"].decode("utf-8"))
    published = [p for s in compose["services"].values() for p in s.get("ports", [])]
    assert published and all(p.startswith("127.0.0.1:") for p in published)
    assert all("healthcheck" in s for s in compose["services"].values())
    example = outputs[".env.example"].decode("utf-8")
    assert all(line.endswith("=") for line in example.split() if "=" in line)


def test_versions_are_pinned():
    for name in ("web-react", "web-fullstack"):
        loaded = starter.load(name)
        outputs = starter.render(loaded, starter.collect(loaded, values_for(name)))
        package = json.loads(outputs["package.json"])
        for section in ("dependencies", "devDependencies"):
            for version in package.get(section, {}).values():
                assert re.fullmatch(r"\d+\.\d+\.\d+", version), version


def rendered(name, **given):
    loaded = starter.load(name)
    return starter.render(loaded, starter.collect(loaded, values_for(name) | given))


def test_containers_run_without_root_on_matching_ports():
    yaml = pytest.importorskip("yaml")
    outputs = rendered("web-fullstack")
    web = outputs["web/Dockerfile"].decode("utf-8")
    assert re.search(r"(?m)^FROM nginxinc/nginx-unprivileged:\d+\.\d+\.\d+-alpine$", web)
    assert re.search(r"(?m)^USER nobody$", outputs["api/Dockerfile"].decode("utf-8"))
    assert not re.search(r"(?m)^USER (root|0)\b", web)
    listen = re.search(r"listen (\d+);", outputs["web/nginx.conf"].decode("utf-8"))[1]
    service = yaml.safe_load(outputs["compose.yaml"].decode("utf-8"))["services"]["web"]
    assert int(listen) > 1024
    assert f"EXPOSE {listen}\n" in web
    assert service["ports"][0].endswith(f":{listen}")
    assert service["healthcheck"]["test"][-1] == f"http://127.0.0.1:{listen}/"


@pytest.mark.parametrize("name,dev", [("web-react", "15173"), ("web-fullstack", "5173")])
def test_vite_binds_the_address_the_docs_name(name, dev):
    outputs = rendered(name)
    config = outputs["vite.config.ts"].decode("utf-8")
    assert config.count('host: "127.0.0.1"') == 2
    assert f"port: {dev}," in config and "port: 4173," in config
    assert config.count("strictPort: true") == 2
    for document in ("README.md", "CLAUDE.md"):
        assert f"http://127.0.0.1:{dev}" in outputs[document].decode("utf-8"), document


def test_package_scripts_do_not_depend_on_name_lookup():
    # A namespace part such as Assert or Debug hides an imported type of the same name.
    outputs = rendered("unity-package", namespace="Acme.Assert")
    scripts = {p: d.decode("utf-8") for p, d in outputs.items() if p.endswith(".cs")}
    assert len(scripts) == 4
    for path, text in scripts.items():
        assert not re.search(r"(?m)^using ", text), path
        bare = re.sub(r"global::[\w.]+", "", re.sub(r'"[^"\n]*"', '""', text))
        for name in ("Assert", "Is", "Test", "Debug", "MenuItem", "MonoBehaviour"):
            assert not re.search(rf"(?<![\w.]){name}\b(?=[.\](\n])", bare), (path, name)


def test_the_static_page_folder_holds_only_the_page():
    outputs = rendered("web-static")
    assert tomllib.loads(outputs["crepidoma.toml"].decode("utf-8"))["web"] == {"build_dir": "site"}
    assert sorted(p for p in outputs if p.startswith("site/")) == [
        "site/index.html",
        "site/styles.css",
    ]
    hooks = outputs[".pre-commit-config.yaml"].decode("utf-8")
    assert "crepidoma-folder-readmes" not in hooks and "crepidoma-scrub" in hooks


@pytest.mark.parametrize("port", ["5173", "4173"])
def test_a_port_the_starter_uses_itself_is_refused(port):
    loaded = starter.load("web-fullstack")
    with pytest.raises(starter.StarterError, match="already used"):
        starter.collect(loaded, values_for("web-fullstack") | {"api_port": port})


def test_the_proxy_looks_the_api_address_up_again():
    # nginx keeps the first address of a literal upstream; a recreated API then gets 502.
    conf = rendered("web-fullstack")["web/nginx.conf"].decode("utf-8")
    assert "resolver 127.0.0.11 " in conf
    assert re.search(r"set \$api http://api:8000;", conf)
    assert re.search(r"proxy_pass \$api;", conf)
