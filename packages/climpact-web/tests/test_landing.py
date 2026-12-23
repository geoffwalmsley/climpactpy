"""The landing page (#475): it leads into Explore. The page and the stations it offers
(``core/landing.py``), and the addresses its search uses (``explore:go``,
``explore:suggest``). NOAA is a server on this computer (noaa_server.py)."""

import json
import re

import pytest
from django.test import override_settings
from noaa_server import COFFS, COUNTRIES, HILL, MONROVIA, STATIONS, forget, keep_list, lists, serve

from climpact_web.core import landing
from climpact_web.explore import service

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def noaa(settings, tmp_path, monkeypatch):
    settings.MEDIA_ROOT = tmp_path / "media"
    forget(monkeypatch)
    with serve(monkeypatch) as server:
        server.files = lists(STATIONS, COUNTRIES)
        yield server


def page(client) -> str:
    response = client.get("/")
    assert response.status_code == 200
    return response.content.decode()


# ---- the page --------------------------------------------------------------------------


def test_the_page_leads_into_explore(client):
    html = page(client)
    assert "<title>Climpact: how has the climate changed in your town?</title>" in html
    assert '<h1 class="home-hero__title" id="home-title">' in html
    # One search, a form that works without JavaScript: it goes to the station for what
    # was typed.
    form = re.search(r'<form class="home-search".*?</form>', html, re.S).group(0)
    assert 'method="get" action="/explore/go" role="search"' in form
    assert re.search(r'<input type="search" name="q" [^>]*role="combobox"', form)
    assert re.search(r'<button type="submit"[^>]*>Show me</button>', form)
    assert 'data-suggest="/explore/suggest.json"' in html
    # Beside it: a place near the visitor (filled in by js/home.js), a station at random
    # and the map.
    ways = re.search(r'<p class="home-ways">.*?</p>', html, re.S).group(0)
    links = re.findall(r'<a class="home-chip" href="([^"]+)"', ways)
    assert links == ["/explore/go", "/explore/go?any=1", "/explore/"]
    assert re.search(r'<a class="home-chip" href="/explore/go" data-near hidden>', ways)
    assert "Surprise me" in ways and "Open the world map" in ways
    assert "/static/climpact_web/css/home.css" in html
    assert "/static/climpact_web/js/home.js" in html


def test_the_page_offers_stations_to_start_with(client):
    html = page(client)
    cards = re.findall(r'<a class="home-card" href="([^"]+)">(.*?)</a>', html, re.S)
    assert [url for url, _ in cards] == [
        f"/explore/?station={station['id']}" for station in landing.cards()
    ]
    assert len(cards) == landing.CARDS == 4
    _, first = cards[0]
    assert '<h3 class="home-card__name">New York</h3>' in first
    assert "Central Park, United States" in first
    assert re.search(r"\+\d\.\d&nbsp;<small>°C</small>", first)
    assert re.search(r"\d{4}–\d{4}, against 1961–1990", first)
    assert "Daily records since 1870" in first  # a year: no thousands separator
    # Its stripes are an SVG without a style of its own (the policy forbids them): a line
    # for each year, coloured by an attribute.
    assert re.search(r'<svg class="home-card__stripes" viewBox="0 0 \d+ 1"', first)
    assert re.search(r'<path stroke="#[0-9a-f]{6}" d="M\d+\.5 0v1', first)
    # The same stations are marked on the picture of the map: each mark a link.
    marks = re.findall(r'<a class="home-mark" href="([^"]+)" aria-label="([^"]+)"', html)
    assert sorted(url.rsplit("=", 1)[1] for url, _ in marks) == sorted(landing.MARKS)
    assert all(re.fullmatch(r".+: [+−]\d\.\d °C", label) for _, label in marks)


def test_the_page_has_no_style_of_its_own(client):
    """The Content-Security-Policy allows no inline style (#165): the stripes and the marks
    are drawn with SVG attributes."""
    html = page(client)
    main = html[html.index('<div class="home"') :]
    assert not re.search(r"\sstyle=|<style", main)


def test_the_second_path_is_a_workspace(client):
    html = page(client)
    work = re.search(r'<section class="home-work".*?</section>', html, re.S).group(0)
    assert "Do your own analysis" in work
    paths = re.findall(r'<article class="home-path".*?</article>', work, re.S)
    assert len(paths) == 2
    public, own = paths
    # Public records come first: nobody needs data of their own.
    assert "No data needed" in public and "Use public records" in public
    assert re.search(r'<a class="home-button home-button--accent" href="/add/find">', public)
    assert "Upload your own data" in own and "Your files stay on this computer." in own
    assert re.search(r'<a class="home-button home-button--line" href="/add/">', own)
    assert re.search(r'<a href="/station/sample\.txt" download>Download a template</a>', own)
    # Uploading is at the end of the header too, as on every page.
    header = re.search(r"<header.*?</header>", html, re.S).group(0)
    assert re.search(
        r'<a href="/add/"[^>]*site-header__start[^>]*>.*?Upload your data', header, re.S
    )
    # The example is one click: a POST, as loading it makes a workspace.
    assert re.search(
        r'<form method="post" action="/add/sample">.*?name="show" value="indices".*?'
        r"Or open the example: Sydney, 1936–2015",
        work,
        re.S,
    )


