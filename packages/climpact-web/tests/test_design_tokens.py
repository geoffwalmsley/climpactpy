"""Design tokens (#71, #118): WCAG contrast of every colour pair the components use, in
both themes, computed from the values in the Tailwind theme; the theme's scales; the
compiled stylesheet carries every token and the dark theme, and is up to date with its
source; the chart palette export; the size budget of the stylesheet and script."""

import gzip
import itertools
import json
import math
import os
import re
import subprocess
from pathlib import Path

import pytest

from climpact_web.core import tokens

THEMES = tokens.theme_tokens()
STATIC = tokens.STATIC
COMPILED = STATIC / "css" / "climpact.css"
REPO = Path(__file__).resolve().parents[3]

TEXT = 4.5  # WCAG 2.1 AA, 1.4.3: normal-size text
NON_TEXT = 3.0  # WCAG 2.1 AA, 1.4.11: control borders, focus rings, icons, chart marks

BACKGROUNDS = ("page", "surface", "surface-sunken")
STATUS = ("success", "warning", "danger")
# The theme hues (#196): Heat, Cold, Rain, Drought, and "Also measured".
HUES = ("heat", "cold", "rain", "drought", "other")

# (foreground, background, minimum ratio): every pairing the components use.
PAIRS = (
    [(fg, bg, TEXT) for bg in BACKGROUNDS for fg in ("text", "text-muted", "ink")]
    + [(fg, bg, TEXT) for bg in BACKGROUNDS for fg in STATUS]
    + [(fg, bg, NON_TEXT) for bg in BACKGROUNDS for fg in ("border-strong", "focus", "brand")]
    + [("text", f"{k}-soft", TEXT) for k in STATUS + HUES]
    + [(k, f"{k}-soft", NON_TEXT) for k in STATUS]
    # Hues: text on a card (and their tile pill on the tint), marks on every background.
    + [(k, "surface", TEXT) for k in HUES]
    + [(k, f"{k}-soft", TEXT) for k in HUES]
    + [(k, bg, NON_TEXT) for k in HUES for bg in BACKGROUNDS]
    + [
        ("ink-hover", "surface", TEXT),  # link hover
        ("ink-contrast", "ink", TEXT),  # primary button, selected chip, skip link
        ("ink-contrast", "ink-hover", TEXT),
        ("ink", "selected", TEXT),  # a selected row's text and edge
        ("text-muted", "selected", TEXT),  # muted text in a selected row
        ("focus", "selected", NON_TEXT),
        ("brand-contrast", "brand", NON_TEXT),  # the logo's mark
        ("danger-contrast", "danger", TEXT),  # danger button
    ]
    # Links (#227): blue, underlined, on every background a link sits on, hover too.
    + [
        (fg, bg, TEXT)
        for fg in ("link", "link-hover")
        for bg in (*BACKGROUNDS, "selected", *(f"{k}-soft" for k in STATUS))
    ]
)

# The trend scale (#227): a cell's value is written in it, --color-surface on the strong
# steps and --color-text on the others.
TREND_TEXT = (
    [("color-surface", f"chart-{k}-2") for k in ("increase", "decrease")]
    + [("color-text", f"chart-{k}-1") for k in ("increase", "decrease")]
)  # fmt: skip


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("fg, bg", TREND_TEXT, ids=str)
def test_trend_scale_cells_keep_their_text_readable(theme, fg, bg):
    t = THEMES[theme]
    ratio = contrast(t[fg], t[bg])
    assert ratio >= TEXT, f"{theme}: {fg} on {bg} is {ratio:.2f}:1"


@pytest.mark.parametrize("theme", THEMES)
def test_trend_and_coverage_steps_differ_in_lightness(theme):
    """The strong trend step stands further from the surface than the weak one (darker in
    light, brighter in dark), and the coverage steps move away from the surface in order,
    so neither scale depends on hue alone; the last coverage step is a mark (3:1)."""
    t = THEMES[theme]
    away = lambda c: contrast(t[c], t["color-surface"])  # noqa: E731
    for k in ("increase", "decrease"):
        assert away(f"chart-{k}-2") > away(f"chart-{k}-1") + 2, (theme, k)
    coverage = [away(f"chart-coverage-{i}") for i in (1, 2, 3)]
    assert coverage == sorted(coverage) and coverage[2] >= NON_TEXT, (theme, coverage)
    lum = [relative_luminance(t[f"chart-increase-{i}"]) for i in (1, 2)]
    assert (lum[1] < lum[0]) if theme == "light" else (lum[1] > lum[0]), theme


