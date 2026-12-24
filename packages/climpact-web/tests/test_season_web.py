"""A season of the user's own (#408), as a workspace's setting: on every screen that shows
an index or a trend, in the files, the saved workspace and the methods text. The values are
the core's (``climpact/tests/test_seasons.py``)."""

import dataclasses
import html
import io
import json
import math
import re
import zipfile
from types import SimpleNamespace

import numpy as np
import pytest
from django.urls import reverse
from test_batch import created, media, metadata, station  # noqa: F401
from test_index_page import card
from test_indices_results import defaults
from test_workspace_added import add_one, run_all
from test_workspace_file import open_file, saved, with_manifest
from test_workspace_files import get, long_batch, rows

from climpact.config import Season
from climpact.plots import IndexPlot
from climpact_web.core import seasons
from climpact_web.jobs.models import Job
from climpact_web.stations import (
    index_page,
    methods,
    overlay,
    results,
    trend_grid,
    workspace,
    workspace_files,
)
from climpact_web.stations.forms_indices import IndexParamsForm
from climpact_web.stations.models import Workspace

NDJFM = Season(11, 3)
NOV_MAR = {"season_enabled": "on", "season_first": "11", "season_last": "3"}


def form_of(**season) -> IndexParamsForm:
    return IndexParamsForm({k: v for k, v in defaults().items() if v} | season)


def choose(client, space, **season):
    """Send the workspace's index settings with a season (or none), without a custom index, as
    a batch starts."""
    data = {k: v for k, v in defaults().items() if v and k != "custom_enabled"} | season
    return client.post(f"/w/{space.pk}/settings/settings", data)


def seasonal_batch(client, *names, **more):
    """Stations of 12 years calculated with November to March: 11 whole seasons, the first
    and the last cut by the ends of the record."""
    space = long_batch(client, *names).workspace
    assert choose(client, space, **NOV_MAR, **more).status_code == 302
    run_all()
    space.refresh_from_db()
    return space


def text_of(client, url: str) -> str:
    response = client.get(url)
    assert response.status_code == 200, url
    return response.content.decode()


# ---- names and rules, without a run ------------------------------------------------------


def test_the_codes_are_the_cores_and_no_other_suffix():
    every = [
        Season(a, b) for a in range(1, 13) for b in range(1, 13) if 2 <= (b - a) % 12 + 1 <= 11
    ]
    assert {s.code for s in every} == seasons.CODES and len(every) == len(seasons.CODES)
    for name in ("txx_ANN", "txx_MON", "tx95t_DAY", "3month_spi_MON", "EHFdaily", "TXge40"):
        assert seasons.code_of(name) == ""
    assert seasons.code_of("txx_NDJFM") == "NDJFM"
    assert results.card_key("txx_NDJFM") == "txx" and results.card_key("TNgt0_JJA") == "TNgt0"
    assert seasons.label(NDJFM) == NDJFM.label
    assert seasons.description(NDJFM) == NDJFM.description
    for season in (NDJFM, Season(6, 8)):
        for year in (1999, 2000):
            assert seasons.year_label(year, season.crosses_year) == season.year_label(year)


def test_the_indices_without_a_season_are_the_cores():
    from climpact.config import IndexParams
    from climpact.plots import index_files
    from climpact.products.seasons import season_index_names

    params = IndexParams()
    with_one = set(season_index_names(params))
    for _short, name, *_rest in index_files(params):
        assert results.has_season(name) == (name in with_one), name
    assert results.has_season("TNgt0") and not results.has_season("EHF-HWN")


def test_the_setting_is_off_and_then_leaves_the_settings_as_they_were():
    form = form_of()
    assert form.is_valid(), form.errors
    assert form.job_params() == workspace.default_settings()["params"]
    assert form.index_params().season is None
    # The months of a season that is off are not checked.
    form = form_of(season_first="13", season_last="x")
    assert form.is_valid() and "season" not in form.job_params()
    form = form_of(**NOV_MAR)
    assert form.is_valid(), form.errors
    assert form.job_params()["season"] == {"first": 11, "last": 3}
    assert form.index_params().season == NDJFM


@pytest.mark.parametrize(
    ("first", "last", "message"),
    [
        ("3", "3", "A season has 2 to 11 months. March to March is 1 month."),
        ("12", "11", "A season has 2 to 11 months. December to November is 12 months."),
        ("", "3", "Choose a month."),
        ("13", "3", "Choose a month."),
    ],
)
def test_months_that_are_no_season_are_refused_in_words(first, last, message):
    form = form_of(season_enabled="on", season_first=first, season_last=last)
    assert not form.is_valid()
    assert message in [e for errors in form.errors.values() for e in errors]


