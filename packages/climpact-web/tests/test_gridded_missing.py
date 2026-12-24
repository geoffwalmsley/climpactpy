"""A gridded run of data without all three variables (#447): "Not in my data" on set-up,
what the page says is left out, the indices and thresholds files it offers, and the run,
its map, files, record and new start without the missing indices."""

from __future__ import annotations

import itertools
import re
import shutil

import netCDF4
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from test_gridded_web import (  # noqa: F401
    GRIDS,
    SAMPLE,
    media,
    png_size,
    run_jobs,
    sample_run,
    setup_data,
)

from climpact.gridded import open_grid, write_grid_thresholds
from climpact.gridded.indices import check_needs, index_files
from climpact_web.gridded import inspection, listing, setup_page
from climpact_web.gridded.forms import all_indices
from climpact_web.gridded.models import GriddedRun
from climpact_web.jobs.models import Job, Status

pytestmark = pytest.mark.django_db

ROLES = inspection.ROLES
SUBSETS = [s for n in (1, 2) for s in itertools.combinations(ROLES, n)]
RAIN = GRIDS / "grid_stations_pr.nc"
TEMPERATURES = GRIDS / "grid_stations_tas.nc"


def new_run(client, *paths) -> GriddedRun:
    response = client.post(
        "/gridded/new/", {"paths": "\n".join(str(p) for p in paths), "action": "use"}
    )
    assert response.status_code == 302, response.content.decode()[:2000]
    return GriddedRun.objects.get(pk=response["Location"].split("/")[2])


def page(client, run) -> str:
    return client.get(f"/gridded/{run.pk}/setup/").content.decode()


def checks(client, run, **changes) -> str:
    response = client.post(
        f"/gridded/{run.pk}/checks", setup_data(run, **changes), HTTP_HX_REQUEST="true"
    )
    assert response.status_code == 200
    return response.content.decode()


def selected(html: str, role: str) -> str:
    """The value chosen in a variable's menu ("" for "Choose a variable")."""
    menu = re.search(rf'<select name="{role}".*?</select>', html, re.S)[0]
    found = re.search(r'<option value="([^"]*)" selected', menu)
    return found[1] if found else ""


@pytest.fixture(scope="module")
def rain_thresholds(tmp_path_factory):
    """A thresholds file of precipitation alone."""
    inp = open_grid([RAIN], names={"tasmax": None, "tasmin": None, "pr": "pr"})
    out = tmp_path_factory.mktemp("thresholds") / "rain.thresholds.1971-2000.nc"
    return write_grid_thresholds(inp, out, 1971, 2000)


# ---- The guess and the checks --------------------------------------------------------------


def test_a_variable_with_nothing_that_may_be_it_is_not_in_the_data(tmp_path):
    rain = inspection.inspect_file(RAIN)
    temperatures = inspection.inspect_file(TEMPERATURES)
    assert inspection.guess_names([rain]) == {"tasmax": None, "tasmin": None, "pr": "pr"}
    assert inspection.guess_names([temperatures]) == {
        "tasmax": "tasmax",
        "tasmin": "tasmin",
        "pr": None,
    }
    # Another daily variable may be one of the missing ones: to be chosen, as before.
    odd = tmp_path / "odd.nc"
    shutil.copy(SAMPLE, odd)
    with netCDF4.Dataset(odd, "a") as nc:
        nc.renameVariable("tmax", "warmth")
        for attr in ("long_name", "standard_name"):
            if attr in nc["warmth"].ncattrs():
                nc["warmth"].delncattr(attr)
    names = inspection.guess_names([inspection.inspect_file(odd)])
    assert names == {"tasmax": "", "tasmin": "tmin", "pr": "precip"}
    # So may a variable of a file that could not be read.
    broken = inspection.FileInfo(path="/d/t.nc", name="t.nc", problem="unreadable")
    assert inspection.guess_names([rain, broken])["tasmax"] == ""
    assert inspection.guess_names([broken]) == dict.fromkeys(ROLES, "")


def test_check_names_needs_one_variable():
    info = inspection.inspect_file(SAMPLE)
    problems, summary = inspection.check_names([info], {"tasmax": None, "tasmin": "tmin", "pr": ""})
    assert list(problems) == ["pr"] and summary.cells == 12
    problems, _ = inspection.check_names([info], {"tasmax": None, "tasmin": "tmin", "pr": None})
    assert problems == {}
    problems, _ = inspection.check_names([info], dict.fromkeys(ROLES))
    assert problems == {"tasmax": "Choose at least one of the three variables."}


