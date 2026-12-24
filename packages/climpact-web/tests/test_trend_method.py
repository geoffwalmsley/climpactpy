"""Trends that allow for autocorrelation, as a workspace's setting (#474): on every screen
that calls a trend significant, in the files and in the methods text. The calculation is the
core's (``climpact/tests/test_prewhitening.py``)."""

import io
import json
import zipfile

import pytest
from django.urls import reverse
from test_batch import created, media, metadata, run_worker, station  # noqa: F401
from test_indices_results import defaults, finished_analysis
from test_workspace_added import add_one, run_all
from test_workspace_file import open_file, saved, with_manifest
from test_workspace_files import get, long_batch, rows

from climpact_web.jobs.models import Job
from climpact_web.stations import methods, results, workspace, workspace_files
from climpact_web.stations.forms_indices import TREND_METHOD, IndexParamsForm
from climpact_web.stations.models import Workspace

pytestmark = pytest.mark.django_db
SETTING = "Allow for autocorrelation"
SENTENCE = "Trends of yearly values allow for autocorrelation."


def turn_on(client, space, on=True):
    data = {k: v for k, v in defaults().items() if v}
    if on:
        data["prewhiten"] = "on"
    return client.post(f"/w/{space.pk}/settings/settings", data)


def test_the_setting_is_the_cores_one_method():
    from climpact.config import TREND_METHODS

    assert TREND_METHODS == (TREND_METHOD,)


def test_off_the_settings_are_those_saved_before():
    """A workspace, job or file from before the setting is not out of date."""
    form = IndexParamsForm(defaults())
    assert form.is_valid(), form.errors
    assert form.job_params() == workspace.default_settings()["params"]
    assert "trend_method" not in form.job_params() and form.index_params().trend_method is None
    form = IndexParamsForm({**defaults(), "prewhiten": "on"})
    assert form.is_valid() and form.job_params()["trend_method"] == "zhang"
    assert form.index_params().trend_method == "zhang"


def test_every_station_is_calculated_with_it_and_without_it_again(client):
    run = long_batch(client, "a", "b")
    space = run.workspace
    page = client.get(f"/w/{space.pk}/settings/settings").content.decode()
    assert SETTING in page and 'name="prewhiten"' in page
    client.get(f"/w/{space.pk}/")
    plain = rows(get(client, f"/w/{space.pk}/files/trends.csv").decode())
    assert {r["autocorrelation"] for r in plain} == {""}

    assert turn_on(client, space).status_code == 302
    space.refresh_from_db()
    assert space.index_settings["params"]["trend_method"] == "zhang"
    # And the PDF report, which the form was sent without.
    assert workspace.settings_count(workspace.workspace_settings(space)) == 2
    page = client.get(f"/w/{space.pk}/settings/settings").content.decode()
    assert " checked" in page.split('name="prewhiten"')[1].split(">")[0]
    run_all()
    for s in space.stations.all():
        folder = s.indices_job.output_dir / s.station_name / "trend"
        assert (folder / f"{s.station_name}_trend_prewhitened.csv").is_file()
        assert (
            f"{s.station_name}_trend_prewhitened.csv"
            in client.get(f"{s.url()}downloads").content.decode()
        )

    # The file of every station's trends: those of the core's file, and named as such.
    trends = rows(get(client, f"/w/{space.pk}/files/trends.csv").decode())
    named = {r["index"] for r in trends if r["autocorrelation"] == "zhang"}
    assert {"TXx", "TMm", "SU"} <= named and "SPI3" not in named
    a = space.stations.get(station_name="a")
    path = a.indices_job.output_dir / "a" / "trend" / "a_trend_prewhitened.csv"
    line = next(x for x in path.read_text().splitlines() if x.startswith("tmm,annual"))
    fields = line.split(",")
    mine = next(r for r in trends if (r["station"], r["index"]) == ("a", "TMm"))
    assert float(mine["slope"]) == pytest.approx(10 * float(fields[5]))
    assert mine["years_used"] == fields[10]

    # The screens say so.
    assert SENTENCE in client.get(f"/w/{space.pk}/").content.decode()
    assert SENTENCE in client.get(f"/w/{space.pk}/compare/").content.decode()
    overlay = client.get(
        reverse("stations:workspace_overlay", args=[space.pk, "TMm"])
    ).content.decode()
    assert "These trends allow for autocorrelation." in overlay
    record = json.loads(
        zipfile.ZipFile(io.BytesIO(get(client, f"/w/{space.pk}/files/everything.zip"))).read(
            workspace_files.PROVENANCE_FILE
        )
    )
    assert record["settings"]["indices"]["trend_method"] == "zhang"
    assert "method zhang" in record["trend"]
    assert "(Wang and Swail, 2001; zyp's method zhang)" in methods.paragraphs(record)[-1]
    assert "wang2001changes" in {r.key for r in methods.references(record)}

    # A station added later has it too, and turning it off is a change as any other.
    c = add_one(client, space)
    assert c.indices_job.params["params"]["trend_method"] == "zhang"
    run_all()
    turn_on(client, space, on=False)
    space.refresh_from_db()
    assert "trend_method" not in workspace.workspace_settings(space)["params"]
    run_all()
    assert SENTENCE not in client.get(f"/w/{space.pk}/").content.decode()


