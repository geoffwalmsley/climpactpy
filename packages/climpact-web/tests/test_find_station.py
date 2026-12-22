"""Find a station (#399): what a search finds, a record's gaps, and the way of a station from
NOAA's archive into a workspace. NOAA is a server on this computer (noaa_server.py)."""

import datetime as dt
import io
import json
import os
import re
import time
import zipfile
from dataclasses import replace

import numpy as np
import pytest
from django.http import QueryDict
from noaa_server import forget, keep_list, lists, run_next, serve

from climpact_web.archive import cache, places, runners, service
from climpact_web.batch.models import BatchRun
from climpact_web.jobs.models import Job, Status
from climpact_web.stations import find_map, find_page
from climpact_web.stations.find_page import Query
from climpact_web.stations.models import Station, Workspace

ALL = ("PRCP", "TMAX", "TMIN")


def years(first, last, elements=ALL):
    return {element: (first, last) for element in elements}


COFFS, HILL, RAIN, SHORT = "ASN00059040", "ASN00059001", "ASN00059010", "ASN00059151"
MONROVIA, SUVA, TAVEUNI = "LIM00065660", "FJM00091690", "FJM00091659"
STATIONS = [
    (COFFS, "COFFS HARBOUR MO", -30.3107, 153.1187, years(1943, 2020)),
    (
        HILL,
        "HILL'S P.O. (OLD)",
        -30.45,
        152.90,
        years(1899, 2002, ["PRCP"]) | years(1957, 1990, ALL[1:]),
    ),
    (RAIN, "UPPER CREEK", -30.32, 153.0, years(1890, 2020, ["PRCP"])),
    (SHORT, "COFFS HARBOUR AIRPORT", -30.32, 153.11, years(2000, 2020)),
    (MONROVIA, "MONROVIA ROBERTS INTL", 6.234, -10.362, years(1973, 2020)),
    (SUVA, "SUVA", -18.15, 178.45, years(1960, 2020)),
    (TAVEUNI, "TAVEUNI", -16.8, -179.97, years(1960, 2020)),
]
COUNTRIES = "AS Australia\nFJ Fiji\nLI Liberia\nSL Sierra Leone\n"


def record(station, name, first, last, no_temperature_from=9999):
    """Every day of the years: rain, and temperatures until a year. One value fails NOAA's
    checks."""
    lines = ["STATION,DATE,LATITUDE,LONGITUDE,ELEVATION,NAME"]
    for element in ALL:
        lines[0] += f",{element},{element}_ATTRIBUTES"
    day = dt.date(first, 1, 1)
    while day.year <= last:
        flag = "G" if day == dt.date(first, 6, 1) else ""
        warm = '"255",",,a","150",",,a"' if day.year < no_temperature_from else ",,,"
        lines.append(
            f'"{station}","{day}","-30.3107","153.1187","5.0","{name}, AS",'
            f'"{day.day % 7}",",{flag},a",{warm}'
        )
        day += dt.timedelta(days=1)
    return "\n".join(lines) + "\n"


COFFS_CSV = record(COFFS, "COFFS HARBOUR MO", 1965, 2003)
HILL_CSV = record(HILL, "HILL'S P.O. (OLD)", 1965, 2003, no_temperature_from=1985)


@pytest.fixture(autouse=True)
def noaa(settings, tmp_path, monkeypatch):
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.RUNS_DIR = tmp_path / "media" / "runs"
    settings.JOB_PROGRESS_INTERVAL = 0
    forget(monkeypatch)
    with serve(monkeypatch) as server:
        server.files = lists(STATIONS, COUNTRIES)
        server.files |= {f"{COFFS}.csv": COFFS_CSV, f"{HILL}.csv": HILL_CSV}
        yield server


@pytest.fixture
def table():
    keep_list()
    return service.stations().table


def search(table, text="", **more) -> find_page.Page:
    return find_page.page(Query(q=text, **more), table, (1971, 2000))


