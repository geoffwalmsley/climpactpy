"""A second language (#385, docs/translating.md): the language switcher, the help's
addresses and what search engines are told, number formats, files that stay in English, and
the catalogues' completeness report. The test language ``en-xa`` is made from the English
messages into a temporary folder."""

import ast
import gettext as gnu_gettext
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.urls import reverse
from django.utils import translation
from test_indices_results import finished_analysis
from test_qc_review import run_next, start
from test_workspace_files import long_batch

import climpact_web
from climpact_web.core import catalogues, numbers
from climpact_web.core.catalogues import Entry
from climpact_web.core.management.commands.pseudolanguage import pseudo
from climpact_web.help import guides, indices, reference
from climpact_web.jobs.models import Status
from climpact_web.settings import languages
from climpact_web.stations import methods, workspace_files

PACKAGE = Path(climpact_web.__file__).parent
TEST = "en-xa"


@pytest.fixture(scope="module")
def pseudo_locale(tmp_path_factory):
    folder = tmp_path_factory.mktemp("locale")
    call_command("pseudolanguage", out=folder, verbosity=0)
    return folder


@pytest.fixture
def preview(settings, pseudo_locale, tmp_path):
    """The app with Spanish (Django's own formats, no translation yet) and the test language
    in preview."""
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.RUNS_DIR = tmp_path / "media" / "runs"
    settings.LANGUAGES = languages([TEST, "es"])
    settings.LOCALE_PATHS = [pseudo_locale]
    return settings


@pytest.fixture
def spanish(preview, monkeypatch, tmp_path):
    """Spanish as a released language on the hosted site, with one guide translated."""
    folder = tmp_path / "guides"
    (folder / "es").mkdir(parents=True)
    (folder / "en").symlink_to(guides.GUIDES_DIR / "en")
    english = (guides.GUIDES_DIR / "en" / "trends.md").read_text()
    (folder / "es" / "trends.md").write_text(
        re.sub(r"^title: .*$", "title: Tendencias", english, flags=re.M)
    )
    monkeypatch.setattr(guides, "GUIDES_DIR", folder)
    preview.LANGUAGES = preview.RELEASED_LANGUAGES = languages(["es"])
    preview.IS_HOSTED = True
    clear = [f for f in vars(guides).values() if hasattr(f, "cache_clear")]
    for f in clear:
        f.cache_clear()
    yield preview
    for f in clear:
        f.cache_clear()


def page(client, url, language="en", **kwargs):
    return client.get(url, HTTP_ACCEPT_LANGUAGE=language, **kwargs).content.decode()


# ---- the switcher and the address --------------------------------------------------------


@pytest.mark.django_db
def test_the_switcher_changes_the_language_and_stays_on_the_page(client, preview):
    html = page(client, "/add/")
    forms = re.findall(r'<form class="language-switcher".*?</form>', html, re.S)
    assert len(forms) == 2  # the header, and the phones' menu
    assert '<option value="es" lang="es">Español</option>' in forms[0]
    assert '<option value="en" lang="en" selected>English</option>' in forms[0]
    ids = re.findall(r'<select id="([^"]+)"', html)
    assert len(set(ids)) == len(ids)
    response = client.post(reverse("set_language"), {"language": TEST, "next": "/add/"})
    assert response["Location"] == "/add/"
    html = client.get("/add/").content.decode()  # the cookie, not the browser's language
    assert f'<html lang="{TEST}"' in html and pseudo("Language") in html


@pytest.mark.django_db
def test_the_helps_language_is_the_one_in_its_address(client, preview):
    """Whatever the browser asks for, so that a link shows everybody the same page."""
    assert '<html lang="en"' in page(client, "/help/trends/", "es")
    html = page(client, "/es/help/trends/", "en")
    assert '<html lang="es"' in html and 'href="/es/help/indices/"' in html
    # Every other page has one address, in the reader's language.
    assert '<html lang="es"' in page(client, "/add/", "es")
    assert client.get("/es/add/").status_code == 404
    assert client.get("/fr/help/").status_code == 404  # not one of the languages
    # Changing the language on a help page goes to its address in that language.
    response = client.post(reverse("set_language"), {"language": "es", "next": "/help/trends/"})
    assert response["Location"] == "/es/help/trends/"


def test_an_unknown_preview_language_is_an_error():
    assert languages([]) == [("en", "English")]
    assert languages(["pt-BR", "en"]) == [("en", "English"), ("pt-br", "Brazilian Portuguese")]
    with pytest.raises(ImproperlyConfigured, match="unknown language 'spanish'"):
        languages(["spanish"])


