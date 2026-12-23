"""Explore (#469): the stations on the map, a station's summary and the job that makes it.
NOAA is a server on this computer (noaa_server.py)."""

import datetime as dt
import gzip
import json
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from django.test import RequestFactory
from django.utils import timezone
from noaa_server import (
    COFFS,
    COFFS_CSV,
    COUNTRIES,
    MONROVIA,
    RAIN,
    SHORT,
    STATIONS,
    forget,
    keep_list,
    lists,
    run_next,
    serve,
)

import climpact
import climpact_web
from climpact_web.archive import service as archive
from climpact_web.core import limits as core_limits
from climpact_web.explore import limits, service, summary
from climpact_web.jobs.models import Job, JobStart, Status
from climpact_web.jobs.worker import claim

SAMPLE = Path(climpact_web.__file__).parent / "stations" / "sample_data"
SYDNEY = SAMPLE / "sydney_observatory_hill_1936-2015.txt.gz"


@pytest.fixture(autouse=True)
def noaa(settings, tmp_path, monkeypatch):
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.RUNS_DIR = tmp_path / "media" / "runs"
    settings.JOB_PROGRESS_INTERVAL = 0
    forget(monkeypatch)
    with serve(monkeypatch) as server:
        server.files = lists(STATIONS, COUNTRIES)
        server.files |= {f"{COFFS}.csv": COFFS_CSV}
        yield server


# ---- the map ---------------------------------------------------------------------------


def test_the_page_without_the_list_says_where_to_get_it(client, db):
    html = client.get("/explore/").content.decode()
    assert "The list of stations is not here yet" in html
    assert 'href="/add/find"' in html
    assert client.get("/explore/stations.json").status_code == 404


def test_the_map_has_the_stations_with_30_years_of_rain_and_temperature(client, db):
    keep_list()
    html = client.get("/explore/").content.decode()
    assert "weather stations" in html and "js/explore.js" in html
    stations = client.get("/explore/stations.json").json()
    assert COFFS in stations["id"] and MONROVIA in stations["id"]
    assert RAIN not in stations["id"]  # rain only
    assert SHORT not in stations["id"]  # 21 years
    at = stations["id"].index(COFFS)
    assert stations["name"][at] == "Coffs Harbour Mo"
    assert stations["countries"][stations["country"][at]] == "Australia"
    assert (stations["first"][at], stations["last"][at]) == (1943, 2020)
    assert len({len(stations[column]) for column in ("id", "name", "lat", "lon", "first")}) == 1


@pytest.mark.parametrize(
    ("name", "tidy"),
    [
        ("SYDNEY (OBSERVATORY HILL)", "Sydney (Observatory Hill)"),
        ("FRANKFURT AM MAIN", "Frankfurt am Main"),
        ("DARWIN AP", "Darwin AP"),
        ("DE BILT", "De Bilt"),
    ],
)
def test_station_names_lose_their_capitals(name, tidy):
    assert service._tidy(name) == tidy


def test_towns_are_found_as_they_are_typed(client):
    found = client.get("/explore/places.json?q=monrov").json()["places"]
    assert found[0]["name"].startswith("Monrovia") and found[0]["own"]
    assert client.get("/explore/places.json?q=m").json() == {"places": []}


# ---- a station -------------------------------------------------------------------------


def test_a_station_is_fetched_once_and_kept_for_everyone(client, db, noaa):
    keep_list()
    address = f"/explore/station/{COFFS}"
    assert client.get(address).json() == {"state": "none"}
    assert not Job.objects.exists()  # looking starts nothing

    assert client.post(address).status_code == 405  # asked every second: it starts nothing
    assert client.post(f"{address}/make").json()["state"] == "working"
    assert client.post(f"{address}/make").json()["state"] == "working"  # the same job
    job = Job.objects.get(kind=service.KIND)
    assert job.owner == ""  # nobody's: on no visitor's Jobs page
    assert run_next().status == Status.SUCCEEDED
    assert not list(job.output_dir.glob("*.txt"))  # the summary is kept, not the record

    answer = client.get(address).json()
    assert answer["state"] == "ready"
    made = answer["summary"]
    assert (made["id"], made["name"], made["country"]) == (COFFS, "Coffs Harbour Mo", "Australia")
    assert (made["first_year"], made["last_year"]) == (1965, 2003)
    assert {card["index"] for card in made["cards"]} >= {"txx", "tnn", "prcptot"}
    assert [record["key"] for record in made["records"]] == ["hottest", "coldest", "wettest"]
    assert len(made["months"]["high"]) == 12

    # Another visitor waits for nothing, and nothing more is asked of NOAA.
    asked = len(noaa.asked)
    other = client.__class__()
    assert other.post(f"{address}/make").json()["state"] == "ready"
    assert Job.objects.filter(kind=service.KIND).count() == 1 and len(noaa.asked) == asked