def series(values, season=NDJFM, first=2000):
    return IndexPlot(
        f"txx_{season.code}",
        f"txx: Seasonal warmest daily TX ({season.description})",
        "degrees_C",
        np.arange(first, first + len(values), dtype=float),
        np.array(values, dtype=float),
        "year",
        False,
        None,
        period=season.label,
        x_label="Year the season starts in" if season.crosses_year else "",
    )


def test_a_season_left_out_is_explained_by_its_own_rule(tmp_path):
    """Not by the year's 15 days: 4 days in a month, 7 in all (6 are allowed), and the ends
    of the record; a season with enough days has "no value"."""
    gone = {(2001, 12): 4, (2003, 1): 3, (2003, 2): 3, (2002, 12): 1, (2004, 6): 30}
    lines = []
    for line in station(start="2000-01-01", days=2250).splitlines():
        y, m, d, pr, tx, tn = line.split()
        if int(d) <= gone.get((int(y), int(m)), 0):
            tx = "-99.9"
        lines.append(" ".join((y, m, d, pr, tx, tn)))
    path = tmp_path / "s.txt"
    path.write_text("\n".join(lines))
    gaps = index_page.season_missing(SimpleNamespace(station_file=path), ("tmax",), NDJFM)
    assert set(gaps) == {1999, 2001, 2002, 2005, 2006}
    assert gaps[1999].cut == "start" and gaps[2005].cut == "end"
    assert gaps[2006].cut == "outside" and gaps[2001].cut == gaps[2002].cut == ""
    nan = math.nan
    plot = series([nan, 30.0, nan, nan, nan, 31.0, nan], first=1999)
    out = {g["when"]: g for g in index_page.seasons_left_out(plot, gaps, NDJFM)}
    assert out["1999/00"]["sentence"] == "1999/00 left out: the record starts in this season."
    assert out["2001/02"]["sentence"] == (
        "2001/02 left out: 4 days missing in December, and a month may miss 3."
    )
    assert out["2002/03"]["sentence"] == (
        "2002/03 left out: 7 days missing, and a season of 5 months may miss 6."
    )
    assert out["2002/03"]["note"] == "Left out: 7 days missing"
    assert out["2003/04"]["sentence"] == "2003/04 has no value."
    assert out["2005/06"]["note"] == "Left out: the record ends in this season"
    assert index_page._season_left_out(
        "2006/07", index_page.SeasonGap(151, 31, 12, "outside"), NDJFM
    ) == ("Left out: outside the record", "2006/07 left out: the record has no day of this season.")
    # No file any more: no reason is made up.
    none = SimpleNamespace(station_file=tmp_path / "gone.txt")
    assert index_page.season_missing(none, ("tmax",), NDJFM) == {}


def test_a_season_within_a_year_is_named_by_it():
    winter = card()
    winter.season = "Jun–Aug"
    plot = series([10.0, 12.0], Season(6, 8))
    data = index_page.payload(winter, plot, None, [])
    assert data["step"] == "year" and data["when"] == "Season"
    assert [r["when"] for r in index_page.table(winter, plot, None, None, [])] == ["2001", "2000"]
    crossing = index_page.payload(winter, series([10.0, 12.0]), None, [])
    assert crossing["step"] == "season"
    assert crossing["layers"]["gap_label"] == "Season left out: incomplete"


def test_the_season_goes_to_the_calculation():
    from climpact_web.jobs.runners import index_params

    assert index_params({"season": {"first": 11, "last": 3}}).season == NDJFM
    assert index_params({}).season is None
    changed = results.RunSource(None, None, "a", index_params({"season": {"first": 6, "last": 8}}))
    assert dataclasses.asdict(changed.params.season) == {"first": 6, "last": 8}