def ids(page):
    return [row.id for row in page.rows]


# ---- the address -------------------------------------------------------------------------


def test_the_address_is_the_state():
    query = Query("São Tomé", 250, "TP", ("prcp",), 20, "short", 3, -1, COFFS, (HILL, COFFS))
    assert Query.read(QueryDict(query.encoded())) == query
    assert Query().encoded() == "" and Query.read(QueryDict("")) == Query()


def test_what_an_address_cannot_be_is_the_default():
    bad = (
        "q=a%00b&within=7&country=<b>&must=x&years=abc&show=x&page=-2&zoom=99&station=../x&choose=1"
    )
    assert Query.read(QueryDict(bad)) == Query(q="ab", country="B", zoom=4)


def test_a_button_changes_part_of_the_address():
    query = Query("Coffs Harbour", page=3, zoom=2, station=COFFS, choose=(HILL,))
    assert query.with_set("zoom=1") == replace(query, zoom=1)
    assert query.with_set("within=250").page == 1
    # Another place is a new search, that keeps what is ticked.
    assert query.with_set("q=Bo%2C+Sierra+Leone") == Query("Bo, Sierra Leone", choose=(HILL,))
    assert query.toggled(COFFS).choose == (HILL, COFFS) and query.toggled(HILL).choose == ()


# ---- what is searched for ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "point"),
    [
        ("−30.30, 153.11", (-30.30, 153.11)),
        ("-30.3 153.11", (-30.3, 153.11)),
        ("30.30° S 153.11° E", (-30.30, 153.11)),
        ("40.7N, 74W", (40.7, -74.0)),
        ("91, 0", None),
        ("Coffs Harbour", None),
        ("12", None),
    ],
)
def test_coordinates(text, point):
    assert find_page.coordinates(text) == point


def test_a_point_is_written_as_it_is_read():
    assert find_page.point_text(-30.296, 153.1) == "−30.30, 153.10"
    assert find_page.coordinates(find_page.point_text(-30.296, -153.1)) == (-30.3, -153.1)


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("", "world"),
        ("Coffs Harbour", "near"),
        ("-30.3, 153.1", "near"),
        (COFFS.lower(), "one"),
        ("sierra leone", "country"),
        ("Roberts", "near"),  # a town too; the station's name comes after places
        ("upper creek", "names"),
        ("!!", "unknown"),
    ],
)
def test_what_the_text_is(db, table, text, kind):
    found = find_page.resolve(Query(text), table, find_page.countries(table))
    if text == "Roberts" and not places.find("Roberts"):
        kind = "names"
    assert found.kind == kind


def test_places_by_name_country_and_script():
    [first, *_] = places.find("Köln")
    assert (first.name, first.country) == ("Köln", "Germany") and places.find("cologne")[0] == first
    assert places.find("Bo, Sierra Leone")[0].country_code == "SL"
    illinois = places.find("Springfield, Illinois")
    assert {p.region for p in illinois} == {"Illinois"}
    assert places.find(illinois[0].full_name)[0] == illinois[0]
    assert places.find("Springfield", "US") and not places.find("Springfield", "FJ")
    assert places.find("") == places.find(" , ") == places.find("Qqqq") == []


# ---- what is found -----------------------------------------------------------------------


@pytest.mark.django_db
def test_near_a_place(table):
    page = search(table, "Coffs Harbour")
    assert ids(page) == [COFFS, HILL]
    assert page.heading == "2 stations" and "within 100 km" in page.note.replace(" km", " km")
    assert [row.years for row in page.rows] == ["1943–2020", "1957–1990"]
    assert page.rows[1].alt == "PR 1899 to 2002, TX 1957 to 1990, TN 1957 to 1990"
    # What the filter leaves out is counted.
    assert [a["text"] for a in page.also] == ["1 with a shorter record", "1 with rain only"]
    assert page.map.rings.count("M") == 1 and page.map.circle == find_map.CIRCLE
    assert page.nothing is None and page.years_label == "All three"


