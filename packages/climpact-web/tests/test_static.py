"""The static files ship inside the package; the vendored htmx is the recorded file."""

import hashlib
import re
from pathlib import Path

import pytest

import climpact_web

STATIC = Path(climpact_web.__file__).parent / "core" / "static" / "climpact_web"


def test_static_files_in_package():
    for name in (
        "css/climpact.css",
        "js/ui.js",
        "css/home.css",
        "js/home.js",
        "landing/map-light.avif",
        "landing/map-dark.avif",
        "icons/icons.svg",
        "icons/favicon.svg",
        "chart-palette.json",
        "vendor/htmx/htmx.min.js",
        "js/charts.js",
        "vendor/uplot/uPlot.iife.min.js",
        "vendor/uplot/uPlot.min.css",
    ):
        assert (STATIC / name).is_file(), name


def test_vendored_htmx_matches_readme():
    readme = (STATIC / "vendor" / "htmx" / "README.md").read_text()
    recorded = re.search(r"SHA-256: `([0-9a-f]{64})`", readme).group(1)
    actual = hashlib.sha256((STATIC / "vendor" / "htmx" / "htmx.min.js").read_bytes())
    assert actual.hexdigest() == recorded


TAILWIND = STATIC.parents[1] / "tailwind"
TEMPLATES = sorted(Path(climpact_web.__file__).parent.rglob("templates/**/*.html"))


@pytest.mark.parametrize("path", sorted(TAILWIND.rglob("*.css")), ids=lambda p: p.name)
def test_css_uses_logical_properties(path):
    """Right-to-left languages: no physical left/right/top/bottom in the stylesheet source."""
    css = path.read_text()
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    css = re.sub(r"@media[^{]*", "", css)  # media queries on the viewport width are fine
    physical = r"(margin|padding|border)-(left|right|top|bottom)|\b(left|right|top|bottom)\s*:"
    assert not re.search(physical, css)
    sizes = r"(?<![\w-])(min-|max-)?(width|height)\s*:"  # inline-size, block-size instead
    assert not re.search(sizes, css)


# Tailwind utilities on the inline axis that do not flip in right-to-left pages; use
# ps-/pe-, ms-/me-, start-/end-, text-start/end, rounded-s/e, border-s/e instead.
PHYSICAL_UTILITIES = re.compile(
    r"(?<![\w-])(?:[a-z-]+:)*-?(?:pl|pr|ml|mr|left|right|rounded-[lr]|rounded-[tb][lr]"
    r"|border-[lr]|scroll-m[lr]|scroll-p[lr])-[\w.()\[\]/-]+|text-(?:left|right)\b"
)


@pytest.mark.parametrize("path", TEMPLATES, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_templates_use_logical_utilities(path):
    classes = " ".join(re.findall(r'class="([^"]*)"', path.read_text()))
    assert not PHYSICAL_UTILITIES.findall(classes)


def test_scripts_have_no_dependencies():
    """ui.js is a plain script: no imports, no network requests."""
    js = (STATIC / "js" / "ui.js").read_text()
    assert not re.search(r"\bimport\b|\brequire\(|fetch\(|XMLHttpRequest|https?://", js)


def test_the_landing_script_asks_only_this_site():
    """home.js (#475) asks the app for what is typed, by the address the page gives it, and
    nothing else: no imports and no other site."""
    js = (STATIC / "js" / "home.js").read_text()
    assert not re.search(r"\bimport\b|\brequire\(|XMLHttpRequest|https?://", js)
    assert "data-suggest" in js or "dataset.suggest" in js


@pytest.mark.parametrize("name", ["home.css", "explore.css"])
def test_hand_written_stylesheets_use_logical_properties(name):
    """The stylesheets written by hand follow the rule of the Tailwind sources: nothing
    physical on the inline axis, so a right-to-left page mirrors."""
    css = re.sub(r"/\*.*?\*/", "", (STATIC / "css" / name).read_text(), flags=re.S)
    css = css.replace("left: 50%", "")  # with translate(-50%): the centre, either way
    assert not re.search(r"(margin|padding|border)-(left|right)\b|(?<![\w-])(left|right)\s*:", css)


# Class names in the templates that no stylesheet rule needs: hooks for scripts and tests,
# and words a template puts after a modifier prefix (alert--{{ kind }} and the like).
HOOK_CLASSES = {
    "batch-progress", "download-group", "download-link", "empty-filter",
    "gridded-checks__problems", "help-page",
    "job-files", "job-page", "job-progress", "numeric", "param", "qc-charts", "qc-check",
    "qc-page", "results-actions",
    "sector-settings__summary", "tabs", "tabs__panel-heading", "trend-summary",
    "alert--info", "invalid", "ready", "success", "warning",
}  # fmt: skip


def test_every_template_class_is_styled():
    """Each class a template names is in the compiled stylesheet (#118): a utility Tailwind
    generated, or a component; so a mistyped or unscanned utility fails here rather than
    leaving an element unstyled. Rebuild with scripts/build-css.sh after adding classes."""
    css = (STATIC / "css" / "climpact.css").read_text()
    css += (STATIC / "css" / "explore.css").read_text()  # Explore's own stylesheet (#469)
    css += (STATIC / "css" / "home.css").read_text()  # and the landing page's (#475)
    styled = {re.sub(r"\\(.)", r"\1", m) for m in re.findall(r"\.((?:\\.|[\w-])+)", css)}
    unstyled = set()
    for path in TEMPLATES:
        for value in re.findall(r'class="([^"]*)"', path.read_text()):
            value = re.sub(r"\{%.*?%\}|\{\{.*?\}\}", " ", value)  # template tags: dynamic
            unstyled |= {
                f"{path.name}: {name}"
                for name in value.split()
                # a name ending in - or -- is completed by a template variable (swatch-…)
                if name not in styled and name not in HOOK_CLASSES and not name.endswith("-")
            }
    assert not unstyled, sorted(unstyled)