# ---- the setting ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_setting_calculates_every_station_and_shows_on_every_page(client):
    space = long_batch(client, "a", "b").workspace
    base = f"/w/{space.pk}/"
    page = text_of(client, f"{base}settings/settings")
    assert "Also calculate over a season of your own" in page
    assert '<option value="11" selected>November</option>' in page
    assert "Off in Climpact for R." in page
    before = {
        name: get(client, f"{base}files/{name}.csv").decode() for name in ("trends", "indices")
    }
    a = space.stations.get(station_name="a")
    for url in (base, f"{base}compare/", f"{a.url()}indices", f"{a.url()}indices/txx"):
        assert "Nov–Mar" not in text_of(client, url) and "data-period" not in text_of(client, url)

    # A season that is none is refused where it is set.
    response = choose(client, space, season_enabled="on", season_first="3", season_last="3")
    assert "A season has 2 to 11 months. March to March is 1 month." in response.content.decode()

    assert choose(client, space, **NOV_MAR).status_code == 302
    space.refresh_from_db()
    assert space.index_settings["params"]["season"] == {"first": 11, "last": 3}
    # With the PDF report and the custom index, which the form was sent without.
    assert workspace.settings_count(workspace.workspace_settings(space)) == 3
    run_all()
    page = text_of(client, f"{base}settings/settings")
    assert " checked" in page.split('name="season_enabled"')[1].split(">")[0]

    a.refresh_from_db()
    folder = a.indices_job.output_dir / "a"
    assert (folder / "indices" / "a_txx_NDJFM.csv").is_file()
    assert (folder / "trend" / "a_trend_NDJFM.csv").is_file()

    # Indices: a choice between the annual values and the season's, each kept in the links.
    annual = text_of(client, f"{a.url()}indices?q=tx&show=txx")
    assert 'data-period="" aria-current="true">Annual</a>' in annual
    assert "?period=season&amp;q=tx&amp;show=txx" in annual
    assert "Annual TXx" in annual and "Nov–Mar TXx" not in annual
    page = text_of(client, f"{a.url()}indices?period=season&show=txx")
    assert 'data-period="season" aria-current="true">Nov–Mar</a>' in page
    assert "These values are for November to March." in page
    assert "GSL, TX95t" in page and "SPEI, SPI" in page
    assert "Nov–Mar TXx (°C), with Sen&#x27;s slope dashed." in page and "Annual TXx" not in page
    assert "Seasonal warmest daily TX (November to March)" in page
    assert "Seasons used" in page and "Years used" not in page
    assert "11 of 14" in page  # two seasons are cut by the ends of the record, one is after it
    assert 'id="index-gsl"' not in page and 'id="index-3month_spi"' not in page
    assert "?period=season&amp;show=fd#detail-fd" in page
    assert '<input type="hidden" name="period" value="season">' in page
    assert f"{a.url()}indices/txx?series=txx_NDJFM" in page
    readout = json.loads(html.unescape(re.search(r"data-readout='([^']+)'", page)[1]))
    assert readout["when"]["step"] == "season" and readout["href"].endswith("&at=")

    # The index's page, beside Annual and Monthly.
    page = text_of(client, f"{a.url()}indices/txx?series=txx_NDJFM")
    for label in ("Annual", "Nov–Mar", "Monthly"):
        assert f">{label}</a>" in page
    assert 'data-index-period aria-current="true">Nov–Mar</a>' in page
    assert '<th scope="col">Season</th>' in page and "Nov–Mar values" in page
    assert '<th scope="row" class="code">2000/01</th>' in page
    assert "1999/00 left out: the record starts in this season." in page
    assert "2011/12 left out: the record ends in this season." in page
    assert "Season left out: incomplete" in page and "Year left out" not in page
    assert "fails the completeness rule" not in page
    assert "It counts in the base period by the year it starts in." in page
    assert "Nov–Mar TXx (Hottest day), 1999/00–2012/13" in page  # to cite it
    assert re.search(r'id="value-2000/01".*?20\d\d-\d\d-\d\d', page, re.S)  # the date of it
    assert "indices/tnn?series=tnn_NDJFM" in page or "indices/tnx?series=tnx_NDJFM" in page
    data = json.loads(page.split('id="index-chart-data"')[1].split(">", 1)[1].split("</script>")[0])
    assert data["step"] == "season" and data["x"][0] == 1999 and data["dates"][1]
    page = text_of(client, f"{a.url()}indices/txx?series=txx_NDJFM&at=2000/01")
    assert 'data-chart-at="2000/01"' in page
    # An index without a season has no such choice.
    page = text_of(client, f"{a.url()}indices/gsl")
    assert "Nov–Mar" not in page
    # The chart data the Indices' read-out reads.
    data = json.loads(
        client.get(
            reverse("charts:job_series", args=[a.indices_job.pk, "txx_NDJFM"])
        ).content.decode()
    )
    assert data["step"] == "season" and data["when"] == "Season"
    assert data["summary"].startswith("1999/00 to 2012/13.")

    # The files: the annual and monthly rows as before, then the season's.
    for name, old in before.items():
        new = rows(get(client, f"{base}files/{name}.csv").decode())
        assert list(new[0])[-1] == "season"
        assert [
            {k: v for k, v in r.items() if k != "season"} for r in new if not r["season"]
        ] == rows(old)
        keys = [(r["station"], r["index"], r.get("year"), r.get("month")) for r in new]
        assert len(set(keys)) == len(keys)
    trends = rows(get(client, f"{base}files/trends.csv").decode())
    mine = next(r for r in trends if (r["station"], r["index"]) == ("a", "TMm_NDJFM"))
    assert mine["season"] == "November to March" and mine["years_used"] == "11"
    table = (folder / "trend" / "a_trend_NDJFM.csv").read_text()
    line = next(x for x in table.splitlines() if x.lower().startswith(("tmm,", '"tmm"')))
    assert float(mine["slope"]) == pytest.approx(10 * float(line.split(",")[5]))
    assert not any(r["index"].startswith(("GSL_", "SPI3_", "SPEI3_")) for r in trends)
    values = rows(get(client, f"{base}files/indices.csv").decode())
    one = next(r for r in values if r["index"] == "TXx_NDJFM" and r["year"] == "2000")
    assert one["season"] == "2000/01" and one["month"] == ""
    page = text_of(client, f"{base}files/")
    assert "autocorrelation, season" in page and "TXx_NDJFM is TXx from November to March" in page

    # The station's files, named.
    page = text_of(client, f"{a.url()}downloads")
    assert "a_trend_NDJFM.csv" in page and "Trends, Nov–Mar" in page
    assert "Sen&#x27;s slope of every index over November to March" in page
    assert "a_txx_NDJFM.csv" in page

    # What made them, and the methods text.
    record = json.loads(
        zipfile.ZipFile(io.BytesIO(get(client, f"{base}files/everything.zip"))).read(
            workspace_files.PROVENANCE_FILE
        )
    )
    assert record["settings"]["indices"]["season"] == {"first": 11, "last": 3}
    text = methods.paragraphs(record)[2]
    assert "calculated over a season, November to March, apart from growing season length" in text
    assert "more than 6 missing days, or with more than 3 in a month" in text
    assert "(2000/01)" in text

    # A station added later has it too, and turning it off is a change as any other.
    c = add_one(client, space)
    assert c.indices_job.params["params"]["season"] == {"first": 11, "last": 3}
    run_all()
    choose(client, space)
    space.refresh_from_db()
    assert "season" not in workspace.workspace_settings(space)["params"]
    run_all()
    assert "data-period" not in text_of(client, f"{base}compare/")