@pytest.mark.django_db
def test_shorter_records_and_rain_only(table):
    assert ids(search(table, "Coffs Harbour", show="short")) == [COFFS, SHORT, HILL]
    rain = search(table, "Coffs Harbour", show="rain")
    assert ids(rain) == [RAIN] and rain.rows[0].alt == "PR 1890 to 2020, no TX, no TN"
    assert rain.heading == "1 station with rain only" and rain.years_label == "Years of PR"
    assert rain.also[0] == {"set": "show=", "text": "2 with PR, TX and TN for 30 years or more"}
    # Asked for rain alone, those stations fit.
    page = search(table, "Coffs Harbour", must=("prcp",))
    assert set(ids(page)) == {COFFS, HILL, RAIN} and page.found.rain == 0


@pytest.mark.django_db
def test_nothing_near(table):
    page = search(table, "Bo, Sierra Leone")
    assert page.nothing.title.startswith("No station within 100") and page.nothing.wider == 250
    assert "Few records from Sierra Leone are public." in page.nothing.text
    assert "nor with shorter records or rain only" in page.nothing.text
    assert page.heading == "The nearest that fit" and len(page.rows) == find_page.NEAREST
    assert page.rows[0].id == MONROVIA and page.rows[0].name == "MONROVIA ROBERTS INTL, Liberia"
    assert not search(table, "Bo, Sierra Leone", within=500).nothing
    # Nothing that long anywhere: no table at all.
    assert search(table, "Bo, Sierra Leone", years=200).rows == []


@pytest.mark.django_db
def test_a_country_a_name_an_id_and_no_such_name(table):
    page = search(table, "Fiji")
    assert set(ids(page)) == {SUVA, TAVEUNI} and page.has_distance is False
    # Fiji lies on both sides of 180°: one small map, not one around the world.
    assert page.map.view.km < 2 and all(0 < pin.x < find_map.WIDTH for pin in page.map.pins)
    assert search(table, "Liberia", years=60).nothing.title == "No station in Liberia fits"
    # A country without a single station, so not in NOAA's list.
    assert search(table, "Sierra Leone").nothing.title == "No station in Sierra Leone fits"
    # A country without a single station, so not in NOAA's list.
    assert search(table, "Sierra Leone").nothing.title == "No station in Sierra Leone fits"
    assert ids(search(table, "airport", years=10)) == [SHORT]
    # An id is shown whatever the filter.
    page = search(table, RAIN)
    assert ids(page) == [RAIN] and page.years_label == "Years of PR"
    assert search(table, "qqqq").nothing.title == "No place or station is called “qqqq”"
    assert search(table, "!!").rows == []


@pytest.mark.django_db
def test_pages_of_the_list(noaa):
    many = [
        (f"USC000{n:05d}", f"TOWN {n}", -30.3 + n / 1000, 153.1, years(1950, 2020))
        for n in range(30)
    ]
    noaa.files |= lists(many, "US United States\n")
    keep_list()
    table = service.stations().table
    first, last = (search(table, "-30.3, 153.1", page=n) for n in (1, 9))
    assert (first.first, first.last, first.total, first.previous, first.next) == (1, 12, 30, 0, 2)
    assert (last.first, last.last, last.previous, last.next) == (25, 30, 2, 0)
    assert "Smaller dots: those on its other pages." in first.map_key


@pytest.mark.django_db
def test_the_world(table):
    world = find_page.world(Query(), table)
    assert world.count == 5 and world is find_page.world(Query(), table)
    assert find_page.world(Query(years=70), table).count == 1


def test_squares_side_by_side_are_one_shape():
    # Three squares in a row, then one at each edge of the map.
    path = find_map.world_squares([0.1] * 3 + [10, 10], [0.1, 1.6, 3.0, -179.9, 179.9])
    assert sorted(re.findall(r"h(\d+)v", path)) == ["12", "4", "4"]
    assert path.count("M") == 3


