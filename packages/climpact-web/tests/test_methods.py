"""The methods text and its references (#414, stations/methods.py): only what
``climpact_run.json`` says, with its numbers, on Files and to download."""

import copy
import json
import re
import zipfile
from io import BytesIO

import pytest
from test_batch import media  # noqa: F401
from test_batch_workspace import finished_batch
from test_indices_results import finished_analysis

from climpact_web.stations import methods, workspace_files

RECORD = {
    "software": "climpact 0.3.0 (Python port of Climpact 3.4.3)",
    "created": "2026-12-24T01:02:03Z",
    "workspace": "Test",
    "base_period": [1971, 2000],
    "index_settings": "ET-SCI defaults",
    "settings": {
        "quality_thresholds": {
            "iqr_temp": 3.0,
            "iqr_prec": 5.0,
            "prec_max": 200.0,
            "temp_max": 50.0,
            "flatline_days": 5,
            "jump": 20.0,
        },
        "indices": {
            "wsdi_days": 1,
            "csdi_days": 1,
            "rx_days": 3,
            "txtn_days": 2,
            "hdd_base": 18.0,
            "cdd_base": 18.0,
            "gdd_base": 10.0,
            "rnnmm": 30.0,
            "spei_months": 24,
            "custom": {"variable": "TN", "operator": ">", "threshold": 0.0},
        },
        "break_detection": {
            "on": True,
            "methods": "pettitt,snht,pmf,pmt",
            "variables": "TX,TN,PRCP",
            "series": "annual,monthly",
            "level": 0.95,
            "min_years": 5,
            "station_history": "",
        },
    },
    "trend": workspace_files.TREND_METHOD,
    "stations": [
        {"name": "Sydney", "years": [1936, 2015], "variables": ["TX", "TN", "PR"], "folder": "a"},
        {"name": "Oxford", "years": [1853, 2020], "variables": ["TX", "TN", "PR"], "folder": "b"},
    ],
}


def record(**changes) -> dict:
    return copy.deepcopy(RECORD) | changes


def text(of: dict) -> str:
    return "\n".join(methods.paragraphs(of))


def keys(of: dict) -> set[str]:
    return {r.key for r in methods.references(of)}


def test_the_text_says_what_was_done():
    data, quality, indices, trends = methods.paragraphs(record())
    assert data == (
        "Daily maximum temperature (TX), minimum temperature (TN) and precipitation (PR) from "
        "2 stations were analysed: Sydney (1936–2015) and Oxford (1853–2020)."
    )
    assert "temperatures beyond ±50 °C" in quality and "above 200 mm" in quality
    assert "report values and change none" in quality
    assert (
        "Climpact for Python 0.3.0 (Walmsley; https://doi.org/10.5281/zenodo.25517932)" in indices
    )
    assert "base period 1971–2000" in indices and "settings are the ET-SCI defaults." in indices
    assert "at least 10 values and 70% of their years" in trends
    assert "%%" not in text(record())


def test_changing_a_setting_changes_the_text():
    before = text(record())
    changes = {
        "wsdi_days": (6, "WSDId with d = 6"),
        "csdi_days": (4, "CSDId with d = 4"),
        "rx_days": (7, "Rxdday with d = 7"),
        "txtn_days": (3, "TXdTNd and TXbdTNbd with d = 3"),
        "hdd_base": (15.5, "HDDheat from 15.5 °C"),
        "cdd_base": (22.0, "CDDcold from 22 °C"),
        "gdd_base": (5.0, "GDDgrow from 5 °C"),
        "rnnmm": (50.0, "Rnnmm with nn = 50 mm"),
        "spei_months": (36, "SPI and SPEI also over 36 months"),
        "custom": (
            {"variable": "PR", "operator": ">=", "threshold": 1.0},
            "a custom index of days with PR >= 1 mm",
        ),
    }
    assert set(changes) == set(RECORD["settings"]["indices"])
    for name, (value, words) in changes.items():
        of = record()
        of["settings"]["indices"][name] = value
        assert f"ET-SCI defaults except: {words}." in text(of), name
    for name, value in {
        "iqr_temp": 4.5,
        "iqr_prec": 7.0,
        "prec_max": 333.0,
        "temp_max": 55.0,
        "flatline_days": 9,
        "jump": 25.0,
    }.items():
        of = record()
        of["settings"]["quality_thresholds"][name] = value
        assert text(of) != before and f"{value:g}" in text(of), name
    assert "base period 1961–1990" in text(record(base_period=[1961, 1990]))