@pytest.mark.parametrize("there", SUBSETS, ids="-".join)
def test_what_is_left_out_is_the_cores(there):
    """The sentence's count and examples, and the list, follow IndexFile.needs."""
    names = {role: (role if role in there else None) for role in ROLES}
    offered = {spec.index for spec in index_files(variables=there)}
    assert set(all_indices(there)) == offered
    lost = set(all_indices()) - offered
    left = setup_page.left_out(names, "indices")
    assert f"({len(lost)} of 55" in left.text
    assert sum(len(group["items"]) for group in left.groups) == len(lost)
    assert "spei" in lost and "SPEI" in left.text
    assert ("heatwaves" in left.text) == ("hw" in lost)
    for index in lost:  # and the core refuses each by name
        with pytest.raises(ValueError, match="do not have"):
            check_needs([index], there)
    assert not setup_page.left_out(names, "thresholds").groups
    assert setup_page.left_out(dict.fromkeys(ROLES), "indices") is None
    assert setup_page.left_out({role: role for role in ROLES}, "indices") is None


# ---- Set-up --------------------------------------------------------------------------------


def test_setup_of_all_three_leaves_nothing_out(client):
    run = sample_run(client)
    html = page(client, run)
    assert html.count('<option value="-">Not in my data</option>') == 3
    assert '<p id="left-out" class="gridded-left-out"></p>' in html
    assert '<div id="left-out-list" class="disclosure__body"></div>' in html  # hides its box
    assert 'id="index-group-prec" class="gridded-setup__sep font-mono">16</span>' in html
    # SPEI, in the precipitation group, needs the temperatures too.
    label = html[html.rindex("<label", 0, html.index('value="spei"')) : html.index('value="spei"')]
    assert 'data-needs="pr tasmax tasmin"' in label
    assert html.count("data-needs=") == 5  # the four groups and SPEI


def test_setup_follows_the_choices(client):
    """htmx: the sentence, the list and the counts as a variable is said to be missing;
    the ticks of the hidden indices are ignored."""
    run = sample_run(client)
    html = checks(client, run, pr="-")
    assert ">Ready to start</h2>" in html
    assert (
        '<p id="left-out" class="gridded-left-out" data-announce hx-swap-oob="true">Without '
        "precipitation, the rain indices, SPI and SPEI are left out (16 of 55).</p>"
    ) in html
    assert '<div id="left-out-list" class="disclosure__body" hx-swap-oob="true"><p' in html
    assert ">Need precipitation</p>" in html
    assert ">Need all three variables</p>" in html
    assert "39 of 39 · 65 files" in html and "65 files for 39 indices and trends.nc" in html
    assert re.search(r'id="index-group-prec"[^>]*>0</span>', html)
    assert "TX in K; TN in K; converted as shown. Not in your data: precipitation." in html
    assert "</span> Left out</span>" in html and "gridded-vars__check--bad" not in html
    html = checks(client, run, pr="-", tasmin="-", indices=["txx", "spei", "fd"])
    assert "1 of 13 · 2 files" in html and "With maximum temperature alone" in html
    html = checks(client, run, pr="-", task="thresholds")
    assert "leaves out the thresholds that need precipitation." in html
    assert '<div id="left-out-list" class="disclosure__body" hx-swap-oob="true"></div>' in html
    # Indices that need only what is missing: none is left to calculate.
    html = checks(client, run, pr="-", indices=["spi"])
    assert "No index is chosen." in html


def test_no_variable_at_all_does_not_start(client):
    run = sample_run(client)
    none = {"tasmax": "-", "tasmin": "-", "pr": "-"}
    html = checks(client, run, **none)
    assert '1 problem to fix before starting: <a href="#id_tasmax">Variables</a>.' in html
    assert html.count("Choose at least one of the three variables.") == 1
    assert "None is chosen, so there is nothing to calculate." in html
    assert "Base period</strong>" not in html and "Choose at least one index." not in html
    response = client.post(f"/gridded/{run.pk}/setup/", setup_data(run, **none))
    assert response.status_code == 200 and not Job.objects.exists()
    assert "Choose at least one of the three variables." in response.content.decode()
    # The list says why such a run has not started.
    GriddedRun.objects.filter(pk=run.pk).update(names=dict.fromkeys(ROLES))
    assert "Not started: no variable chosen" in client.get("/gridded/").content.decode()


def test_estimates_follow_the_variables():
    summary = inspection.Summary(
        ny=10, nx=10, first="1971-01-01", last="2000-12-31", days=10958, calendar="standard"
    )
    data = {"task": "thresholds", "base_start": 1971, "base_end": 2000}
    whole = setup_page.estimate(data, summary, [], 1).thresholds_bytes
    rain = setup_page.estimate(data, summary, [], 1, ("pr",)).thresholds_bytes
    assert whole - setup_page.FILE_OVERHEAD == (13 * 365 + 5 + 3 * 10958) * 100 * 8
    assert rain - setup_page.FILE_OVERHEAD == (2 + 10958) * 100 * 8