def test_very_many_marks_are_thinned_everywhere():
    view = find_map.around(0, 0, 100)
    lat, lon = (a.ravel() for a in np.mgrid[-1:1:200j, -1:1:200j])
    path = find_map.dots(view, lat, lon)
    xs = [float(m) for m in re.findall(r"M([\d.]+) ", path)]
    assert path.count("M") <= find_map.MOST_MARKS and max(xs) - min(xs) > 300


# ---- a record ----------------------------------------------------------------------------


def fetched(tmp_path, missing, first, last, flagged=0):
    source = tmp_path / "x.source.json"
    source.write_text(json.dumps({"source": {"failed_checks_read_as_missing": {"prcp": flagged}}}))
    return service.Fetched(
        COFFS, "COFFS", -30.3, 153.1, 5.0, dt.date(first, 3, 1), dt.date(last, 5, 1),
        dt.date(2026, 12, 22), False, source, source, missing,
    )  # fmt: skip


def test_a_record_against_the_base_period(tmp_path):
    span = range(1960, 2011)
    full = {y: 15 for y in span}
    record = find_page.record(
        fetched(tmp_path, dict.fromkeys(("prcp", "tmax", "tmin"), full), 1960, 2010), (1971, 2000)
    )
    assert record.covers and "at least 30 of its 30 years" in record.verdict
    assert record.verdict.endswith("for PR, TX and TN.")
    assert record.good.count("M") == 153 and record.poor == ""
    assert record.years == ["30 of 30"] * 3 and record.days == ["95.8%"] * 3
    assert record.checks == "No value failed NOAA's own checks."


def test_a_record_that_covers_part(tmp_path):
    span = range(1960, 2011)
    rain = {y: 16 if y < 1981 else 0 for y in span}
    none = {y: 366 if y % 4 == 0 else 365 for y in span}
    record = find_page.record(
        fetched(tmp_path, {"prcp": rain, "tmax": none, "tmin": none}, 1960, 2010, flagged=1),
        (1971, 2000),
    )
    assert not record.covers and "PR 20 of its 30 years" in record.verdict
    assert record.verdict.endswith("It has no TX or TN.")
    assert record.poor.count("M") == 21 and record.checks.startswith("1 value failed")
    late = {y: 0 for y in range(2005, 2011)}
    record = find_page.record(
        fetched(tmp_path, dict.fromkeys(("prcp", "tmax", "tmin"), late), 2005, 2010), (1971, 2000)
    )
    assert record.verdict.startswith("Does not cover the base period") and record.days[0] == "0.0%"


# ---- the page ----------------------------------------------------------------------------


def text_of(response) -> str:
    text = re.sub(r"<script.*?</script>|<[^>]+>", " ", response.content.decode(), flags=re.S)
    return " ".join(text.replace("&#x27;", "'").replace(" ", " ").split())


@pytest.mark.django_db
def test_the_page_asks_noaa_for_nothing(table, noaa, client):
    noaa.asked.clear()
    page = text_of(client.get("/add/find"))
    assert "5 stations have PR, TX and TN for 30 years or more" in page
    assert "Source: GHCN-Daily, NOAA. List of" in page and "GeoNames" in page
    page = text_of(client.get(f"/add/find?q=Coffs+Harbour&station={COFFS}&choose={HILL}"))
    assert "2 stations · within 100 km of Coffs Harbour, nearest first" in page
    assert "1 station chosen: HILL'S P.O. (OLD)." in page and "Get 1 record" in page
    assert "Get the record to see its gaps." in page  # opened by an address, not by the user
    assert noaa.asked == [] and not Job.objects.exists() and not Workspace.objects.exists()