def test_a_record_noaa_cannot_give_says_so(client, db, noaa):
    keep_list()
    del noaa.files[f"{COFFS}.csv"]
    address = f"/explore/station/{COFFS}"
    client.post(f"{address}/make")
    assert run_next().status == Status.FAILED
    answer = client.get(address).json()
    assert answer["state"] == "failed" and COFFS in answer["message"]


def test_only_stations_of_the_map_have_a_summary(client, db):
    keep_list()
    assert client.get(f"/explore/station/{RAIN}").status_code == 404
    assert client.get("/explore/station/not-a-station").status_code == 404
    assert client.post(f"/explore/station/{RAIN}/make").status_code == 404
    assert not Job.objects.exists()


def test_the_stations_can_be_kept_by_a_shared_cache(client, db):
    """Cloudflare keeps the list (deploy/cloudflare/cache-static.txt): it is the same for
    everyone, and nothing in the answer is one visitor's."""
    keep_list()
    session = client.session  # a visitor with a session, as after starting a job
    session["owner"] = "someone"
    session.save()
    response = client.get("/explore/stations.json")
    assert response["Cache-Control"] == "public, max-age=3600"
    assert not response.cookies and "Cookie" not in response.get("Vary", "")
    assert json.loads(response.content)["id"]


# ---- the hosted site's limits ------------------------------------------------------------

IP, OTHER_IP = "203.0.113.7", "203.0.113.8"
MAKE = f"/explore/station/{COFFS}/make"


@pytest.fixture
def hosted(settings, monkeypatch):
    """Hosted mode's limits, with plenty of free disk and Explore's limits off unless a
    test sets one."""
    settings.IS_HOSTED = True
    settings.MAX_ACTIVE_JOBS_PER_IP = 2
    settings.MAX_DAILY_JOBS_PER_IP = 30
    settings.MAX_QUEUED_JOBS = 20
    settings.MIN_FREE_DISK_GB = 2
    settings.TURNSTILE_SITE_KEY = settings.TURNSTILE_SECRET_KEY = ""
    settings.EXPLORE_MAX_ACTIVE_PER_IP = settings.EXPLORE_MAX_HOURLY_PER_IP = 0
    settings.EXPLORE_MAX_QUEUED = settings.EXPLORE_MAX_DAILY = 0
    monkeypatch.setattr(core_limits, "free_disk_bytes", lambda path: 100 * 1024**3)
    keep_list()
    return settings


def make(client, ip=IP):
    return client.post(MAKE, HTTP_CF_CONNECTING_IP=ip).json()


def explored(ip=IP, status=Status.SUCCEEDED, ago=dt.timedelta(0), station="USW00000001"):
    """A job that made (or is making) another station's summary for ``ip``."""
    return Job.objects.create(
        kind=service.KIND,
        client=ip,
        status=status,
        params={"station": station},
        created_at=timezone.now() - ago,
    )


def asking(ip=IP):
    return RequestFactory().post("/", HTTP_CF_CONNECTING_IP=ip)


def test_exploring_takes_none_of_the_days_calculations(client, db, hosted):
    hosted.MAX_DAILY_JOBS_PER_IP = 1
    hosted.MAX_ACTIVE_JOBS_PER_IP = 1
    hosted.MAX_QUEUED_JOBS = 1
    assert make(client)["state"] == "working"
    job = Job.objects.get(kind=service.KIND)
    assert (job.client, job.owner) == (IP, "")
    assert not JobStart.objects.exists()
    # The visitor's calculations and downloads are counted as if they had not explored.
    core_limits.check_job_quotas(asking())
    core_limits.check_job_quotas(asking(), kind=archive.FETCH_KIND)


def test_a_visitors_stations_are_made_a_few_at_a_time(client, db, hosted, caplog):
    hosted.EXPLORE_MAX_ACTIVE_PER_IP = 2
    explored(status=Status.RUNNING)
    explored(status=Status.QUEUED)
    answer = make(client)
    # The page asks again by itself in `retry` seconds.
    assert (answer["state"], answer["retry"]) == ("refused", 5) and answer["message"]
    assert "explore-active:2" in caplog.text and IP in caplog.text
    assert Job.objects.filter(kind=service.KIND).count() == 2
    assert make(client, OTHER_IP)["state"] == "working"  # someone else's are their own