# ---- search engines ----------------------------------------------------------------------


def head_links(html: str) -> dict[str, str]:
    links = re.findall(r'<link rel="alternate" hreflang="([^"]+)" href="([^"]+)">', html)
    return dict(links)


@pytest.mark.django_db
def test_a_translated_help_page_names_its_translations(client, spanish):
    html = page(client, "/es/help/trends/")
    assert "<title>Tendencias" in html
    assert head_links(html) == {
        "en": "http://testserver/help/trends/",
        "es": "http://testserver/es/help/trends/",
        "x-default": "http://testserver/help/trends/",
    }
    assert '<link rel="canonical" href="http://testserver/es/help/trends/">' in html
    assert head_links(page(client, "/help/trends/")) == head_links(html)


@pytest.mark.django_db
def test_a_guide_in_english_at_a_translated_address_points_to_the_english_page(client, spanish):
    html = page(client, "/es/help/quality-control/")
    assert head_links(html) == {}
    assert '<link rel="canonical" href="http://testserver/help/quality-control/">' in html
    assert head_links(page(client, "/help/quality-control/")) == {}


@pytest.mark.django_db
def test_the_sitemap_and_robots_know_the_released_languages(client, spanish):
    root = ET.fromstring(client.get("/sitemap.xml").content)
    space = {
        "s": "http://www.sitemaps.org/schemas/sitemap/0.9",
        "x": "http://www.w3.org/1999/xhtml",
    }
    links = {
        url.findtext("s:loc", namespaces=space): {
            a.get("hreflang") for a in url.findall("x:link", space)
        }
        for url in root.findall("s:url", space)
    }
    both = {"en", "es", "x-default"}
    assert links["http://testserver/help/trends/"] == both
    assert links["http://testserver/es/help/trends/"] == both
    assert links["http://testserver/es/help/indices/txx/"] == both  # made from the catalogue
    assert links["http://testserver/help/quality-control/"] == set()
    assert "http://testserver/es/help/quality-control/" not in links
    assert "Disallow: /es/help/search/" in client.get("/robots.txt").content.decode()


@pytest.mark.django_db
def test_a_language_in_preview_is_not_for_search_engines(client, preview):
    preview.IS_HOSTED = True
    html = page(client, "/es/help/trends/")
    assert '<meta name="robots" content="noindex' in html and head_links(html) == {}
    assert head_links(page(client, "/help/trends/")) == {}
    assert "/es/" not in client.get("/sitemap.xml").content.decode()


@pytest.mark.django_db
def test_an_index_page_marks_its_english_notes(client, preview):
    assert '<div class="lead"><p lang="en">' in page(client, "/es/help/indices/tx90p/")
    assert '<div class="lead"><p>' in page(client, "/help/indices/tx90p/")


# ---- numbers and index texts -------------------------------------------------------------


def test_numbers_and_units_follow_the_language(preview):
    with translation.override("es"):
        assert numbers.fixed(-0.22, 2) == "−0,22"
        assert numbers.file_value(45.8) == "45,8" and numbers.as_written("-0.35") == "−0,35"
        assert numbers.parse("−45,8") == -45.8 and numbers.parse("45.8") == 45.8
    with translation.override(TEST):
        assert numbers.unit_label("days") == pseudo("days")
        assert numbers.unit_label("degrees_C") == "°C"
        # The rules look at the core's unit, not at its translation.
        assert numbers.slope_decimals("degree-days") == 1
        assert numbers.unit_key("days") == numbers.trend_unit_key("days") == "days"
        assert numbers.trend_unit_key("%") == "pp"


@pytest.mark.parametrize(
    ("text", "message", "values"),
    [
        ("Annual sum of TM - 7.5", "Annual sum of TM - %(n)s", {"n": "7.5"}),
        ("Maximum annual 3-day precipitation total",
         "Maximum annual %(n)s-day precipitation total", {"n": "3"}),
        ("Number of days where TX > 40", "Number of days where %(what)s", {"what": "TX > 40"}),
        ("Annual warmest daily TX", "Annual warmest daily TX", {}),
    ],
)  # fmt: skip
def test_a_definition_with_a_setting_is_translated(preview, text, message, values):
    with translation.override(TEST):
        found = indices.translated(text)
    assert found == (pseudo(message) % values if values else pseudo(message))
    assert indices.translated(text) == text


def test_every_text_of_the_core_is_a_message():
    """``index_messages.py`` is what ``python -m climpact_web.help.indices`` writes."""
    source = (PACKAGE / "help" / "index_messages.py").read_text()
    found = {
        node.args[0].value
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "gettext_noop"
    }
    assert found == {*indices.core_texts(), *indices.PARAMETER_DEFINITIONS}