# ---- The run -------------------------------------------------------------------------------


def test_precipitation_alone_end_to_end(client):
    run = new_run(client, RAIN)
    assert run.names == {"tasmax": None, "tasmin": None, "pr": "pr"}
    html = page(client, run)
    assert [selected(html, role) for role in ROLES] == ["-", "-", "pr"]
    assert ">Ready to start</h2>" in html and "15 of 15 · 22 files" in html
    assert "Without temperatures, every temperature index is left out" in html
    assert "(40 of 55)" in html
    assert not Job.objects.exists()  # nothing starts by itself

    # The page posts the hidden ticks too; without JavaScript this is all there is.
    data = setup_data(run, base_start=1971, base_end=2000)
    assert "txx" in data["indices"]
    response = client.post(f"/gridded/{run.pk}/setup/", data)
    assert response.status_code == 302, response.content.decode()[:3000]
    run.refresh_from_db()
    assert run.names == {"tasmax": None, "tasmin": None, "pr": "pr"}
    assert set(run.options["indices"]) == set(all_indices(("pr",)))
    assert run.indices_job.params["names"] == run.names
    assert run.indices_job.params["indices"] is None
    html = client.get(f"/gridded/{run.pk}/").content.decode()
    assert "15 · 22 files" in html  # what is being calculated
    (job,) = run_jobs()
    assert job.status == Status.SUCCEEDED, job.error
    assert len(job.result["files"]) == 23 and "trends.nc" in job.result["files"]

    # Map: the rail has only what there is, and an index left out falls back to one of them.
    url = f"/gridded/{run.pk}/"
    html = client.get(url).content.decode()
    assert "15 indices, 22 files" in html and 'class="gmap__svg"' in html
    rail = html[html.index('class="gmap-layout__rail') : html.index('class="gmap-layout__main')]
    assert ">SPI<" in rail and ">SPEI<" not in rail and ">TXx<" not in rail
    assert client.get(url, {"index": "spei"}).status_code == 200
    for view in ("mean", "anomaly", "trend"):
        response = client.get(url, {"index": "prcptot", "view": view, "cell": "0,0"})
        assert response.status_code == 200 and "could not be read" not in response.content.decode()
        response = client.get(f"{url}map.png", {"index": "prcptot", "view": view})
        assert response.status_code == 200 and png_size(response.content)
    assert client.get(f"{url}series.csv", {"index": "spi", "cell": "0,0"}).status_code == 200
    for by, group in (("theme", "Rain"), ("variable", "Precipitation"), ("frequency", "Annual")):
        html = client.get(f"{url}files/", {"by": by}).content.decode()
        assert f'<span class="font-semibold">{group}</span>' in html
        assert "Both temperatures" not in html and '<span class="font-semibold">Heat<' not in html
    record = client.get(f"{url}run.json").json()
    assert record["variables"] == run.names
    assert set(record["indices_left_out"]) == set(all_indices()) - set(all_indices(("pr",)))
    assert ">15 indices<" in client.get("/gridded/").content.decode()

    # Set-up still says what was left out; starting again keeps the choice.
    html = page(client, run)
    assert "Nothing changed yet." in html and "(40 of 55)" in html
    assert [selected(html, role) for role in ROLES] == ["-", "-", "pr"]
    run.refresh_from_db()
    html = checks(client, run)
    assert "Nothing changed yet." in html
    html = checks(client, run, base_end=1999)
    assert "Base period." in html and "Changed:" in html
    response = client.post(f"{url}setup/", setup_data(run, indices=["rx1day", "txx"]))
    assert response.status_code == 302
    run.refresh_from_db()
    assert run.next_indices_job.params["indices"] == ["rx1day"]
    assert run.next_indices_job.params["names"] == run.names
    (job,) = run_jobs()
    assert job.status == Status.SUCCEEDED, job.error
    assert "1 index, 2 files" in client.get(url).content.decode()


def test_both_temperatures_and_the_missing_variable_added_later(client):
    """A run of the sample without its precipitation; then with it: its indices, hidden
    until now, are ticked, as every index was calculated before."""
    run = sample_run(client)
    client.post(f"/gridded/{run.pk}/setup/", setup_data(run, pr="-"))
    run.refresh_from_db()
    assert run.names["pr"] is None and len(run.options["indices"]) == 39
    (job,) = run_jobs()
    assert job.status == Status.SUCCEEDED, job.error
    assert len(job.result["files"]) == 66
    html = page(client, run)
    assert 'name="indices" value="spi" checked' in html and "39 of 39 · 65 files" in html
    html = checks(client, run, pr="precip")
    assert "55 of 55 · 88 files" in html and "Changed:</strong> Variables, Indices." in html
    # With only some calculated, the others stay unticked.
    options = {**run.options, "indices": ["txx"]}
    GriddedRun.objects.filter(pk=run.pk).update(options=options)
    assert 'name="indices" value="spi" data-slow>' in page(client, run)