@pytest.mark.parametrize("theme", THEMES)
def test_trend_scale_differs_in_colour_vision_deficiency(theme):
    """Increase and decrease steps sit side by side in the trend grid: every pair apart."""
    t = THEMES[theme]
    scale = [t[f"chart-{k}"] for k in tokens.TREND_SCALE]
    assert worst_cvd(scale, all_pairs(len(scale))) >= CVD_TARGET, theme


# Chart marks drawn on the chart surface that must stand out without a label.
CHART_MARKS = ("tmax", "tmin", "prcp", "trend", "flag", "axis")


def relative_luminance(hex_colour: str) -> float:
    value = hex_colour.lstrip("#")
    assert re.fullmatch(r"[0-9a-fA-F]{6}", value), hex_colour
    channels = [int(value[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a: str, b: str) -> float:
    high, low = sorted((relative_luminance(a), relative_luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def test_contrast_formula():
    assert contrast("#000000", "#ffffff") == pytest.approx(21)
    assert contrast("#777777", "#ffffff") == pytest.approx(4.48, abs=0.01)


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("fg, bg, minimum", PAIRS, ids=lambda v: str(v))
def test_colour_pairs_meet_wcag_aa(theme, fg, bg, minimum):
    t = THEMES[theme]
    ratio = contrast(t[f"color-{fg}"], t[f"color-{bg}"])
    assert ratio >= minimum, f"{theme}: {fg} on {bg} is {ratio:.2f}:1, needs {minimum}:1"


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("mark", CHART_MARKS)
def test_chart_marks_stand_out(theme, mark):
    t = THEMES[theme]
    ratio = contrast(t[f"chart-{mark}"], t["color-surface"])
    assert ratio >= NON_TEXT, f"{theme}: --chart-{mark} is {ratio:.2f}:1 on the surface"


# Colour vision (#75, #196): OKLab distance (x100) between colours under the Machado,
# Oliveira and Fernandes (2009) simulation of protanopia and deuteranopia, at full severity.
# The thresholds are the data-viz validator's: 8 between neighbours (6 is the floor when
# every mark also has a label), and 15 for normal vision.
CVD_TARGET, CVD_FLOOR, NORMAL_FLOOR = 8.0, 6.0, 15.0
MACHADO = {
    "protan": ((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216),
               (-0.003882, -0.048116, 1.051998)),
    "deutan": ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413),
               (-0.011820, 0.042940, 0.968881)),
}  # fmt: skip


def linear_rgb(hex_colour: str) -> tuple[float, float, float]:
    value = hex_colour.lstrip("#")
    channels = [int(value[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)


def oklab(rgb) -> tuple[float, float, float]:
    r, g, b = rgb
    lms = [
        (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3),
        (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3),
        (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3),
    ]
    l, m, s = lms  # noqa: E741
    return (
        0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
        1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
        0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s,
    )


def delta_e(a: str, b: str, kind: str | None = None) -> float:
    def seen(hex_colour):
        rgb = linear_rgb(hex_colour)
        if kind is None:
            return oklab(rgb)
        rows = MACHADO[kind]
        return oklab(
            [min(1.0, max(0.0, sum(m * c for m, c in zip(row, rgb, strict=True)))) for row in rows]
        )

    return 100 * math.dist(seen(a), seen(b))


def worst_cvd(colours: list[str], pairs) -> float:
    return min(delta_e(colours[i], colours[j], k) for i, j in pairs for k in MACHADO)


def all_pairs(n: int):
    return list(itertools.combinations(range(n), 2))


def test_delta_e_formula():
    assert delta_e("#000000", "#ffffff") == pytest.approx(100, abs=0.1)
    # Red and green, far apart for normal vision, close under deuteranopia.
    assert delta_e("#e34948", "#1baf7a") > 25 > delta_e("#e34948", "#1baf7a", "deutan")


@pytest.mark.parametrize("theme", THEMES)
def test_theme_hues_differ_in_colour_vision_deficiency(theme):
    """Heat, Cold, Rain, Drought and "Also measured" can sit side by side (tiles, chips,
    the catalogue's dots), so every pair is compared, and each must clear the target."""
    hues = [THEMES[theme][f"color-{k}"] for k in HUES]
    pairs = all_pairs(len(hues))
    assert worst_cvd(hues, pairs) >= CVD_TARGET, theme
    assert min(delta_e(hues[i], hues[j]) for i, j in pairs) >= NORMAL_FLOOR, theme


@pytest.mark.parametrize("theme", THEMES)
def test_chart_palette_differs_in_colour_vision_deficiency(theme):
    """The categorical slots, neighbour by neighbour (they are assigned in order), and the
    variable roles as a set; the roles always have a legend, so they need the floor."""
    t = THEMES[theme]
    categorical = [t[f"chart-{i}"] for i in range(1, 9)]
    neighbours = [(i, i + 1) for i in range(len(categorical) - 1)]
    assert worst_cvd(categorical, neighbours) >= CVD_TARGET, theme
    assert min(delta_e(categorical[i], categorical[j]) for i, j in neighbours) >= NORMAL_FLOOR
    roles = [t[f"chart-{k}"] for k in ("tmax", "tmin", "prcp")]
    assert worst_cvd(roles, all_pairs(3)) >= CVD_FLOOR, theme


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("kind", tokens.MAP_KINDS)
def test_map_scales_stand_apart(theme, kind):
    """The gridded map's scales (#295), checked as the variable roles are: every bin
    apart from the sunken surface (a cell with no value) and from its neighbours under
    protanopia and deuteranopia (the legend labels each bin, so the neighbours need the
    floor); the count scales move away from the sunken surface in lightness, in order."""
    t = THEMES[theme]
    scale = [t[f"map-seq-{kind}-{i}"] for i in range(1, 9)]
    sunken = t["color-surface-sunken"]
    assert worst_cvd([sunken, *scale], [(0, i) for i in range(1, 9)]) >= CVD_TARGET
    assert worst_cvd(scale, [(i, i + 1) for i in range(7)]) >= CVD_FLOOR
    if kind != "temp":  # temperature runs from blue through pale yellow to red
        away = [contrast(c, sunken) for c in scale]
        assert away == sorted(away), away


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("family", tokens.MAP_DIVERGING)
def test_map_diverging_scales_stand_apart(theme, family):
    """The map's diverging scales (#296), as the sequential ones: every bin apart from the
    sunken surface and from its neighbours (across zero too) under protanopia and
    deuteranopia; each half moves away from the sunken surface in lightness from zero
    out, so the size of a change does not hang on hue; and the Trend view's dot (the text
    colour or the surface's, whichever stands out more) is a mark on every bin (3:1)."""
    t = THEMES[theme]
    scale = [t[f"map-div-{family}-{i}"] for i in range(1, 9)]
    sunken = t["color-surface-sunken"]
    assert worst_cvd([sunken, *scale], [(0, i) for i in range(1, 9)]) >= CVD_TARGET
    assert worst_cvd(scale, [(i, i + 1) for i in range(7)]) >= CVD_FLOOR
    away = [contrast(c, sunken) for c in scale]
    assert away[:4] == sorted(away[:4], reverse=True) and away[4:] == sorted(away[4:]), away
    for c in scale:
        dot = max(contrast(c, t["color-text"]), contrast(c, t["color-surface"]))
        assert dot >= NON_TEXT, (c, dot)


def test_dark_theme_only_overrides_known_tokens():
    light = tokens.read_tokens(tokens.LIGHT_CSS)
    dark = tokens.read_tokens(tokens.DARK_CSS)
    assert set(dark) <= set(light), set(dark) - set(light)
    # Every colour changes in the dark theme (a forgotten one would be a light colour on dark)
    colours = {name for name in light if name.startswith(("color-", "chart-"))}
    assert colours <= set(dark), colours - set(dark)


def test_chart_palette_json_matches_the_css():
    on_disk = json.loads(tokens.CHART_PALETTE_JSON.read_text())
    assert on_disk == tokens.chart_palette(), (
        "chart-palette.json is out of date: run uv run python -m climpact_web.core.tokens"
    )
    for theme in ("light", "dark"):
        assert len(on_disk[theme]["categorical"]) == 8
        assert sorted(on_disk[theme]["map_sequential"]) == sorted(tokens.MAP_KINDS)
        assert all(len(s) == 8 for s in on_disk[theme]["map_sequential"].values())
        assert sorted(on_disk[theme]["map_diverging"]) == sorted(tokens.MAP_DIVERGING)
        assert all(len(s) == 8 for s in on_disk[theme]["map_diverging"].values())
        assert len(on_disk[theme]["diverging"]) == 7
        assert len(on_disk[theme]["trend_scale"]) == 4
        assert len(on_disk[theme]["coverage"]) == 3


def source_files() -> list[Path]:
    return sorted(tokens.TAILWIND.rglob("*.css"))


def test_no_raw_colours_outside_tokens():
    """Components use tokens: hex colours appear only in the two token blocks."""
    for path in source_files():
        css = re.sub(r"/\*.*?\*/", "", path.read_text(), flags=re.S)
        if path in tokens.BLOCKS:  # drop the token block itself
            css = re.sub(tokens.BLOCKS[path] + r".*?\}", "", css, count=1, flags=re.S)
        assert not re.findall(r"#[0-9a-fA-F]{3,8}\b", css), path.name


def test_theme_scales():
    """The type scale, spacing step, radii and widths the components were designed with
    (#71): Tailwind's utilities are generated from these (text-sm, p-4, rounded-md)."""
    light = THEMES["light"]
    assert light["spacing"] == "0.25rem"  # p-1 = 0.25rem ... p-16 = 4rem
    assert [light[f"text-{k}"] for k in ("xs", "sm", "base", "md", "lg", "xl", "2xl")] == [
        "0.8125rem", "0.875rem", "1rem", "1.125rem", "1.25rem", "1.5rem", "2rem",
    ]  # fmt: skip
    assert [light[f"radius-{k}"] for k in ("sm", "md", "lg", "full")] == [
        "4px", "8px", "12px", "999px",
    ]  # fmt: skip
    assert light["container-content"] == "72rem" and light["container-prose"] == "42rem"
    assert light["font-weight-bold"] == "650" and light["leading-normal"] == "1.6"


def test_compiled_css_has_every_token_and_the_dark_theme():
    css = COMPILED.read_text()
    names = lambda block: set(re.findall(r"--([\w-]+):", block))  # noqa: E731
    theme = re.search(r":root,:host\{(.*?)\}", css).group(1)
    assert names(theme) == set(THEMES["light"])
    # The dark tokens apply with the OS preference unless the toggle chose light, and
    # whenever the toggle chose dark (ui.js sets data-theme on <html>).
    dark = set(tokens.read_tokens(tokens.DARK_CSS))
    preferred = re.search(
        r"@media \(prefers-color-scheme:dark\)\{:root:not\(\[data-theme=light\]\)\{(.*?)\}", css
    )
    chosen = re.search(r":root\[data-theme=dark\]\{(.*?)\}", css)
    assert preferred and names(preferred.group(1)) == dark
    assert chosen and names(chosen.group(1)) == dark


def tailwind() -> str | None:
    found = os.environ.get("TAILWIND_BIN") or str(REPO / "bin" / "tailwindcss")
    return found if Path(found).is_file() else None


def test_compiled_css_is_up_to_date(tmp_path):
    """static/climpact_web/css/climpact.css is what the Tailwind source builds to (#118):
    rebuild it with scripts/build-css.sh after changing a template's classes or the source.
    Needs the pinned CLI (scripts/fetch-tailwind.sh); CI sets CLIMPACT_REQUIRE_TAILWIND."""
    binary = tailwind()
    if binary is None:
        if os.environ.get("CLIMPACT_REQUIRE_TAILWIND"):
            raise AssertionError("no Tailwind CLI: run scripts/fetch-tailwind.sh")
        pytest.skip("no Tailwind CLI in bin/ (scripts/fetch-tailwind.sh)")
    out = tmp_path / "climpact.css"
    subprocess.run(
        [binary, "--input", "climpact.css", "--output", str(out), "--minify"],
        cwd=tokens.TAILWIND, check=True, capture_output=True,
    )  # fmt: skip
    assert out.read_text() == COMPILED.read_text(), (
        "css/climpact.css is out of date: run scripts/build-css.sh"
    )


def test_the_header_hides_its_button_on_phones():
    """ "Upload your data" is a link of the Menu below 600px (#475). The rule that hides the
    button needs two classes, as `.button`, later in the stylesheet, sets its display (#484)."""
    css = COMPILED.read_text()
    phone = css.split("(width<=37.5rem)" if "(width<=37.5rem)" in css else "width:37.5rem)")
    assert any(".site-header .site-header__start{display:none}" in part for part in phone[1:])


# Size budget (#71 aims for a small stylesheet; the page budgets are #82's). One compiled
# stylesheet for every page since #118, replacing main.css, theme-dark.css and the page
# stylesheets.
# bytes, minified (168,000 before a gridded run's stages, #294;
# 142,000 before the gridded map and its eight-bin scales, #295;
# 140,000 before a gridded run's pages, #289; 131,000 before the landing
# page and Workspaces, #242; 124,000 before
# the trend grid, #238; 123,000 before the workspace
# Files, #239; 122,000 before the
# workspace overview, #234; 114,000 before Add
# stations, #233; 110,000 before Quality's check
# detail wide, #264; 104,000 before the
# index page, #237; 98,000 before the Indices table
# and detail pane, #236; 95,500 before
# Quality as a worklist with the verdict and coverage strips, #235; 95,000 before
# Quality's verdict in its tab, #222; 91,000 before the colour tokens, app shell, context
# bar and data table, #227; 86,000 before the phone layout, #203; 83,000 before Quality
# as list and detail, #202; 81,000 before the New station page, #201; 77,000 before the
# Inputs panel and its sheets, #198; 74,000 before the section header, one surface level
# and the workspace header, #197; 71,000 before the colour roles and theme hues, #196;
# 154,000 before the gridded map and its eight-bin scales, #295; 142,000 before the
# gridded set-up page and its summary panel, #293; 170,000 before the help frame, #325;
# 176,000 before the gridded map's diverging scales, #296; 180,000 before the help's
# Reference pages, #319; 186,000 before Quality's possible breaks, #365; 190,000 before
# break detection's settings and the framed settings list, #367; 194,000 before the
# columns page of files in other formats, #396; 204,000 before Find a station, #399)
CSS_BUDGET = 214_000
# gzipped: 32,750 before #399 (Find a station),
# 31,250 before #396 (the columns page of files in other formats),
# 30,500 before #367 (break detection's settings), 29,500 before #365 (Quality's
# possible breaks), 28,500 before #296 (the
# map's diverging scales), 27,500 before #325 (the help
# frame), 27,250 before #294 (a gridded run's stages), 25 KB before #295 (the gridded
# map), 23.5 KB before #293 (the gridded set-up
# page), 23.25 KB before #291 (the set-up page's Files table), 22 KB before #242,
# 20.25 KB before #238, 19.25 KB before #233, 18.3 KB before #264, 18 KB before
# #237, 17.5 KB before #236, 17 KB before #235, 16.25 KB before #227, 15.5 KB before #203, 15 KB
# before #202, 14.75 KB before #201, 14 KB before #198, 13.5 KB before #197, 13 KB before
# #196
CSS_GZIP_BUDGET = 34_250
JS_BUDGET = 14_500  # ui.js, uncompressed (12 KB before #83, 14 KB before #174)


def test_css_size_budget():
    css = COMPILED.read_bytes()
    assert len(css) <= CSS_BUDGET, len(css)
    size = len(gzip.compress(css, 9))
    assert size <= CSS_GZIP_BUDGET, size


def test_js_size_budget():
    assert len((STATIC / "js" / "ui.js").read_bytes()) <= JS_BUDGET