@pytest.mark.django_db
def test_the_grid_its_plot_and_the_overlay_over_the_season(client, tmp_path):
    from climpact.cli import main as cli

    space = seasonal_batch(client, "a", "b", prewhiten="on")
    base = f"/w/{space.pk}/"
    for page_url in (base, f"{base}compare/"):
        page = text_of(client, page_url)
        assert 'aria-current="true">Annual</a>' in page and "These trends are over" not in page
        page = text_of(client, f"{page_url}?period=season&index=TNn")
        assert 'data-period="season" aria-current="true">Nov–Mar</a>' in page
        assert "These trends are over November to March." in page
        assert "indices/tnn?series=tnn_NDJFM" in page
        assert "?index=TXx&amp;period=season#trends" in page
        assert f"{base}compare/TNn/overlay?period=season" in page
        assert "Nov–Mar TNn" in page

    # The map (#412) and its files are the season's.
    for name, longitude in (("a", 151.2), ("b", 115.9)):
        space.stations.filter(station_name=name).update(latitude=-33.0, longitude=longitude)
    page = text_of(client, f"{base}?period=season&index=TNn")
    figure = page.split('class="trend-map"')[1].split("</figure>")[0]
    assert "Nov–Mar" in figure.split("</h3>")[0]
    assert f"{base}compare/TNn/map.svg?period=season" in figure
    assert "indices/tnn?series=tnn_NDJFM" in figure
    made = client.get(f"{base}compare/TNn/map.svg?period=season")
    assert "TNn_NDJFM_trend_map.svg" in made["Content-Disposition"]
    assert made.content != client.get(f"{base}compare/TNn/map.svg").content
    assert client.get(f"{base}compare/GSL/map.svg?period=season").status_code == 404

    # So are the trend table (#415) and its files.
    assert f"{base}compare/table?cols=TXx" in page and "&amp;period=season" in page
    page = text_of(client, f"{base}compare/table?cols=TXx&cols=TNn&period=season")
    assert "at 2 stations over November to March, 2000/01–2010/11 (Sen" in page
    assert "table.csv?cols=TXx&amp;cols=TNn&amp;period=season" in page
    assert f"{base}compare/?period=season#trends" in page
    assert "Autocorrelation was removed from yearly values first" in page
    made = client.get(f"{base}compare/table.csv?cols=TXx&period=season")
    assert "_table_NDJFM.csv" in made["Content-Disposition"]

    # And the figure (#413), which is the one the command line makes.
    page = text_of(client, f"{base}compare/figure?cols=TNn&period=season")
    assert "Values over Nov–Mar." in page and '<input type="hidden" name="period"' in page
    assert "TNn, Nov–Mar at (a) a and (b) b." in page
    assert "Autocorrelation was removed from yearly values first (zyp, zhang)." in page
    made = client.get(f"{base}compare/figure.svg?cols=TNn&period=season")
    assert "_figure_NDJFM.svg" in made["Content-Disposition"]
    folder = tmp_path / "out"
    folder.mkdir()
    for one in space.stations.all():  # each has a folder of its own
        name = one.station_name
        (folder / name).symlink_to(one.indices_job.output_dir / name)
    path = tmp_path / "figure.svg"
    args = ["--station", "a", "b", "--index", "TNn_NDJFM"]
    assert cli(["figure", str(path), "--out", str(folder), *args]) == 0
    assert path.read_bytes() == made.content

    # An index with no season, chosen before, is named and not forgotten.
    page = text_of(client, f"{base}compare/?cols=TXx&cols=GSL&cols=EHF-HWN&period=season")
    assert "Not shown, as they have no season: GSL, EHF-HWN." in page
    assert '<input type="hidden" name="cols" value="GSL">' in page
    assert 'data-trend-col="GSL"' not in page and 'data-trend-col="TXx"' in page
    assert 'data-trend-col="GSL"' in text_of(client, f"{base}compare/")

    # The CSVs are the season's rows of the workspace's files.
    csv_url = reverse("stations:workspace_compare_csv", args=[space.pk])
    response = client.get(f"{csv_url}?cols=TXx&period=season")
    found = rows(response.content.decode())
    assert {r["index"] for r in found} == {"TXx_NDJFM"} and len(found) == 2
    assert "TXx_NDJFM_trend.csv" in response["Content-Disposition"]

    url = reverse("stations:workspace_overlay", args=[space.pk, "TXx"])
    assert "annual values at 2 stations" in text_of(client, url)
    page = text_of(client, f"{url}?period=season")
    assert "Nov–Mar values at 2 stations, 2000/01–2010/11." in page
    assert "TXx · °C · Nov–Mar values" in page
    assert '<th scope="row" class="code">2000/01</th>' in page
    assert '<th scope="col">Season</th>' in page
    csv_url = reverse("stations:workspace_overlay_csv", args=[space.pk, "TXx"])
    found = rows(client.get(f"{csv_url}?period=season").content.decode())
    assert {r["index"] for r in found} == {"TXx_NDJFM"}
    assert {r["season"] for r in found} >= {"2000/01"}
    # An index with no season is shown as it is, and says so.
    page = text_of(
        client,
        reverse("stations:workspace_overlay", args=[space.pk, "GSL"]) + "?period=season",
    )
    assert "annual values" in page and "Nov–Mar" not in page

    # The season's trends allow for autocorrelation as the annual ones do.
    a = space.stations.get(station_name="a")
    folder = a.indices_job.output_dir / "a" / "trend"
    assert (folder / "a_trend_NDJFM_prewhitened.csv").is_file()
    page = text_of(client, f"{a.url()}downloads")
    assert "Trends without autocorrelation, Nov–Mar" in page
    items = workspace_files.entries(space, space.owner)
    run = workspace_files._results(items[0])
    assert {c.trend["method"] for c in run.seasonal.cards if c.trend.get("valid")} == {"zhang"}
    trends = rows(workspace_files.trends_csv(items))
    assert {r["autocorrelation"] for r in trends if r["index"] == "TMm_NDJFM"} == {"zhang"}
    record = workspace_files.provenance(space, items, space.created_at)
    assert "seasonal series were treated in the same way" in methods.paragraphs(record)[-1]

    # Results from before a change of season stand beside none of the new one.
    job = items[1].job
    job.params["params"]["season"] = {"first": 6, "last": 8}
    job.save()
    results._cache.clear()
    read = trend_grid.read(workspace_files.entries(space, space.owner), seasonal=True)
    assert read.season == NDJFM and read.stations[0].cards and not read.stations[1].cards
    choice = trend_grid.available(read.stations)[0]
    assert trend_grid.why_not(read.stations[1], choice) == "not calculated over Nov–Mar"
    shown = overlay.for_index(
        workspace_files.entries(space, space.owner), "TXx", None, seasonal=True
    )
    assert len(shown.lines) == 1 and "not calculated over Nov–Mar" in shown.left_out[0]