def test_only_what_was_done_is_named():
    """No break test without one, no temperature method for a rain gauge, no SPEI without
    all three variables; and a work is a reference exactly when the text cites it."""
    of = record()
    assert "breaks" not in text(of) and not keys(of) & {r.key for r in methods.BREAK_TESTS.values()}
    of["stations"][0]["breaks_tested"] = True
    assert "at 1 station were tested for breaks at the 95% level" in text(of)
    assert "No series was adjusted." in text(of)
    of["settings"]["break_detection"]["methods"] = "pettitt"
    assert {"pettitt1979nonparametric"} == keys(of) & {r.key for r in methods.BREAK_TESTS.values()}
    of["settings"]["break_detection"] = {"on": False}  # its old files are still there
    assert "breaks" not in text(of)

    rain = record()
    for station in rain["stations"]:
        station["variables"] = ["PR"]
    words = text(rain)
    assert words.startswith("Daily precipitation (PR) from 2 stations")
    for absent in ("temperature", "TN", "eatwave", "SPEI", "bootstrap"):
        assert absent not in words, absent
    assert "Drought is measured by SPI (McKee et al., 1993)." in words

    mixed = record()
    mixed["stations"][1]["variables"] = ["PR"]
    assert "Oxford has no TX or TN." in text(mixed)

    for each in (record(), rain, mixed):
        cited = text(each)
        for work in methods.references(each):
            assert work.short_authors in cited and work.dated in cited, work.key


def test_the_source_of_the_data_is_cited():
    of = record()
    assert "GHCN" not in text(of)
    of["stations"][0]["source"] = {"station": "ASN00066062", "downloaded": "2026-12-20"}
    assert "The data of 1 station are from GHCN-Daily, NOAA (Menne et al., 2012a, 2012b)" in text(
        of
    )
    assert "accessed 2026-12-20." in text(of)
    assert {"menne2012ghcn", "menne2012overview"} <= keys(of)
    of["stations"][1]["source"] = {"station": "UK000056225", "downloaded": "2026-12-22"}
    assert "The data are from GHCN-Daily" in text(of) and "accessed 2026-12-22." in text(of)


def test_many_stations_are_counted_and_own_settings_named():
    of = record()
    of["stations"] = [
        {"name": f"S{n}", "years": [1900 + n, 2000 + n], "folder": f"s{n}"} for n in range(12)
    ]
    assert "from 12 stations were analysed, with records between 1900 and 2011." in text(of)
    of["stations"][3]["own_index_settings"] = {"rx_days": 9}
    assert "Stations with values of their own: S3 (Rxdday with d = 9)." in text(of)
    for station in of["stations"]:
        station["own_index_settings"] = {"rx_days": 9}
    assert "12 stations have values of their own, which climpact_run.json lists." in text(of)


def test_the_notes_say_what_the_text_cannot():
    of = record()
    (only,) = methods.notes(of)
    assert only == "Say what you did about the values the quality checks reported."
    of["stations"][0]["results"] = "out of date: made before a change to the file"
    of["stations"].append({"name": "Gone", "years": [None, None], "results": "none (failed)"})
    _first, old, left_out = methods.notes(of)
    assert "The results of Sydney are from before your last change" in old
    assert "1 station without results is not in the text: Gone." == left_out
    assert "Gone" not in text(of) and "2 stations" in text(of)
    assert methods.paragraphs(record(stations=of["stations"][2:])) == []