def test_every_page_has_upload_in_its_header(client):
    """#475: "Upload your data" ends the header of every page that has one, and is a link
    of the phone's menu; Add stations, where it leads, leaves it out."""
    for address in ("/w/", "/help/", "/add/find", "/no-such-page/"):
        header = re.search(r"<header.*?</header>", client.get(address).content.decode(), re.S)
        assert len(re.findall(r'<a href="/add/"', header.group(0))) == 2, address
        assert header.group(0).count("Upload your data") == 2, address
    header = re.search(r"<header.*?</header>", client.get("/add/").content.decode(), re.S)
    assert "Upload your data" not in header.group(0)


def test_the_page_states_the_facts(client):
    html = page(client)
    facts = re.search(r'<section class="home-facts".*?</section>', html, re.S).group(0)
    assert "<dt>80</dt>" in facts and 'href="/help/indices/"' in facts
    assert "of 1,921 files identical to Climpact for R 3.4.3, character for character" in facts
    assert "<dt>0</dt>" in facts and "files sent anywhere" in facts  # this copy is local
    assert "pip install" not in facts


def test_the_page_counts_the_stations_once_the_list_is_here(client, db):
    html = page(client)
    assert "Weather stations around the world · 30 years or more of daily records" in html
    assert "Choose stations from NOAA's public archive." in html
    keep_list()
    html = page(client)
    assert "5 weather stations · daily records back to 1943" in html
    assert "Choose any of the 5 stations." in html


@override_settings(IS_HOSTED=True)
def test_the_hosted_page_says_who_can_open_a_workspace(client):
    html = page(client)
    assert "Only this browser can open your workspace." in html
    assert "Your files stay on this computer." not in html
    assert "<dt><code>pip install climpact-web</code></dt>" in html


def test_the_search_script_has_its_words(client):
    html = page(client)
    words = json.loads(re.search(r'<script id="home-strings"[^>]*>(.*?)</script>', html).group(1))
    assert words == {
        "places": "Places",
        "stations": "Stations",
        "years": "%s years",
        "results": "Towns and stations",
        "nothing": "Nothing found",
        "near": "Near you: %s",
    }


# ---- the stations it offers --------------------------------------------------------------


def test_the_bundled_stations_say_how_much_they_have_warmed():
    stations = json.loads(landing.DATA.read_text(encoding="utf-8"))["stations"]
    assert len(stations) >= landing.CARDS + 3  # the cards, and three for the picture of picks
    assert len({station["id"] for station in stations}) == len(stations)
    assert set(landing.MARKS) <= {station["id"] for station in stations}
    for station in stations:
        assert re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}", station["id"])
        assert -90 <= station["lat"] <= 90 and -180 <= station["lon"] <= 180
        assert isinstance(station["change"], float) and station["baseline"] == [1961, 1990]
        # A stripe for each year of the record: a colour of the sixteen, or none.
        assert re.fullmatch(r"[0-9a-f-]+", station["stripes"])
        assert len(station["stripes"]) == station["recent"][1] - station["first"] + 1
        assert station["recent"][1] - station["recent"][0] == 9


def test_stations_are_written_for_the_page():
    new_york = landing.cards()[0]
    assert new_york["url"] == "/explore/?station=USW00094728"
    assert re.fullmatch(r"\+\d\.\d", new_york["change"])
    assert new_york["baseline"] == "1961–1990"
    assert [name for name, _, _ in landing.picks()] == ["Dublin", "Madrid", "Stockholm"]
    assert [picked for _, _, picked in landing.picks()] == [True, True, False]
    assert all(years > 100 for _, years, _ in landing.picks())
    # A mark is inside the picture, with room for its name over it.
    width, height = landing.MAP_SIZE
    for station in landing.marks():
        assert 40 < station["px"] < width - 40 and 30 < station["label_y"] < station["py"]


def test_stripes_are_a_line_for_each_year_with_a_value():
    stripes = landing._stripes("0f-0")
    assert stripes["years"] == 4
    assert stripes["paths"] == [
        {"colour": landing.STRIPES[0], "d": "M0.5 0v1M3.5 0v1"},
        {"colour": landing.STRIPES[15], "d": "M1.5 0v1"},
    ]


def test_a_place_is_put_on_the_picture_as_explore_draws_it():
    assert landing.map_point(0, 12)[0] == pytest.approx(0.5)  # the picture's centre
    north, south = landing.map_point(74, 12)[1], landing.map_point(-58, 12)[1]
    assert (north, south) == (pytest.approx(0), pytest.approx(1))  # the world without the ice
    # The map wraps: a place past 180° from the centre is on the nearer side.
    assert landing.map_point(0, -170)[0] > landing.map_point(0, 170)[0] > 0.5
    assert landing.map_point(0, -170, wrap=False)[0] < 0.5