@pytest.mark.django_db
def test_an_index_with_only_seasonal_values(client):
    """Annual values are never shown as the season's, nor the other way: an index with no
    annual value is in the season's results alone."""
    space = seasonal_batch(client, "a")
    analysis = space.stations.get()
    job = analysis.indices_job
    folder = job.output_dir / "a" / "indices"
    for suffix in ("ANN", "MON"):
        (folder / f"a_txx_{suffix}.csv").unlink()
    job.result["skipped"] = ["indices/txx_ANN", "indices/txx_MON", "indices/tnn_NDJFM"]
    job.save()
    results._cache.clear()
    run = results.build(results.run_source(job))
    assert run.card("txx") is None and run.seasonal.card("txx").main == "txx_NDJFM"
    assert [s["key"] for s in run.skipped] == ["txx"]
    assert [s["key"] for s in run.seasonal.skipped] == ["tnn"]
    assert "no season had enough data" in run.seasonal.skipped[0]["reason"]
    assert run.card("txn").main == "txn_ANN"
    page = text_of(client, f"{analysis.url()}indices/txx")
    assert "Seasonal warmest daily TX (November to March)." in page and "Annual</a>" not in page


@pytest.mark.django_db
def test_no_season_with_enough_data_is_said(client):
    run = long_batch(client, "a")
    space = run.workspace
    choose(client, space, **NOV_MAR)
    run_all()
    analysis = space.stations.get()
    for path in (analysis.indices_job.output_dir / "a" / "indices").glob("*_NDJFM.csv"):
        path.unlink()
    results._cache.clear()
    page = text_of(client, f"{analysis.url()}indices?period=season")
    assert "No index has a value for November to March: no season had enough data." in page
    assert "data-period" not in page and "Annual TXx" in page


