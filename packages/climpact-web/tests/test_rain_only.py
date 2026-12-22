"""Stations that measure only rain, or only temperature (#400): judged on what they measure,
from Add stations to the sector comparison."""

import datetime as dt
import re

import pytest
from test_add_stations import review_url, row_of, stage
from test_batch import media, metadata, run_worker  # noqa: F401
from test_batch_workspace import created, run_batch
from test_sector_web import run_next, sector_text, upload
from test_workspace import edit

from climpact_web.jobs.models import Status
from climpact_web.stations import qc_review, results, station_file
from climpact_web.stations.forms import QC_DEFAULTS
from climpact_web.stations.models import Station

pytestmark = pytest.mark.django_db

OPTIONS = {"base_start": "1989", "base_end": "1998", "workers": "1"}


def daily(rain=True, temperature=True, first=1988) -> str:
    """The years to 2000, complete in the variables measured."""
    day, lines = dt.date(first, 1, 1), []
    while day.year < 2001:
        k = day.toordinal()
        pr = f"{(k * 7919 % 23) / 2 if k % 3 else 0:.1f}" if rain else "-99.9"
        if rain and (day.year, day.month, day.day) == (1995, 7, 1):
            pr = "150.0"  # a storm, worth a look
        tx = f"{22 + k * 104729 % 97 / 10:.1f}" if temperature else "-99.9"
        tn = f"{8 + k * 15485863 % 89 / 10:.1f}" if temperature else "-99.9"
        lines.append(f"{day.year} {day.month} {day.day} {pr} {tx} {tn}")
        day += dt.timedelta(days=1)
    return "\n".join(lines) + "\n"


def network(client) -> dict[str, Station]:
    """A rain-only, a temperature-only and a complete station, calculated."""
    files = {
        "rain.txt": daily(temperature=False),
        "temp.txt": daily(rain=False),
        "both.txt": daily(),
    }
    run = run_batch(client, created(client, metadata(*files), **files), OPTIONS)
    job = run_worker()
    assert job.status == Status.SUCCEEDED, job.error
    return {s.station_name: s for s in run.workspace.stations.all()}


def text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def test_the_variables_a_station_measures():
    def summary(prcp, tmax, tmin):
        present = {"prcp": prcp, "tmax": tmax, "tmin": tmin}
        return {"days": 10, "variables": [{"key": k, "present": n} for k, n in present.items()]}

    rain, none = summary(9, 0, 0), summary(0, 0, 0)
    assert station_file.recorded(rain) == ("prcp",)
    assert station_file.absent(rain) == ("tmax", "tmin")
    assert station_file.missing_percent(rain) == 10.0
    # Nothing says what a file without any value measures: all of it is missing.
    assert station_file.recorded(none) == ("prcp", "tmax", "tmin")
    assert station_file.absent(none) == () and station_file.missing_percent(none) == 100.0
    assert station_file.missing_percent(None) is None
    # What each index needs; a user's own index is named after its variable.
    assert results.not_measured(rain, "txx") == "TX"
    assert results.not_measured(rain, "tn90p") == "TN"
    assert results.not_measured(rain, "dtr") == "TX or TN"
    assert results.not_measured(rain, "TNgt0") == "TN"
    assert results.not_measured(rain, "12month_spei") == "TX or TN"
    assert results.not_measured(rain, "12month_spi") == ""
    assert results.not_measured(rain, "prcptot") == "" == results.not_measured(none, "txx")
    assert results.not_measured(summary(0, 9, 9), "12month_spei") == "PR"


def test_every_index_needs_the_variables_its_table_shows(client):
    """What ``needs`` says of each index is what the core wrote and did not write."""
    stations = network(client)
    page = {k: client.get(s.url("results")).content.decode() for k, s in stations.items()}

    def left_out(html):
        block = html.split('id="not-measured"')[1].split("</details>")[0]
        return set(re.search(r'font-mono text-sm">([^<]*)<', block).group(1).split(" · "))

    def shown(html):
        return set(re.findall(r'data-code="([^"]+)"', html)) or set(
            re.findall(r'class="indices__code[^>]*>\s*([^<\s]+)', html)
        )

    for name, absent in (("rain", "TX or TN"), ("temp", "PR")):
        html = page[name]
        gone = left_out(html)
        assert f"{len(gone)} indices are left out: the file has no {absent}" in text(html)
        assert not gone & shown(html)
        # Not a warning: nothing is wrong with the file.
        assert "The file has no" not in html
    assert {"TXx", "FD", "SPEI", "HW"} <= left_out(page["rain"])
    assert {"PRCPTOT", "CDD"} <= left_out(page["temp"])
    assert (
        "SPI is here because it needs only rain" in page["rain"]
        and "SPI is here because it needs only rain" not in page["temp"]
    )
    assert 'id="not-measured"' not in page["both"]