@pytest.mark.django_db
def test_the_form_is_answered_with_an_address(table, client):
    typed = {"q": "Coffs Harbour", "within": "250", "must": ["prcp", "tmax"], "years": "20"}
    sent = {**typed, "state": "q=Suva&page=2", "choose": [COFFS], "csrfmiddlewaretoken": "secret"}
    response = client.post("/add/find", sent)
    where = "q=Coffs+Harbour&within=250&must=prcp&must=tmax&years=20"
    assert response.url == f"/add/find?{where}&choose={COFFS}"
    # A button leaves what is typed but not searched for.
    response = client.post("/add/find", {**sent, "set": "zoom=1"})
    assert response.url == f"/add/find?q=Suva&page=2&zoom=1&choose={COFFS}#map"
    response = client.post("/add/find", {**sent, "toggle": COFFS})
    assert response.url == "/add/find?q=Suva&page=2#record"
    # Get started's field.
    assert 'action="/add/find" role="search"' in client.get("/add/").content.decode()


@pytest.mark.django_db
def test_ticked_on_another_page_stays_ticked(table, client):
    page = client.get(f"/add/find?q=Suva&choose={COFFS}").content.decode()
    assert "Also chosen, not on this page of the list" in page
    assert re.search(rf'name="choose" value="{COFFS}" checked', page)


@pytest.mark.django_db
def test_the_first_list_is_downloaded_when_asked(noaa, client, settings):
    page = text_of(client.get("/add/find?q=Suva"))
    assert "Download the list of stations first" in page and "Within" not in page
    response = client.post("/add/find/get", {"state": "q=Suva", "intent": "list"})
    assert response.url == "/add/find?q=Suva"
    assert "Downloading the list of stations" in text_of(client.get(response.url))
    poll = {"headers": {"HX-Request": "true", "HX-Target": "find-list"}}
    assert "HX-Refresh" not in client.get(response.url, **poll)
    run_next()
    assert client.get(response.url, **poll)["HX-Refresh"] == "true"
    assert "SUVA" in text_of(client.get(response.url))
    # A month later it is offered again; before that, not.
    assert "Download a new one" not in text_of(client.get("/add/find"))
    then = time.time() - 31 * 86400
    os.utime(cache.list_file(), (then, then))
    assert "Download a new one (48 MB)" in text_of(client.get("/add/find"))


@pytest.mark.django_db
def test_the_hosted_site_downloads_the_list_by_itself(client, settings):
    settings.IS_HOSTED = True
    page = text_of(client.get("/add/find"))
    assert "The list of stations is not here yet" in page and "Download the list" not in page


def open_station(client, station, state="q=Coffs+Harbour"):
    return client.post("/add/find/get", {"state": state, "open": station}).url


@pytest.mark.django_db
def test_opening_a_station_shows_its_gaps(table, client):
    url = open_station(client, HILL)
    assert url == f"/add/find?q=Coffs+Harbour&station={HILL}#record"
    page = client.get(url).content.decode()
    assert "Getting the record from NOAA" in page and 'hx-select="#record-body"' in page
    run_next()
    page = client.get(url)
    assert "Covers part of the base period: PR 30, TX 14, TN 14 of its 30 years" in text_of(page)
    assert "1 value failed NOAA's own checks and will be read as missing." in text_of(page)
    assert "hx-select" not in page.content.decode()
    # Opened again, it is the same download.
    assert open_station(client, HILL) == url and Job.objects.count() == 1
    assert "no station" in text_of(client.get(open_station(client, "ASN00000000"), follow=True))


@pytest.mark.django_db
def test_when_noaa_cannot_be_reached(table, noaa, client):
    noaa.down = True
    url = open_station(client, COFFS)
    run_next()
    page = text_of(client.get(url))
    assert "NOAA's server can't be reached. You can search the list of" in page
    assert "This record hasn't been fetched before" in page and "Try again" in page
    Job.objects.update(finished_at=dt.datetime(2026, 1, 1, tzinfo=dt.UTC))
    assert not service.server_down()


