"""Public station archives: climpact.sources.ghcn and `climpact stations`. No test uses the
network: NOAA's files are made here, except one year of Oxford (data/ghcn_oxford.csv, real)."""

import datetime as dt
import http.server
import json
import os
import threading
import time
from pathlib import Path

import pytest

from climpact.cli import main
from climpact.io.station import read_station_file
from climpact.sources import ghcn

OXFORD = Path(__file__).parent / "data" / "ghcn_oxford.csv"
REFERENCE = Path(__file__).parents[3] / "reference" / "input" / "oxford_1961-2020.txt"

_STATIONS = [
    # id, lat, lon, elevation, state, name, {element: years}
    ("UK000056225", 51.7667, -1.2667, 63.0, "", "OXFORD",
     {"PRCP": (1827, 2026), "TMAX": (1853, 2026), "TMIN": (1860, 2020), "SNWD": (1959, 2026)}),
    ("USC00186785", 38.7, -76.1667, 3.0, "MD", "OXFORD",
     {"PRCP": (1937, 1954), "TMAX": (1937, 1954), "TMIN": (1937, 1954)}),
    ("ET000063450", 9.033, 38.75, 2354.0, "", "ADDIS ABABA-BOLE",
     {"PRCP": (1957, 2025), "TMAX": (1957, 2025), "TMIN": (1957, 2025)}),
    ("ET000063474", 7.133, 40.0, -999.9, "", "ROBE/BALE", {"PRCP": (1962, 1988)}),
    ("UKE00000001", 51.76, -1.26, 60.0, "", "NA", {"TMAX": (1960, 1970), "TMIN": (1980, 1990)}),
    ("GI000000001", 36.15, -5.35, 5.0, "", "GIBRALTAR", {"PRCP": (1900, 2000)}),
    ("UKE00000002", 50.0, 0.0, 60.0, "", "SNOW ONLY", {"SNWD": (1960, 1970)}),
]  # fmt: skip
_COUNTRIES = "ET Ethiopia\nGI Gibraltar [United Kingdom] \nUK United Kingdom \nUS United States \n"


def _files() -> dict[str, str]:
    stations = "".join(
        f"{id_:11s} {lat:8.4f} {lon:9.4f} {elevation:6.1f} {state:2s} {name:30s} {'':3s} {'':3s} "
        f"{'':5s}\n"
        for id_, lat, lon, elevation, state, name, _ in _STATIONS
    )
    inventory = "".join(
        f"{id_:11s} {lat:8.4f} {lon:9.4f} {element} {first} {last}\n"
        for id_, lat, lon, _, _, _, elements in _STATIONS
        for element, (first, last) in elements.items()
    )
    return {
        "ghcnd-stations.txt": stations,
        "ghcnd-inventory.txt": inventory,
        "ghcnd-countries.txt": _COUNTRIES,
        "UK000056225.csv": OXFORD.read_text(),
    }


class Noaa:
    """NOAA's server: its files, what was asked for, and whether it can be reached."""

    def __init__(self) -> None:
        self.files = _files()
        self.asked: list[str] = []
        self.offline = False

    def fetch(self, url: str, path: Path) -> None:
        name = url.rpartition("/")[2]
        self.asked.append(name)
        if self.offline:
            raise ghcn.SourceError("NOAA's server can't be reached (no route)")
        if name not in self.files:
            raise ghcn._NotFound(f"{url} does not exist")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.files[name])