# ---- pages and files ---------------------------------------------------------------------

# Attributes that are numbers to the browser or to a script: a decimal comma breaks them.
GEOMETRY = re.compile(
    r"\s(?:x|y|x1|x2|y1|y2|cx|cy|r|rx|ry|d|points|width|height|viewBox|transform|step|min|max|"
    r"data-(?:x|y|min|max|ring-x|ring-y|value))=\"([^\"]*)\""
)
COMMA = re.compile(r"\d,\d")


def geometry(html: str) -> list[str]:
    return GEOMETRY.findall(html)


@pytest.mark.django_db
def test_charts_and_files_do_not_change_with_the_language(client, preview):
    analysis, _job = finished_analysis(client)
    names = ["indices", "indices/txx", "indices/txx?step=month", "quality", "downloads"]
    for name in names:
        url = f"{analysis.url()}{name}"
        english, foreign = page(client, url), page(client, url, "es")
        assert '<html lang="es"' in foreign
        assert geometry(foreign) == geometry(english), name
    assert "45,8" in page(client, f"{analysis.url()}indices/txx", "es")
    url = f"{analysis.url()}series.csv"
    assert page(client, url, "es") == page(client, url, "en")


@pytest.mark.django_db
def test_the_quality_page_and_its_csv(client, preview):
    analysis = start(client)
    assert run_next().status == Status.SUCCEEDED
    url = f"{analysis.url()}quality"
    english, foreign = page(client, url), page(client, url, "es")
    assert geometry(foreign) == geometry(english)
    flagged = f"{analysis.url()}quality/flagged.csv"
    assert page(client, flagged, "es") == page(client, flagged, TEST) == page(client, flagged)
    assert not COMMA.search(page(client, flagged, "es").split("\n")[1].split('"')[0])


@pytest.mark.django_db
def test_the_workspaces_files_are_in_english_for_everybody(client, preview):
    space = long_batch(client, "a", "b").workspace
    client.get(f"/w/{space.pk}/files/")  # shows the finished run
    items = workspace_files.entries(space, space.owner)
    made = {}
    for language in ("en", "es", TEST):
        with translation.override(language):
            built = workspace_files.build(space, items)
            assert translation.get_language() == language
            record = dict(built.provenance)
            made[language] = (
                built.folder.name,  # one set of files, not one a language
                record,
                workspace_files.trends_csv(items),
                workspace_files.indices_csv(items),
            )
            assert ("[" in "".join(methods.paragraphs(record))) is (language == TEST)
    assert made["en"] == made["es"] == made[TEST]
    assert made["en"][1]["index_settings"] in ("ET-SCI defaults", "1 setting not the default")


# ---- the catalogues ----------------------------------------------------------------------


def test_every_message_can_be_extracted():
    """``makemessages`` finds ``_``, ``gettext`` and its variants by name: text marked with
    another name (``_lazy``) would never reach the translators."""
    known = {"_", "gettext_lazy", "ngettext", "ngettext_lazy", "pgettext", "gettext"}
    wrong = []
    for path in PACKAGE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and node.module == "django.utils.translation":
                wrong += [
                    f"{path.relative_to(PACKAGE)}: {alias.name} as {alias.asname}"
                    for alias in node.names
                    if alias.asname and alias.asname not in known
                ]
    assert wrong == []


def test_the_po_reader_and_the_mo_writer(tmp_path):
    po = r"""
msgid ""
msgstr ""
"Content-Type: text/plain; charset=UTF-8\n"
"Plural-Forms: nplurals=2; plural=n != 1;\n"

#: stations/views.py:10 gridded/views.py:20
msgid "Save"
msgstr "Guardar"

#: gridded/views.py:21
#, fuzzy
msgid "Map"
msgstr "Mapa"

#: gridded/views.py:22
msgctxt "latitude"
msgid "%(n)s cell"
msgid_plural "%(n)s "
"cells"
msgstr[0] "%(n)s celda"
msgstr[1] "%(n)s celdas"

#~ msgid "Old"
#~ msgstr "Viejo"
"""
    header, entries = catalogues.read_po(po)
    save, map_, cells = entries.values()
    assert list(entries)[2] == ("latitude", "%(n)s cell", "%(n)s cells") and len(entries) == 3
    assert (save.translated, map_.translated, cells.translated) == (True, False, True)
    assert (save.first, map_.first) == (True, False)  # the gridded pages come later
    path = tmp_path / "django.mo"
    catalogues.write_mo(path, header, entries)
    with path.open("rb") as f:
        found = gnu_gettext.GNUTranslations(f)
    assert found.gettext("Save") == "Guardar" and found.gettext("Map") == "Map"
    assert found.npgettext("latitude", "%(n)s cell", "%(n)s cells", 2) == "%(n)s celdas"