def test_a_visitor_opens_so_many_new_stations_an_hour(client, db, hosted):
    hosted.EXPLORE_MAX_HOURLY_PER_IP = 2
    explored()
    explored(status=Status.FAILED)  # NOAA was asked for it all the same
    explored(ago=dt.timedelta(minutes=61))
    answer = make(client)
    assert answer["state"] == "refused" and "retry" not in answer
    assert "2 new stations" in answer["message"]
    # A station someone has opened before costs nothing, and still opens.
    service.keep_summary(COFFS, {"version": summary.VERSION, "id": COFFS})
    assert make(client)["state"] == "ready"
    assert client.get(f"/explore/station/{COFFS}").json()["state"] == "ready"


def test_the_site_makes_so_many_summaries_at_once_and_in_a_day(client, db, hosted):
    hosted.EXPLORE_MAX_QUEUED = 1
    waiting = explored(OTHER_IP, status=Status.QUEUED)
    assert make(client)["retry"] == 10
    waiting.delete()
    hosted.EXPLORE_MAX_DAILY = 2
    explored(OTHER_IP)
    explored("198.51.100.1", ago=dt.timedelta(hours=23))
    explored("198.51.100.2", ago=dt.timedelta(hours=25))
    answer = make(client)
    assert answer["state"] == "refused" and "retry" not in answer and "today" in answer["message"]
    hosted.EXPLORE_MAX_DAILY = 3
    assert make(client)["state"] == "working"


def test_a_low_disk_refuses_a_new_summary(client, db, hosted, monkeypatch):
    monkeypatch.setattr(core_limits, "free_disk_bytes", lambda path: 1024**3)
    assert make(client)["state"] == "refused"
    assert not Job.objects.exists()


@pytest.fixture
def turnstile(hosted, monkeypatch):
    """Turnstile on, with Cloudflare's answer faked: tokens starting "ok" pass."""
    hosted.TURNSTILE_SITE_KEY = "test-site-key"
    hosted.TURNSTILE_SECRET_KEY = "test-secret-key"
    calls = []

    def fake(token, remote_ip):
        calls.append((token, remote_ip))
        return {"success": token.startswith("ok"), "error-codes": ["invalid-input-response"]}

    monkeypatch.setattr(core_limits, "siteverify", fake)
    return calls


def test_a_visitor_is_checked_to_be_a_person_once(client, db, turnstile):
    token = {core_limits.TOKEN_FIELD: "ok-1"}
    assert make(client) == {"state": "human"}  # the page gets a token and asks again
    assert not Job.objects.exists() and not turnstile
    assert client.post(MAKE, token, HTTP_CF_CONNECTING_IP=IP).json()["state"] == "working"
    assert turnstile == [("ok-1", IP)]
    # The next station needs no token: the check is remembered for the visit.
    Job.objects.all().delete()
    assert make(client)["state"] == "working"
    assert len(turnstile) == 1
    # From another address the same session is checked again.
    Job.objects.all().delete()
    assert make(client, OTHER_IP) == {"state": "human"}
    # After twelve hours too.
    session = client.session
    session[limits.HUMAN_KEY] = [IP, timezone.now().timestamp() - 1]
    session.save()
    assert make(client) == {"state": "human"}
    assert not Job.objects.exists()


def test_a_token_cloudflare_refuses_starts_nothing(client, db, turnstile, caplog):
    answer = client.post(MAKE, {core_limits.TOKEN_FIELD: "bad"}, HTTP_CF_CONNECTING_IP=IP).json()
    assert answer == {
        "state": "refused",
        "message": "We could not confirm that you are a person. Try again.",
    }
    assert "turnstile-failed" in caplog.text
    assert not Job.objects.exists() and limits.HUMAN_KEY not in client.session


def test_a_kept_summary_needs_no_check(client, db, turnstile):
    service.keep_summary(COFFS, {"version": summary.VERSION, "id": COFFS})
    assert make(client)["state"] == "ready"
    assert client.get(f"/explore/station/{COFFS}").json()["state"] == "ready"
    assert not turnstile