@pytest.mark.django_db
def test_stations_added_together_have_the_season(client):
    from test_add_stations import review_url, stage

    space = seasonal_batch(client, "a")
    added = stage(client, url=f"/w/{space.pk}/add/", b__txt=station(seed=4), c__txt=station(seed=5))
    data = {"intent": "add"}
    for i, name in enumerate(("b", "c")):
        data |= {f"file-{i}": f"{name}.txt", f"name-{i}": name}
        data |= {f"lat-{i}": "-30", f"lon-{i}": "150"}
    client.post(review_url(added), data)
    batch = Job.objects.filter(kind="batch").latest("created_at")
    assert batch.params["season"] == {"first": 11, "last": 3}
    run_all()
    client.get(f"/w/{space.pk}/")
    batch.refresh_from_db()
    for s in space.stations.exclude(station_name="a"):
        assert workspace.section_states(s)["results"] == "done"
        assert results.run_source(batch, s.origin["station"]).params.season == NDJFM


@pytest.mark.django_db
def test_the_season_goes_with_the_workspace_file(client):
    space = long_batch(client, "a", "b").workspace

    def version(data) -> int:
        manifest = zipfile.ZipFile(io.BytesIO(data)).read("workspace.json")
        return json.loads(manifest)["format_version"]

    assert version(saved(client, space)) == 2  # an older version opens a file without it
    choose(client, space, **NOV_MAR)
    run_all()
    data = saved(client, space)
    assert version(data) == 4
    open_file(client, data)
    reopened = Workspace.objects.exclude(pk=space.pk).get()
    assert reopened.index_settings["params"]["season"] == {"first": 11, "last": 3}

    for bad in ({"first": 3, "last": 3}, {"first": 0, "last": 3}, {"first": 11}, "DJF", {}):

        def change(record, bad=bad):
            record["settings"]["indices"]["params"]["season"] = bad

        page = open_file(client, with_manifest(data, change)).content.decode()
        assert "its season is not one: a season is 2 to 11 months in a row" in page, bad