# ---- Thresholds files ----------------------------------------------------------------------


def test_thresholds_of_the_variables_there(client, tmp_path, rain_thresholds):
    """A thresholds file of precipitation alone serves data of precipitation alone, and is
    refused, saying why, for data that have the temperatures too."""
    base = {
        "base_start": 1971,
        "base_end": 2000,
        "thresholds_source": "file",
        "thresholds_path": str(rain_thresholds),
    }
    future = new_run(client, GRIDS / "grid_future_pr.nc")
    data = setup_data(future, **base, indices=["r95p", "rx1day"])
    listed = client.post(
        f"/gridded/{future.pk}/setup/",
        {**data, "action": f"browse:thresholds_path:{rain_thresholds.parent}"},
    ).content.decode()
    assert f'value="pick:thresholds_path:{rain_thresholds}"' in listed
    response = client.post(f"/gridded/{future.pk}/setup/", data)
    assert response.status_code == 302, response.content.decode()[:3000]
    (job,) = run_jobs()
    assert job.status == Status.SUCCEEDED, job.error
    assert "r95p_ANN_climpact_historical_NA_2001-2020.nc" in job.result["files"]

    both = new_run(client, GRIDS / "grid_future_pr.nc", GRIDS / "grid_future_tas.nc")
    data = setup_data(both, **base)
    listed = client.post(
        f"/gridded/{both.pk}/setup/",
        {**data, "action": f"browse:thresholds_path:{rain_thresholds.parent}"},
    ).content.decode()
    assert "pick:thresholds_path" not in listed
    assert "no thresholds for maximum temperature and minimum temperature" in listed
    response = client.post(f"/gridded/{both.pk}/setup/", data)
    assert response.status_code == 200
    html = response.content.decode()
    assert "This file has no thresholds for maximum temperature and minimum temperature." in html
    # Without the temperatures, the same file is enough.
    html = checks(client, both, **base, tasmax="-", tasmin="-")
    assert ">Ready to start</h2>" in html
    html = checks(client, both, **{**base, "thresholds_path": str(SAMPLE)})
    assert ">Before you start</h2>" in html and "#id_thresholds_path" in html
    # New run's listing knows the file for what it is, though it has no daily thresholds.
    assert listing.describe(rain_thresholds).note == "thresholds file"


def test_lacking_thresholds():
    from climpact.gridded.indices import THRESHOLD_FILE_VARIABLES

    whole = frozenset(THRESHOLD_FILE_VARIABLES)
    assert inspection.lacking_thresholds(whole, ROLES) == []
    rain = {v for v in whole if v.startswith(("r9", "prec"))}
    assert inspection.lacking_thresholds(rain, ("pr",)) == []
    assert inspection.lacking_thresholds(rain, ("tasmin", "pr")) == ["tasmin"]
    assert inspection.lacking_thresholds(whole - rain, ROLES) == ["pr"]
    # A file of each temperature but nothing of both together (EHF).
    single = {v for v in whole if not v.startswith(("ehf", "tavg"))}
    assert inspection.lacking_thresholds(single, ROLES) == ["tasmax", "tasmin"]


@override_settings(IS_HOSTED=True, GRIDDED_ENABLED=True)
def test_an_uploaded_thresholds_file_is_checked(client, rain_thresholds):
    def upload(content: bytes, **changes):
        run = GriddedRun.objects.latest("created_at")
        data = setup_data(run, base_start=1971, base_end=2000, thresholds_source="file", **changes)
        file = SimpleUploadedFile("rain.nc", content)
        return client.post(f"/gridded/{run.pk}/setup/", {**data, "thresholds_upload": file})

    files = [
        SimpleUploadedFile(name, (GRIDS / name).read_bytes())
        for name in ("grid_future_pr.nc", "grid_future_tas.nc")
    ]
    assert client.post("/gridded/upload", {"files": files}).status_code == 302
    content = rain_thresholds.read_bytes()
    html = upload(b"not netcdf").content.decode()
    assert "This is not a thresholds file written by Climpact." in html
    html = upload(content).content.decode()
    assert "This file has no thresholds for maximum temperature" in html
    assert "Loaded: rain.nc" in html
    # Kept from the failed start, and enough once the temperatures are left out.
    run = GriddedRun.objects.get()
    html = checks(client, run, thresholds_source="file", base_start=1971, base_end=2000,
                  tasmax="-", tasmin="-")  # fmt: skip
    assert ">Ready to start</h2>" in html
    response = upload(content, tasmax="-", tasmin="-", indices=["r95p"])
    assert response.status_code == 302
    (job,) = run_jobs()
    assert job.status == Status.SUCCEEDED, job.error