@pytest.mark.django_db
def test_an_old_copy_says_so(table, noaa, client):
    open_station(client, COFFS)
    run_next()
    Job.objects.all().delete()
    for path in (cache.folder() / "records").iterdir():
        os.utime(path, (time.time() - 3 * 86400,) * 2)
    noaa.down = True
    url = open_station(client, COFFS)
    run_next()
    assert "This is the record as it was on" in text_of(client.get(url))
    review = get_records(client, COFFS)
    assert "this is the record as it was on" in text_of(client.get(review))


# ---- into a workspace --------------------------------------------------------------------


def get_records(client, *stations, at="/add/find/get"):
    response = client.post(at, {"state": "q=Coffs+Harbour", "choose": stations, "intent": "get"})
    if Job.objects.filter(kind="station-fetch", status=Status.QUEUED).exists():
        run_next()
    return response.url


def add(client, review):
    return client.post(review, {"intent": "add"})


def shown(client, station) -> str:
    return text_of(client.get(station.url("qc")))


@pytest.mark.django_db
def test_from_a_search_to_a_station(table, client):
    review = get_records(client, COFFS)
    page = text_of(client.get(review))
    assert f"GHCN-Daily {COFFS}" in page and "1 station is from GHCN-Daily, NOAA, fetched" in page
    response = add(client, review)
    station = Station.objects.get()
    assert response.url == station.url("qc") and station.station_name == "COFFS HARBOUR MO"
    assert (station.latitude, station.longitude) == (-30.3107, 153.1187)
    source = station.origin["archive"]["source"]
    assert source["station"] == COFFS and source["url"].endswith(f"{COFFS}.csv")
    today = dt.date.today()
    named = f"GHCN-Daily {COFFS}, {today.day} {today:%b %Y}"
    assert named in shown(client, station)


@pytest.mark.django_db
def test_several_stations_join_a_workspace(table, client):
    client.post("/add/sample")
    space = Workspace.objects.get()
    review = get_records(client, COFFS, HILL, at=f"/w/{space.pk}/add/find/get")
    assert review.startswith(f"/w/{space.pk}/add/")
    page = client.get(review)
    # A name in the characters a station's name can have.
    assert (
        'value="HILL S P.O. (OLD)"' in page.content.decode()
        and "TX TN 14 of 30 base years" in text_of(page)
    )
    # More stations join those waiting, and what was typed stays.
    run = BatchRun.objects.get()
    client.post(
        review, {"intent": "check", "file-0": next(iter(run.report["files"])), "name-0": "Coffs"}
    )
    assert add(client, review).url == space.get_absolute_url()
    stations = {s.station_name: s for s in space.stations.all()}
    assert set(stations) == {"Sydney Observatory Hill", "Coffs", "HILL S P.O. (OLD)"}
    assert stations["Coffs"].origin["archive"]["source"]["station"] == COFFS
    assert "archive" not in (stations["Sydney Observatory Hill"].origin or {})


@pytest.mark.django_db
def test_while_the_records_come(table, client, noaa):
    response = client.post("/add/find/get", {"state": "", "choose": [COFFS], "intent": "get"})
    review = response.url
    run = BatchRun.objects.get()
    page = client.get(review)
    assert (
        "Getting 1 record from NOAA" in text_of(page)
        and 'id="add-fetching"' in page.content.decode()
    )
    poll = {"headers": {"HX-Request": "true", "HX-Target": "add-fetching"}}
    assert "HX-Refresh" not in client.get(review, **poll)
    # Adding waits for them, and so does a second choice for the same table.
    assert add(client, review).url == review and not Station.objects.exists()
    again = client.post(f"{review}find/get", {"state": "", "choose": [HILL], "intent": "get"})
    assert again.url == review and Job.objects.count() == 1
    run_next()
    assert client.get(review, **poll)["HX-Refresh"] == "true"
    run.refresh_from_db()
    assert "fetch" not in run.report and len(run.report["files"]) == 1
    # A second choice joins the table.
    get_records(client, HILL, at=f"{review}find/get")
    client.get(review)
    run.refresh_from_db()
    assert len(run.report["files"]) == 2