def test_add_stations_says_what_the_file_has(client):
    # The whole of the default base period: what is short of it comes first in this column.
    files = {
        "rain__txt": daily(temperature=False, first=1971),
        "temp__txt": daily(rain=False, first=1971),
    }
    meta = metadata("rain.txt", "temp.txt")
    html = client.get(review_url(stage(client, meta__txt=meta, **files))).content.decode()
    assert "PR only · 0.0% missing" in text(row_of(html, "rain.txt"))
    assert "TX TN only · 0.0% missing" in text(row_of(html, "temp.txt"))


def test_a_complete_rain_record_is_ready(client):
    stations = network(client)
    rain = stations["rain"]
    edit(client, rain, "thresholds", QC_DEFAULTS, back="quality")  # queues the checks
    job = run_next()
    assert job.kind == "qc" and job.status == Status.SUCCEEDED, job.log
    html = client.get(rain.url("qc")).content.decode()
    words = text(html)
    assert "Ready to use." in words and "0 missing (0%)" in words
    assert "every year passes the annual completeness rule · no TX or TN in the file" in words
    # The break tests are of the yearly rain: the temperature series are not listed.
    assert "PRCP annual" in words and "TX annual" not in words, words

    # The days around a value have a column for rain only.
    days = html.split('class="table-wrap qc-daytable"')[1].split("</table>")[0]
    assert "PR\u00a0mm" in days and "TX" not in days and "missing" not in days
    # Nor charts and checks of what is not in the file.
    quiet = text(html.split('id="nothing-found"')[1].split("</p>")[0])
    assert "2 checks found nothing" in quiet and "temperature" not in quiet, quiet
    assert 'href="#dist-precipitation"' in html
    assert re.findall(r'data-chart-src="[^"]*variable=(\w+)"', html) == ["prcp"]

    overview = client.get(f"/w/{rain.workspace_id}/").content.decode()
    row = next(r for r in re.findall(r"<tr.*?</tr>", overview, re.S) if rain.url() in r)
    assert "0.0%" in row and "Ready" in row


def test_the_trends_say_why_a_station_has_no_value(client):
    stations = network(client)
    space = stations["rain"].workspace_id
    html = client.get(f"/w/{space}/?index=TXx").content.decode()
    assert "TXx: no TX in the file" in html and "PRCPTOT: no PR in the file" in html
    assert re.search(r"Not shown: [^<]*rain: no TX in the file", html)
    assert "not calculated" not in html


def test_the_sector_comparison_leaves_out_temperatures_the_station_has_not(client):
    stations = network(client)
    rain, both = stations["rain"], stations["both"]
    for station in (rain, both):
        data = {"sector_file": upload("maize.csv", sector_text(1988, 12)), "detrend": "on"}
        assert client.post(station.url("sector"), data).status_code == 302
        job = run_next()
        assert job.status == Status.SUCCEEDED, job.log
    html = client.get(rain.url("sector")).content.decode()
    assert "sector-plot--scatter" not in html and "Correlation with each index" in html
    assert "The file has no TX or TN, so there are no temperatures" in html
    html = client.get(both.url("sector")).content.decode()
    assert html.count("sector-plot--scatter") == 4 and "The file has no" not in html


def test_a_repeated_date_of_a_rain_only_station(client, tmp_path):
    """Its rows and its chart have the rain only."""
    lines = daily(temperature=False).splitlines()
    path = tmp_path / "rain.txt"
    path.write_text("\n".join([*lines[:10], lines[9], *lines[10:]]) + "\n")
    rows = qc_review.StationRows.read(path)
    found = qc_review.QCFile({}, ["Date"], [("", ["1988-01-10"])])
    [row] = qc_review._duplicate_rows(found, rows)
    assert row.chart == "prcp" and "TX" not in row.cells[1].text