def full() -> dict:
    """A record that cites everything."""
    of = record()
    of["stations"][0] |= {"breaks_tested": True, "source": {"downloaded": "2026-12-20"}}
    return of


def test_bibtex():
    works = methods.references(full())
    made = methods.bibtex(works)
    entries = re.findall(r"^@(\w+)\{([^,\s]+),\n(.*?)\n\}$", made, re.M | re.S)
    assert len(entries) == len(works) == len({key for _t, key, _f in entries}) == 16
    for _type, key, fields in entries:
        found = dict(re.findall(r"^  (\w+) = \{(.*)\},$", fields, re.M))
        assert len(found) == len(fields.splitlines()), key
        assert found["title"].startswith("{") and found["author"], key
        assert all(v.count("{") == v.count("}") for v in found.values()), key
    assert "author = {{The Climpact developers}}" in made
    assert "pages = {851--870}" in made and "version = {0.3.0}" in made


def test_ris():
    works = methods.references(full())
    made = methods.ris(works)
    assert made.count("\r\n") == made.count("\n")
    records = [r for r in made.split("ER  - \r\n") if r.strip()]
    assert len(records) == len(works)
    for one in records:
        lines = one.strip().split("\r\n")
        assert lines[0] in {"TY  - JOUR", "TY  - COMP", "TY  - DATA", "TY  - CPAPER"}
        assert all(re.match(r"^[A-Z][A-Z0-9]  - \S", line) for line in lines), one
    assert "SP  - 851\r\nEP  - 870" in made and "Y2  - 2026/12/20" in made


@pytest.mark.django_db
def test_a_stations_files_has_its_methods_text(client):
    analysis, _job = finished_analysis(client)
    url = analysis.url("downloads")
    html = client.get(url).content.decode()
    assert '<h2 id="methods-title">Methods text</h2>' in html and "js/copy.js" in html
    assert "from 1 station were analysed" in html
    for name, kind in (
        ("methods.txt", "text/plain"),
        ("references.bib", "application/x-bibtex"),
        ("references.ris", "application/x-research-info-systems"),
    ):
        assert f'href="{url}/{name}" download' in html
        response = client.get(f"{url}/{name}")
        assert response.status_code == 200 and response["Content-Type"].startswith(kind)
        assert f'filename="{analysis.slug}_{name}"' in response["Content-Disposition"]
    assert client.get(f"{url}/methods.txt").content.decode().startswith("Methods\n\nDaily ")


@pytest.mark.django_db
def test_a_workspaces_files_has_the_methods_text_of_all_its_stations(client):
    space = finished_batch(client, "a", "b", bad=["c"]).workspace
    url = f"/w/{space.pk}/files/"
    html = client.get(url).content.decode()
    assert "from 2 stations were analysed: a (" in html
    assert "1 station without results is not in the text: c." in html
    with zipfile.ZipFile(BytesIO(client.get(f"{url}everything.zip").getvalue())) as archive:
        of = json.loads(archive.read("climpact_run.json"))
        for name in ("methods.txt", "references.bib", "references.ris"):
            assert archive.read(name) == client.get(f"{url}{name}").content, name
    by_name = {s["name"]: s for s in of["stations"]}
    assert by_name["a"]["variables"] == ["TX", "TN", "PR"]
    # The metadata file gives every station every value: only those that differ are its own.
    assert by_name["a"]["own_index_settings"] == {"wsdi_days": 3, "csdi_days": 3}
    assert "values of their own: a (WSDId with d = 3; CSDId with d = 3)" in html


@pytest.mark.django_db
def test_no_methods_text_without_results(client):
    from test_indices_results import committed_analysis

    analysis = committed_analysis(client)
    assert client.get(f"{analysis.url('downloads')}/methods.txt").status_code == 404