@pytest.mark.parametrize(
    ("key", "texts", "wrong"),
    [
        ((None, "Delete %(name)s", None), ["Borrar %(name)s"], False),
        ((None, "Delete %(name)s", None), ["Borrar %(nombre)s"], True),
        ((None, "Delete %(name)s", None), ["Borrar"], True),
        ((None, "50%% of %(n)s", None), ["la mitad de %(n)s"], False),
        ((None, "%(n)s day", "%(n)s days"), ["un día", "%(n)s días"], False),
        ((None, "Line {n}", None), ["Línea {m}"], True),
        ((None, "Delete %(name)s", None), [""], False),  # not translated yet
    ],
)
def test_a_lost_placeholder_is_a_problem(key, texts, wrong):
    assert bool(catalogues._placeholder_problems({key: Entry(key, texts)})) is wrong


@pytest.fixture
def translated(monkeypatch, tmp_path):
    """A copy of the English catalogue and guides, with a start of a Spanish translation."""
    locale, folder = tmp_path / "locale", tmp_path / "guides"
    (locale / "en").mkdir(parents=True)
    (locale / "en" / "LC_MESSAGES").symlink_to(catalogues.LOCALE / "en" / "LC_MESSAGES")
    (folder / "es").mkdir(parents=True)
    (folder / "en").symlink_to(catalogues.GUIDES / "en")
    monkeypatch.setattr(catalogues, "LOCALE", locale)
    monkeypatch.setattr(catalogues, "GUIDES", folder)
    messages = locale / "es" / "LC_MESSAGES"
    messages.mkdir(parents=True)
    (messages / "django.po").write_text(
        'msgid ""\nmsgstr ""\n\nmsgid "Language"\nmsgstr "Idioma"\n'
    )
    header, entries = catalogues.read_po((messages / "django.po").read_text())
    catalogues.write_mo(messages / "django.mo", header, entries)
    source = catalogues.source_of("trends")
    (folder / "es" / "trends.md").write_text(f"---\ntitle: Tendencias\nsource: {source}\n---\n")
    return tmp_path


def report(capsys) -> tuple[str, int]:
    code = 0
    try:
        call_command("translationstatus")
    except SystemExit as exc:
        code = exc.code
    return capsys.readouterr().out, code


def test_the_report_counts_what_is_translated_and_does_not_fail(translated, capsys):
    text, code = report(capsys)
    assert code == 0 and "To fix" not in text
    row = next(line for line in text.splitlines() if line.startswith("| es"))
    first = sum(e.first for e in catalogues.english().values())
    assert f"| 1 of {first:,} (0%) | 1 of {len(catalogues.FIRST_GUIDES)} (16%) |" in row
    assert row.endswith("| none |")


def test_the_report_names_guides_to_update_and_mistakes(translated, capsys):
    guide = translated / "guides" / "es" / "trends.md"
    guide.write_text("---\ntitle: Tendencias\nsource: 0123456789ab\n---\n")
    text, code = report(capsys)
    assert code == 0 and "| trends |" in text  # out of date: to do, not a mistake
    guide.write_text("---\ntitle: Tendencias\n---\n")
    po = translated / "locale" / "es" / "LC_MESSAGES" / "django.po"
    po.write_text(po.read_text().replace("Idioma", "Lengua"))
    text, code = report(capsys)
    assert code == 1
    assert "- es: guide trends: no 'source:' line" in text
    assert "- es: django.mo is older than django.po: run compilemessages" in text


def test_the_committed_translations_have_no_mistakes(capsys):
    text, code = report(capsys)
    assert code == 0, text


def test_the_first_guides_exist():
    assert set(catalogues.FIRST_GUIDES) <= set(catalogues.guide_slugs())


def test_the_test_language_keeps_placeholders_and_markup():
    out = pseudo('Delete <strong class="x">%(name)s</strong> &amp; its {n} files\n')
    for kept in ('<strong class="x">', "%(name)s", "</strong>", "&amp;", "{n}"):
        assert kept in out
    assert out.startswith("[Ð") and out.endswith("]\n") and "Delete" not in out


def test_the_notes_language():
    assert reference._notes_language("es") == "en"
