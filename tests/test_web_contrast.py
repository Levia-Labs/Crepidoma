"""web_color parsing and ratios, web_contrast token blocks and the pair gate."""

import random
import subprocess
from pathlib import Path

import pytest
import web_color
import web_contrast

CSS = """/* } */
@layer base {
  :root { --page: 0 0% 100%; --ink: #000; --soft: var(--ink); --label: "}{;"; }
  .night { --page: #000000; --ink: rgb(255 255 255 / 100%) }
}
@media (prefers-color-scheme: dark) { :root, .alt { --page: #111; } }
.btn { background: url("data:image/png;base64,AA=="); --ghost: #777 }
"""


@pytest.fixture(params=["style.css", "sub project/look and feel/tokens.css"])
def css(request, tmp_path, monkeypatch) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)
    path = tmp_path / request.param
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(CSS, encoding="utf-8")
    return path


@pytest.mark.parametrize("seed", range(100))
def test_ratio_is_symmetric_and_in_range(seed):
    rng = random.Random(seed)  # noqa: S311
    first, second = (f"#{rng.randrange(1 << 24):06x}" for _ in range(2))
    one = web_color.pair_ratio(first, second)
    assert 1 <= one <= 21 + 1e-9
    assert one == pytest.approx(web_color.pair_ratio(second, first))


@pytest.mark.parametrize(
    "text",
    [
        *["#fff", "#ffff", "#ffffff", "#ffffffff", "rgb(255, 255, 255)", "hsl(0 0% 100%)"],
        *["0 0% 100%", "white", "oklch(1 0 0)", "oklch(100% 0 120deg / 1)"],
    ],
)
def test_spellings_of_white(text):
    rgb, alpha = web_color.parse_color(text)
    assert alpha == 1
    assert rgb == pytest.approx((1, 1, 1), abs=0.002)


def test_ratio_is_floored_and_bad_colours_are_refused():
    assert web_color.format_ratio(4.499999) == "4.49"
    assert web_color.format_ratio(web_color.pair_ratio("#000", "#fff")) == "21.00"
    for text in ("red-ish", "#ff", "rgb(1 2)", "oklch(2 0 0 / 2)"):
        with pytest.raises(ValueError, match="colour"):
            web_color.parse_color(text)
    with pytest.raises(ValueError, match="opaque"):
        web_color.pair_ratio("#000", "#ffffff80")


def test_tokens_keep_media_blocks_apart(css):
    blocks = web_contrast.parse_blocks(css.read_text(encoding="utf-8"))
    assert blocks[":root"]["page"] == "0 0% 100%"
    assert blocks["@media (prefers-color-scheme: dark) .alt"] == {"page": "#111"}
    assert blocks[".btn"] == {"ghost": "#777"}


def test_pairs_pass_and_fail_per_theme(css, capsys):
    flags = ["--css", str(css), "--theme", "day=:root", "--theme", "night=:root,.night"]
    assert web_contrast.main([*flags, "--pair", "soft:page", "--pair", "--ink:page"]) == 0
    assert capsys.readouterr().out.startswith("ok 4 pairs")
    assert web_contrast.main([*flags, "--pair", "#777:page", "--pair", "ink:nope"]) == 1
    out = capsys.readouterr().out
    assert "fail 3 of 4 pairs" in out and "nope" in out
    assert web_contrast.main([*flags, "--pair", "#777:page:1"]) == 0


def test_literal_pairs_need_no_css(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert web_contrast.main(["--pair", "#000:#fff"]) == 0
    assert "21.00" in capsys.readouterr().out


def test_config_supplies_css_themes_and_pairs(css, tmp_path, capsys):
    (tmp_path / "crepidoma.toml").write_text(
        f'[web]\ncss = "{css.relative_to(tmp_path).as_posix()}"\npairs = ["ink:page"]\n'
        '[web.themes]\nnight = [".night"]\n',
        encoding="utf-8",
    )
    assert web_contrast.main([]) == 0
    assert "night ink on page 21.00" in capsys.readouterr().out


def test_nothing_checked_is_never_a_pass(css, capsys):
    assert web_contrast.main(["--css", str(css)]) == 2
    assert "--pair" in capsys.readouterr().err
    assert web_contrast.main(["--css", str(css), "--theme", "x=.gone", "--pair", "ink:page"]) == 2
    assert web_contrast.main(["--css", "no.css", "--pair", "ink:page"]) == 2
    assert web_contrast.main(["--pair", "ink"]) == 2
    assert web_contrast.main(["--pair", "#000:#fff", "--min", "0"]) == 2


@pytest.mark.parametrize("depth", range(1, 6))
def test_nested_var_fallbacks_resolve(depth):
    value = "#000"
    for level in range(depth):
        value = f"var(--gone{level}, {value})"
    assert web_contrast.resolve(value, {}) == "#000"
    assert (
        web_contrast.resolve(f"rgb(var(--a, var(--b)) {value[:0]}0 0)", {"b": "9"}) == "rgb(9 0 0)"
    )
    with pytest.raises(ValueError, match="--nope"):
        web_contrast.resolve("var(--x, var(--nope))", {})
    with pytest.raises(ValueError, match="unbalanced"):
        web_contrast.resolve("var(--x, (", {})