def test_the_page_says_how_to_get_a_token_only_with_turnstile(client, db, hosted):
    assert "data-sitekey" not in client.get("/explore/").content.decode()
    hosted.TURNSTILE_SITE_KEY, hosted.TURNSTILE_SECRET_KEY = "test-site-key", "test-secret-key"
    page = client.get("/explore/").content.decode()
    assert 'data-sitekey="test-site-key"' in page
    assert "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit" in page
    assert '<script src="https://challenges' not in page  # asked for only when it is needed


def test_nobodys_download_waits_behind_exploring(db, hosted):
    first = explored(status=Status.QUEUED)
    second = explored(OTHER_IP, status=Status.QUEUED)
    fetch = Job.objects.create(kind=archive.FETCH_KIND, owner="o")
    assert [claim("w", downloads=True) for _ in range(4)] == [fetch, first, second, None]
    assert claim("w", downloads=False) is None


def test_local_mode_has_no_limits(client, db, settings):
    settings.EXPLORE_MAX_ACTIVE_PER_IP = settings.EXPLORE_MAX_DAILY = 1
    keep_list()
    explored("", status=Status.QUEUED)
    assert make(client)["state"] == "working"


# ---- a summary ---------------------------------------------------------------------------


def test_a_kept_summary_of_another_version_is_made_again(db, settings):
    service.keep_summary(COFFS, {"version": summary.VERSION, "id": COFFS})
    assert service.kept_summary(COFFS) == {"version": summary.VERSION, "id": COFFS}
    service.keep_summary(COFFS, {"version": summary.VERSION - 1})
    assert service.kept_summary(COFFS) is None
    assert service.state(COFFS) == {"state": "none"}


# ---- the summary -----------------------------------------------------------------------


@pytest.fixture(scope="module")
def sydney(tmp_path_factory):
    file = tmp_path_factory.mktemp("sydney") / "sydney.txt"
    file.write_bytes(gzip.decompress(SYDNEY.read_bytes()))
    results = climpact.calculate(file, latitude=-33.86, longitude=151.21)
    return summary.summarise(results, {"id": "x", "name": "Sydney"}), results


def test_the_summary_is_the_cores_numbers(sydney):
    made, results = sydney
    json.dumps(made)  # no NaN, nothing JSON has no word for
    temperature = made["temperature"]
    series = results.annual["tmm"].dropna()
    assert temperature["first"] == series.index[0]
    assert temperature["values"][-1] == pytest.approx(series.iloc[-1], abs=0.005)
    assert temperature["baseline"] == [1961, 1990] and temperature["recent"] == 10
    then = results.annual["tmm"].loc[1961:1990].mean()
    now = results.annual["tmm"].loc[2006:2015].mean()
    assert temperature["then"] == pytest.approx(then, abs=0.005)
    assert temperature["change"] == pytest.approx(now - then, abs=0.01)
    assert "warmer than 1961–1990" in temperature["headline"]
    # The trend is the core's: Sen's slope a decade, as the station's own pages give it.
    core = results.trends.loc["tmm"]
    assert temperature["trend"]["slope"] == pytest.approx(core["slope"], abs=0.0005)
    assert temperature["trend"]["lower"] == pytest.approx(core["lower"], abs=0.0005)
    assert temperature["trend"]["significant"] == core["significant"]


def test_a_station_shows_the_indices_that_say_something_there(sydney):
    made, _ = sydney
    shown = [card["index"] for card in made["cards"]]
    assert shown[0] == "txx" and "tnn" in shown and "prcptot" in shown
    assert "fd" not in shown and "id" not in shown  # Sydney has no frost
    assert len({"txge35", "txge30", "su"} & set(shown)) == 1  # one count of hot days
    assert {card["group"] for card in made["cards"]} == {"heat", "cold", "rain"}
    for card in made["cards"]:
        assert len(card["values"]) == 80 and card["trend_words"]


def test_a_record_with_no_whole_year_still_has_a_summary(tmp_path):
    # NOAA's list gives a record's first and last year, not how full it is: Abu Na'ama
    # (SUM00062795) has 43 years and no year with enough days for any index.
    days = pd.date_range("1980-01-01", "2012-12-31")
    held = days[days.day % 5 == 0]  # five or six days of each month
    lines = [f"{d.year} {d.month} {d.day} 0.0 {30 + d.month} {15 + d.month}" for d in held]
    file = tmp_path / "sparse.txt"
    file.write_text("\n".join(lines) + "\n")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        results = climpact.calculate(file, latitude=12.7, longitude=34.1, base_period=(1980, 2009))
    assert results.annual.dropna(how="all").empty
    made = summary.summarise(results, {"id": "x", "name": "Sparse"})
    json.dumps(made)
    assert made["temperature"] is None and made["cards"] == []  # the page says why
    assert made["first_year"] == 1980 and made["last_year"] == 2012
    assert [record["key"] for record in made["records"]] == ["hottest", "coldest", "wettest"]
    # Five days a month for 30 years are the 150 a month needs: its temperatures, and
    # no rain, which only a whole month has.
    assert made["months"]["high"][0] == 31.0 and made["months"]["low"][11] == 27.0
    assert (made["months"]["from"], made["months"]["to"]) == (1983, 2012)
    assert made["months"]["rain"] is None