@pytest.fixture
def noaa(tmp_path, monkeypatch):
    server = Noaa()
    monkeypatch.setenv("CLIMPACT_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(ghcn, "fetch", server.fetch)
    return server


@pytest.fixture
def table(noaa):
    return ghcn.get_station_list().table


def _age(path: Path, days: int) -> None:
    then = time.time() - days * 86400
    os.utime(path, (then, then))


# ---- the station list --------------------------------------------------------------------


def test_the_list_has_each_station_with_rain_or_temperature(table):
    assert list(table["id"]) == [s[0] for s in _STATIONS if s[5] != "SNOW ONLY"]
    oxford = table.iloc[0]
    assert (oxford["name"], oxford["country"]) == ("OXFORD", "United Kingdom")
    assert (oxford["lat"], oxford["lon"], oxford["elevation"]) == (51.7667, -1.2667, 63.0)
    assert (oxford["prcp_first"], oxford["tmin_last"]) == (1827, 2020)
    robe = table.set_index("id").loc["ET000063474"]
    assert robe[["elevation", "tmax_first", "tmin_last"]].isna().all()
    assert table.set_index("id").loc["UKE00000001", "name"] == "NA"  # a name, not missing


def test_the_list_is_kept_for_a_month(noaa, tmp_path):
    ghcn.get_station_list()
    ghcn.get_station_list()
    assert len(noaa.asked) == 3
    kept = tmp_path / "cache" / "ghcn" / "stations.csv.gz"
    assert [p.name for p in kept.parent.iterdir()] == [kept.name]  # NOAA's files are not kept
    _age(kept, 31)
    assert ghcn.get_station_list().downloaded == dt.date.today()
    assert len(noaa.asked) == 6
    ghcn.get_station_list(refresh=True)
    assert len(noaa.asked) == 9


def test_an_old_list_is_used_offline_and_says_so(noaa, tmp_path, capsys):
    ghcn.get_station_list()
    _age(tmp_path / "cache" / "ghcn" / "stations.csv.gz", 40)
    noaa.offline = True
    stations = ghcn.get_station_list()
    assert stations.downloaded == dt.date.today() - dt.timedelta(days=40)
    assert "can't be reached" in stations.problem and len(stations.table) == 6
    assert main(["stations", "search", "oxford"]) == 0
    assert f"Using the list of {stations.downloaded}" in capsys.readouterr().err


def test_offline_without_a_list(noaa, capsys):
    noaa.offline = True
    assert main(["stations", "search", "oxford"]) == 1
    assert "an internet connection is needed" in capsys.readouterr().err


def test_a_list_in_another_layout_is_refused(noaa):
    noaa.files["ghcnd-stations.txt"] = "<html>moved</html>\n"
    with pytest.raises(ghcn.SourceError, match="layout may have changed"):
        ghcn.get_station_list()


# ---- search ------------------------------------------------------------------------------


def _ids(found):
    return list(found["id"])


def test_search_by_name(table):
    assert _ids(ghcn.search(table, "oxford")) == ["UK000056225", "USC00186785"]
    assert _ids(ghcn.search(table, "bole addis")) == ["ET000063450"]
    assert _ids(ghcn.search(table, "uk000056225")) == ["UK000056225"]
    assert _ids(ghcn.search(table, "nowhere")) == []


def test_search_by_country(table):
    assert _ids(ghcn.search(table, country="ethiopia")) == ["ET000063450"]
    assert _ids(ghcn.search(table, country="ET")) == ["ET000063450"]
    # The exact name wins over the names that hold it.
    assert _ids(ghcn.search(table, country="United Kingdom")) == ["UK000056225"]
    with pytest.raises(ghcn.SourceError, match=r"several countries.*Gibraltar.*\(GI\)"):
        ghcn.search(table, country="united")
    with pytest.raises(ghcn.SourceError, match="no stations in a country"):
        ghcn.search(table, country="Atlantis")


def test_search_by_distance(table):
    found = ghcn.search(table, near=(9.0, 38.7), variables=("prcp",))
    assert _ids(found)[:2] == ["ET000063450", "ET000063474"]
    assert found["km"].iloc[0] == pytest.approx(6.6, abs=0.1)
    near = ghcn.search(table, near=(9.0, 38.7), within_km=100, variables=("prcp",))
    assert _ids(near) == ["ET000063450"]
    # Across the date line and to the other pole.
    assert ghcn.distance_km(0, 179.5, [0], [-179.5])[0] == pytest.approx(111.2, abs=0.1)
    assert ghcn.distance_km(90, 0, [-90], [123])[0] == pytest.approx(20015, abs=1)


def test_search_by_variables_and_years(table):
    rain = ghcn.search(table, variables=("prcp",))
    assert "ET000063474" in _ids(rain) and "ET000063474" not in _ids(ghcn.search(table))
    # The years that all the variables reach: tmin is from 1860 to 2020.
    oxford = ghcn.search(table, "UK000056225").iloc[0]
    assert (oxford["first"], oxford["last"]) == (1860, 2020)
    assert _ids(ghcn.search(table, years=(1961, 1990))) == ["UK000056225", "ET000063450"]
    assert _ids(ghcn.search(table, years=(1961, 2021))) == ["ET000063450"]
    assert _ids(ghcn.search(table, min_years=100)) == ["UK000056225"]
    # tmax and tmin that never overlap are not a record of both.
    assert "UKE00000001" not in _ids(ghcn.search(table, variables=("tmax", "tmin")))


# ---- a record ----------------------------------------------------------------------------


def test_a_record_gives_the_reference_file():
    """The same lines as the parity tests' input, which had 20 days that failed NOAA's checks."""
    record = ghcn.read_record(OXFORD)
    lines = ghcn.station_lines(record, dt.date(1981, 1, 1), dt.date(1981, 12, 31))
    reference = [x for x in REFERENCE.read_text().splitlines() if x.startswith("1981\t")]
    assert lines == reference and len(lines) == 365
    assert record.flagged.any(axis=1).sum() == 20
    assert (record.name, record.lat, record.lon) == ("OXFORD, UK", 51.7667, -1.2667)
    assert record.period == (dt.date(1981, 1, 1), dt.date(1981, 12, 31))


def test_days_outside_the_record_are_missing():
    record = ghcn.read_record(OXFORD)
    lines = ghcn.station_lines(record, dt.date(1980, 12, 31), dt.date(1981, 1, 1))
    assert lines == ["1980\t12\t31\t-99.9\t-99.9\t-99.9", "1981\t1\t1\t0.5\t10.7\t5.1"]
    share = ghcn.completeness(record, dt.date(1980, 1, 1), dt.date(1981, 12, 31))
    assert share["prcp"] == pytest.approx(365 / 731)


def test_a_record_is_downloaded_once_a_day(noaa, tmp_path):
    ghcn.get_record("UK000056225")
    ghcn.get_record("UK000056225")
    assert noaa.asked == ["UK000056225.csv"]
    noaa.offline = True
    assert ghcn.get_record("UK000056225").problem == ""
    _age(tmp_path / "cache" / "ghcn" / "records" / "UK000056225.csv", 2)
    record = ghcn.get_record("UK000056225")
    assert "can't be reached" in record.problem
    assert record.downloaded == dt.date.today() - dt.timedelta(days=2)


@pytest.mark.parametrize("bad", ["oxford", "../../secret", "UK00005622/", "UK000056225.csv"])
def test_an_id_is_checked_before_it_is_used(noaa, bad):
    with pytest.raises(ghcn.SourceError, match="is not a GHCN-Daily station id"):
        ghcn.get_record(bad)
    assert noaa.asked == []


def test_a_file_that_is_not_a_record_is_refused(tmp_path):
    path = tmp_path / "x.csv"
    path.write_text("a,b\n1,2\n")
    with pytest.raises(ghcn.SourceError, match="not one of NOAA's files"):
        ghcn.read_record(path)
    path.write_text("STATION,DATE\n")
    with pytest.raises(ghcn.SourceError, match="no data"):
        ghcn.read_record(path)


# ---- the command -------------------------------------------------------------------------


def test_search_command(noaa, capsys):
    assert main(["stations", "search", "oxford", "--limit", "1"]) == 0
    out = capsys.readouterr().out
    assert "UK000056225  OXFORD  United Kingdom  51.77  -1.27  1827-2026" in out
    assert "2 stations with rain, tmax, tmin; showing 1" in out and "USC00186785" not in out
    assert "GHCN-Daily, NOAA" in out
    assert main(["stations", "search", "--country", "ethiopia"]) == 0
    assert "1 more with rain but not both temperatures" in capsys.readouterr().out
    assert main(["stations", "search", "nowhere"]) == 1


@pytest.mark.parametrize(
    "args, message",
    [(["--within", "5"], "needs --near"), (["--near", "95", "0"], "is a latitude")],
)
def test_search_command_refuses(noaa, capsys, args, message):
    assert main(["stations", "search", *args]) == 1
    assert message in capsys.readouterr().err


def test_get_command_shows_how_complete_a_record_is(noaa, capsys, tmp_path):
    base = ["--base-start", "1981", "--base-end", "1982"]
    assert main(["stations", "get", "UK000056225", *base]) == 0
    out = capsys.readouterr().out
    assert "UK000056225 OXFORD, UK (51.7667, -1.2667, 63 m)" in out
    assert "1981-1982" in out and "50.0%" in out  # a year of the two
    assert "Nothing written" in out and "10.7289/V5D21VHZ" in out


def test_get_command_writes_a_station_file(noaa, capsys, tmp_path):
    out = tmp_path / "my stations"
    assert main(["stations", "get", "UK000056225", "XX000000000", "--out", str(out)]) == 1
    text = capsys.readouterr()
    assert "GHCN-Daily has no station XX000000000" in text.err
    assert f"climpact run '{out}/OXFORD_UK_UK000056225.txt' --lat 51.7667 --lon -1.2667" in text.out
    df = read_station_file(out / "OXFORD_UK_UK000056225.txt")
    assert len(df) == 365 and df["tmax"].iloc[0] == 10.7
    record = json.loads((out / "OXFORD_UK_UK000056225.source.json").read_text())
    source = record["source"]
    assert (source["station"], source["latitude"]) == ("UK000056225", 51.7667)
    assert source["downloaded"] == dt.date.today().isoformat()
    assert f"accessed {dt.date.today()}" in source["citation"]
    assert sum(source["failed_checks_read_as_missing"].values()) > 0


def test_get_command_with_years(noaa, capsys, tmp_path):
    args = ["stations", "get", "UK000056225", "--out", str(tmp_path)]
    # Whole years, but nothing after the last value.
    assert main([*args, "--start", "1980", "--end", "1990"]) == 0
    df = read_station_file(tmp_path / "OXFORD_UK_UK000056225.txt")
    assert (str(df["date"].iloc[0])[:10], str(df["date"].iloc[-1])[:10]) == (
        "1980-01-01",
        "1981-12-31",
    )
    assert main([*args, "--start", "1990"]) == 1
    assert "has values from 1981-01-01 to 1981-12-31 only" in capsys.readouterr().err


# ---- downloads ---------------------------------------------------------------------------


@pytest.fixture
def server():
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/missing":
                return self.send_error(404)
            if self.path == "/broken":
                return self.send_error(503)
            self.send_response(200)
            self.send_header("Content-Length", "100" if self.path == "/cut" else "4")
            self.end_headers()
            self.wfile.write(b"data")

        def log_message(self, *args):
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as running:
        threading.Thread(target=running.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{running.server_port}"
        running.shutdown()


def test_fetch(server, tmp_path):
    path = tmp_path / "new" / "x.csv"
    ghcn.fetch(f"{server}/ok", path)
    assert path.read_text() == "data"
    for name, message in (("cut", "stopped before the end|failed"), ("missing", "does not exist"),
                          ("broken", "answered 503")):  # fmt: skip
        with pytest.raises(ghcn.SourceError, match=message):
            ghcn.fetch(f"{server}/{name}", path)
        assert path.read_text() == "data"  # the kept copy stays
    assert [p.name for p in path.parent.iterdir()] == ["x.csv"]
    with pytest.raises(ghcn.SourceError, match="can't be reached"):
        ghcn.fetch("http://127.0.0.1:9/x", path)