@pytest.mark.django_db
def test_cancel_stops_the_download(table, client):
    client.post("/add/find/get", {"state": "", "choose": [COFFS], "intent": "get"})
    run = BatchRun.objects.get()
    client.post(f"/w/{run.workspace_id}/add/{run.pk}/", {"intent": "cancel"})
    assert Job.objects.get().status == Status.CANCELLED and not BatchRun.objects.exists()


@pytest.mark.django_db
def test_a_record_that_does_not_come(table, noaa, client):
    del noaa.files[f"{HILL}.csv"]
    page = text_of(client.get(get_records(client, COFFS, HILL)))
    assert f"NOAA's archive has no station {HILL}." in page and "1 station read" in page
    noaa.down = True
    runners._paused_until = float("-inf")
    page = text_of(client.get(get_records(client, SUVA)))
    assert "NOAA's server is not answering just now" in page


@pytest.mark.django_db
def test_nothing_or_too_much_chosen(table, client):
    response = client.post("/add/find/get", {"state": "", "intent": "get"})
    assert "Choose at least one station." in text_of(client.get(response.url))
    assert not Workspace.objects.exists() and not Job.objects.exists()
    assert client.get("/add/find/get").url == "/add/find"


@pytest.mark.django_db
def test_only_the_owner_finds_for_a_workspace(table, client):
    space = Workspace.objects.create(owner="someone-else")
    run = BatchRun.objects.create(owner="someone-else", workspace=space)
    for path in (f"/w/{space.pk}/add/find", f"/w/{space.pk}/add/{run.pk}/find"):
        assert client.get(path).status_code == 404
        assert client.post(f"{path}/get", {"choose": COFFS}).status_code == 404
    assert not Job.objects.exists()


# ---- where a station's data are from -----------------------------------------------------


@pytest.fixture
def station(table, client):
    review = get_records(client, COFFS)
    client.get(review)
    add(client, review)
    return Station.objects.get()


@pytest.mark.django_db
def test_the_workspace_file_keeps_the_source(station, client):
    response = client.get(f"/w/{station.workspace_id}/workspace.zip")
    data = b"".join(response.streaming_content)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        saved = json.loads(z.read("workspace.json"))["stations"][0]
        run = json.loads(z.read("climpact_run.json"))["stations"][0]
    assert saved["source"] == station.origin["archive"]["source"]
    assert run["source"] == {
        k: saved["source"][k] for k in ("dataset", "station", "downloaded", "url", "sha256")
    }
    upload = io.BytesIO(data)
    upload.name = "climpact_workspace.zip"
    client.post("/w/open/", {"file": upload})
    opened = Station.objects.exclude(pk=station.pk).get()
    assert opened.origin["archive"] == station.origin["archive"]


@pytest.mark.django_db
def test_a_copy_keeps_the_source_and_a_new_file_does_not(station, client):
    from climpact_web.stations import archive_files

    client.post(station.url("copy"), {"target": "new"})
    copy = Station.objects.exclude(pk=station.pk).get()
    assert archive_files.source_of(copy) == station.origin["archive"]["source"]
    copy.save_station_text(copy.station_file.read_text().replace("25.5", "26.5", 1))
    assert archive_files.source_of(copy) == {}


@pytest.mark.django_db
def test_the_methods_text_cites_the_data(station):
    from climpact_web.stations import archive_files, workspace_files

    source = archive_files.record_of(station.origin["archive"]["source"])
    record = {
        "software": "climpact 0.3.0 (…)",
        "base_period": [1971, 2000],
        "index_settings": "ET-SCI defaults",
        "stations": [{"folder": "a", "source": source}, {"folder": "b"}],
    }
    text = workspace_files.methods_text(record)
    assert "The daily data of 1 station are from GHCN-Daily, NOAA: Menne" in text
    assert "10.7289/V5D21VHZ" in text and dt.date.today().isoformat() in text
    del record["stations"][0]["source"]
    assert "GHCN" not in workspace_files.methods_text(record)