def test_a_usual_year_is_the_days_highs_and_lows_and_whole_months_of_rain(sydney):
    made, results = sydney
    months, data, monthly = made["months"], results.station.data, results.monthly
    assert (months["from"], months["to"]) == (1986, 2015)
    highs = data["tasmax"].to_series()
    january = highs[(highs.index.year >= 1986) & (highs.index.month == 1)]
    assert months["high"][0] == pytest.approx(january.mean(), abs=0.05)
    rain = monthly["prcptot"]
    january = rain[(rain.index.year >= 1986) & (rain.index.month == 1)]
    assert months["rain"][0] == pytest.approx(january.mean(), abs=0.5)
    # Without ten Januaries of rain, the temperatures stand alone.
    dry = monthly.copy()
    dry.loc[dry.index.month == 1, "prcptot"] = np.nan
    assert summary._months(data, dry)["rain"] is None
    # Without 150 days of a month, there is no usual year.
    few = data.where(~((data["time"].dt.month == 1) & (data["time"].dt.day > 4)))
    assert summary._months(few, monthly) is None


def test_a_trend_is_fitted_to_the_years_there_are():
    years = pd.Index(range(1900, 2020))
    values = pd.Series(10 + 0.02 * np.arange(120) + np.tile([0.1, -0.1], 60), index=years)
    whole = summary._trend(values)
    assert whole["slope"] == pytest.approx(0.2, abs=0.01) and whole["direction"] == "up"
    # Half the years missing: the core's own pages fit no trend, Explore still does.
    broken = values.copy()
    broken.loc[1930:1989] = np.nan
    fitted = summary._trend(broken)
    assert fitted["years"] == 60 and fitted["slope"] == pytest.approx(0.2, abs=0.01)
    assert (fitted["from"], fitted["to"]) == (1900, 2019)
    assert summary._trend(values.loc[2000:]) is None  # 20 years, over less than 30
    assert summary._trend(broken.loc[1925:1995]) is None  # 11 years with a value


def test_years_that_ended_long_ago_are_named():
    # Roma Ciampino's record runs to 2025 and its last year with a mean temperature is
    # 1998: "the last 10 years" would be read as today's.
    years = pd.Index(range(1951, 1999))
    annual = pd.DataFrame({"tmm": 15.0 + 0.5 * (years >= 1989)}, index=years)
    lately = summary._temperature(annual, 2000)
    assert lately["recent_span"] is None
    assert lately["headline"] == "The last 10 years were 0.5\u00a0°C warmer than 1961–1990."
    long_ago = summary._temperature(annual, 2026)
    assert long_ago["recent_span"] == [1989, 1998] and long_ago["recent"] == 10
    assert long_ago["headline"] == "1989–1998 was 0.5\u00a0°C warmer than 1961–1990."
    assert long_ago["now"] == lately["now"] == 15.5
    cooler = summary._temperature(
        pd.DataFrame({"tmm": 15.0 - 0.5 * (years >= 1989)}, index=years), 2026
    )
    assert cooler["headline"] == "1989–1998 was 0.5\u00a0°C cooler than 1961–1990."
    same = summary._temperature(pd.DataFrame({"tmm": 15.0 + 0 * years}, index=years), 2026)
    assert same["headline"] == "1989–1998 was about as warm as 1961–1990."


def test_now_is_compared_with_a_baseline_the_station_has():
    years = pd.Index(range(1950, 2021))
    series = pd.Series(15.0, index=years)
    assert summary._baseline(series) == (1961, 1990)
    late = series.loc[1975:]
    assert summary._baseline(late) == (1975, 2004)  # its own first 30 years
    assert summary._baseline(series.loc[1990:]) is None  # they would run into "now"
    gaps = series.copy()
    gaps.loc[2014:2017] = np.nan
    assert summary._recent(series) == 10 and summary._recent(gaps) == 15
    gaps.loc[2005:2018] = np.nan
    assert summary._recent(gaps) is None