# ---- the search: explore:go --------------------------------------------------------------


def where(client, query: str) -> str:
    response = client.get(f"/explore/go{query}")
    assert response.status_code == 302
    assert "no-cache" in response["Cache-Control"]
    return response["Location"]


def test_without_the_list_the_search_opens_the_page_that_says_so(client, db):
    assert where(client, "?q=monrovia") == "/explore/"
    assert client.get("/explore/suggest.json?q=monrovia").json() == {"places": [], "stations": []}


def test_what_is_typed_opens_a_station(client, db):
    keep_list()
    # A town: the station near it.
    assert where(client, "?q=Monrovia") == f"/explore/?station={MONROVIA}"
    assert where(client, "?q=%20monrov%20") == f"/explore/?station={MONROVIA}"  # as far as typed
    # A station's id, and a station's name that is no town's.
    assert where(client, f"?q={COFFS.lower()}") == f"/explore/?station={COFFS}"
    assert where(client, "?q=roberts+intl") == f"/explore/?station={MONROVIA}"
    # A place by where it is: what the page's "Near you" and its list of towns link to.
    assert where(client, "?lat=-30.3&lon=153.1") == f"/explore/?station={COFFS}"
    assert where(client, "?any=1").startswith("/explore/?station=")
    # Nothing found: the map's own search, with the words in it. Nothing asked: the map.
    assert where(client, "?q=zzqqxx+yy") == "/explore/?q=zzqqxx+yy"
    assert where(client, "") == "/explore/"
    assert where(client, "?lat=north&lon=1") == "/explore/"
    assert where(client, "?lat=95&lon=1") == "/explore/"
    assert client.post("/explore/go").status_code == 405


def test_the_station_for_a_place_is_the_one_that_says_most(client, db):
    keep_list()
    # Two stations are near Coffs Harbour: the longer record is shown,
    assert service.near(-30.45, 152.90) == COFFS  # though the other is where was asked
    # unless its kept summary cannot say how much it has warmed (too many gaps),
    gaps = {"version": service.VERSION, "temperature": {"change": None}}
    service.keep_summary(COFFS, gaps)
    assert service.near(-30.3, 153.1) == HILL
    # and one whose summary can say comes before one nobody has opened.
    forget_summaries()
    service.keep_summary(HILL, {"version": service.VERSION, "temperature": {"change": 0.6}})
    assert service.near(-30.3, 153.1) == HILL
    # Where no station is near, the nearest of all.
    forget_summaries()
    service.keep_summary(HILL, gaps)
    assert service.near(-33.9, 151.2) == HILL  # Sydney, 400 km away: whatever it says


def forget_summaries():
    for file in service.folder().glob("*.json"):
        file.unlink()


def test_stations_are_found_by_name(client, db):
    assert service.named("coffs") == []  # no list yet
    keep_list()
    found = service.named("coffs")
    assert found == [{"id": COFFS, "name": "Coffs Harbour Mo", "country": "Australia", "years": 78}]
    assert [station["id"] for station in service.named("harbour mo")] == [COFFS]  # a word of it
    assert service.named("c") == [] and service.named("nowhere at all") == []
    # A name that starts with the words comes before one that has them further in.
    assert [s["name"] for s in service.named("ta")] == ["Taveuni"]
    assert service.surprise() in service.map_stations()["id"]


def test_the_search_lists_towns_and_stations_as_they_are_typed(client, db):
    keep_list()
    found = client.get("/explore/suggest.json?q=monrov").json()
    assert found["places"][0]["name"].startswith("Monrovia")
    assert re.fullmatch(
        r"/explore/go\?lat=-?\d+\.\d{3}&lon=-?\d+\.\d{3}", found["places"][0]["url"]
    )
    assert found["stations"] == [
        {
            "name": "Monrovia Roberts INTL",
            "country": "Liberia",
            "years": 48,
            "url": f"/explore/?station={MONROVIA}",
        }
    ]
    assert client.get("/explore/suggest.json?q=m").json() == {"places": [], "stations": []}
    assert client.get("/explore/suggest.json").json() == {"places": [], "stations": []}
    assert client.post("/explore/suggest.json").status_code == 405


def test_a_time_zone_names_a_place_near_the_visitor(client, db):
    keep_list()
    near = client.get("/explore/suggest.json?zone=Africa/Monrovia").json()["near"]
    assert near["name"].startswith("Monrovia")
    assert where(client, near["url"].removeprefix("/explore/go")) == f"/explore/?station={MONROVIA}"
    # Two words, and a zone that names no town.
    assert (
        client.get("/explore/suggest.json?zone=America/New_York")
        .json()["near"]["name"]
        .startswith("New York")
    )
    for zone in ("UTC", "Etc/GMT-3", "Nowhere/Zzqqxx", "x" * 80 + "/Sydney"):
        assert client.get(f"/explore/suggest.json?zone={zone}").json() == {"near": None}