def test_a_stations_pages_name_the_method(client):
    analysis, job = finished_analysis(client)
    base = analysis.url()
    page = client.get(f"{base}indices").content.decode()
    assert SENTENCE not in page and "zyp, zhang" not in page and "(zhang)" not in page
    space = analysis.workspace
    space.index_settings["params"]["trend_method"] = "zhang"
    space.save()
    job.params["params"]["trend_method"] = "zhang"
    job.inputs = workspace.job_inputs(analysis, "station", job.params)
    job.save()
    page = client.get(f"{base}indices").content.decode()
    assert SENTENCE in page
    assert "Sen&#x27;s slope (zyp), autocorrelation removed (zhang)" in page
    assert "There was no autocorrelation to remove (zhang)" in page
    assert "Autocorrelation is removed from yearly values only" in page  # SPI and SPEI
    source = results.run_source(job)
    run = results.build(source)
    card = next(c for c in run.cards if c.trend and c.trend.get("prewhitened"))
    plot = run.plots[card.main]
    page = client.get(f"{base}indices/{card.key}").content.decode()
    assert f"{plot.trend.used} of {len(plot.values)}" in page
    assert "Method: Sen&#x27;s slope (zyp), autocorrelation removed (zhang)." in page
    assert "Autocorrelation removed from the trend (zyp, zhang)." in page  # to cite it
    assert (
        "as Climpact for R" not in page.split('class="index-page__stats"')[1].split("</aside>")[0]
    )
    monthly = client.get(f"{base}indices/txx?series=txx_MON").content.decode()
    assert "Autocorrelation is removed from yearly values only" in monthly


def test_stations_added_together_are_calculated_with_it(client):
    from test_add_stations import review_url, stage

    run = long_batch(client, "a")
    space = run.workspace
    turn_on(client, space)
    run_all()
    added = stage(client, url=f"/w/{space.pk}/add/", b__txt=station(seed=4), c__txt=station(seed=5))
    data = {"intent": "add"}
    for i, name in enumerate(("b", "c")):
        data |= {f"file-{i}": f"{name}.txt", f"name-{i}": name}
        data |= {f"lat-{i}": "-30", f"lon-{i}": "150"}
    client.post(review_url(added), data)
    batch = Job.objects.filter(kind="batch").latest("created_at")
    assert batch.pk != run.job_id and batch.params["trend_method"] == "zhang"
    run_all()
    client.get(f"/w/{space.pk}/")
    space.refresh_from_db()
    batch.refresh_from_db()
    for s in space.stations.exclude(station_name="a"):
        assert workspace.section_states(s)["results"] == "done"
        assert results.run_source(batch, s.origin["station"]).params.trend_method == "zhang"


def test_the_setting_goes_with_the_workspace_file(client):
    run = long_batch(client, "a", "b")
    space = run.workspace
    data = saved(client, space)
    # An older version opens a file without it.
    assert (
        json.loads(zipfile.ZipFile(io.BytesIO(data)).read("workspace.json"))["format_version"] == 2
    )
    turn_on(client, space)
    run_all()
    data = saved(client, space)
    record = json.loads(zipfile.ZipFile(io.BytesIO(data)).read("workspace.json"))
    assert record["format_version"] == 3
    open_file(client, data)
    reopened = Workspace.objects.exclude(pk=space.pk).get()
    assert reopened.index_settings["params"]["trend_method"] == "zhang"

    def other(record):
        record["settings"]["indices"]["params"]["trend_method"] = "other"

    response = open_file(client, with_manifest(data, other))
    assert "trend method is not known" in response.content.decode()
