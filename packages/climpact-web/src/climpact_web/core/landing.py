"""What the landing page shows (#475): stations to start with, and the facts.

The page leads into Explore (#469). The stations it offers are in ``data/landing.json``,
made by ``scripts/build-landing.py`` from NOAA's records as Explore summarises them: where
each is, how much warmer its last ten years were than 1961-1990, and its stripes, a colour
for each year. They are bundled, so the page shows them on a computer that has never
downloaded anything; Explore makes the station's own summary when someone opens it. The
first ``CARDS`` are the cards under the search, and ``MARKS`` are marked on the hero's
picture of the map (``static/climpact_web/landing/map-*.avif``, made by the same script):
:func:`map_point` says where a place is on it.

The facts are the R parity suite's (``.parity-summary.txt`` of the test run; TECHNICAL.md,
"Parity testing"). Change them here when the reference runs change:
``tests/test_workspaces_list.py`` checks the counts against ``reference/stations.csv`` when
the repository is there.
"""

from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

from django.urls import reverse
from django.utils.translation import get_language

from climpact_web.core import numbers

# The reference runs of the parity suite (reference/stations.csv): 14 stations, from
# Yakutsk to Darwin, and four test cases: the Sydney file at latitude 0 (``lat0``), a
# synthetic file made to fail the quality checks (``qc_stress``), and Oxford's file with
# only its rain (``oxford_rain``) and only its temperatures (``oxford_temp``).
REFERENCE_STATIONS = 14
REFERENCE_TEST_CASES = 4
REFERENCE_RUNS = REFERENCE_STATIONS + REFERENCE_TEST_CASES
# Every CSV file written for those runs (indices, trends, thresholds, quality checks) is
# text-identical to Climpact for R's: 1,921 of 1,921 in the parity summary of #400.
REFERENCE_FILES = 1921
R_VERSION = "3.4.3"
# Indices calculated for a station with the default settings, each with a trend: the
# Indices' "of 80".
INDEX_COUNT = 80

DATA = Path(__file__).resolve().parent / "data" / "landing.json"
CARDS = 4
# The stations marked on the picture of the map: near its sides, where the page's words
# leave room, and far enough apart for their names.
MARKS = ("USW00024233", "USW00023183", "ASN00014015", "ASN00015590", "ASN00009021", "ASN00066062")

# Explore's stripes (js/explore.js, STRIPES): sixteen colours, from cold to warm.
STRIPES = (
    "#08306b", "#08519c", "#2171b5", "#4292c6", "#6baed6", "#9ecae1", "#c6dbef", "#deebf7",
    "#fee0d2", "#fcbba1", "#fc9272", "#fb6a4a", "#ef3b2c", "#cb181d", "#a50f15", "#67000d",
)  # fmt: skip


# ---- the picture of the map ----------------------------------------------------------------

MAP_SIZE = (1400, 760)  # the picture's width and height
_MAP_LON = 12  # the longitude at its centre, as Explore opens (js/explore.js)
_MAP_NORTH, _MAP_SOUTH = 74, -58  # the world without the ice, which fills its height


def _lat_y(lat: float) -> float:
    """Web Mercator, as js/explore.js: 0 at the north of the square world and 1 at the south."""
    phi = math.radians(max(-85.0, min(85.0, lat)))
    return 0.5 - math.log(math.tan(math.pi / 4 + phi / 2)) / (2 * math.pi)


def map_point(lat: float, lon: float, wrap: bool = True) -> tuple[float, float]:
    """Where a place is on the picture, as shares of its width and height. ``wrap`` takes
    the copy of the world nearest the picture's centre."""
    width, height = MAP_SIZE
    top, bottom = _lat_y(_MAP_NORTH), _lat_y(_MAP_SOUTH)
    scale = max(width, height / (bottom - top))  # pixels for one turn of the world
    across = (lon - _MAP_LON) / 360
    if wrap:
        across -= round(across)
    down = _lat_y(lat) - (top + bottom) / 2
    return across * scale / width + 0.5, down * scale / height + 0.5


# ---- the stations --------------------------------------------------------------------------


def _stripes(digits: str) -> dict:
    """A station's stripes as an SVG's paths: a line for each year, the years of a colour in
    one path. The picture is as many units wide as the record has years, and one high."""
    lines: dict[int, list[str]] = {}
    for year, digit in enumerate(digits):
        if digit != "-":  # a year without a value is left bare
            lines.setdefault(int(digit, 16), []).append(f"M{year}.5 0v1")
    return {
        "years": len(digits),
        "paths": [{"colour": STRIPES[k], "d": "".join(d)} for k, d in sorted(lines.items())],
    }


@lru_cache(maxsize=1)
def _bundled() -> tuple[dict, ...]:
    return tuple(json.loads(DATA.read_text(encoding="utf-8"))["stations"])


def _years(span: list[int]) -> str:
    return f"{span[0]}–{span[1]}"


@lru_cache(maxsize=8)
def _stations(language: str | None) -> tuple[dict, ...]:
    out = []
    for station in _bundled():
        x, y = map_point(station["lat"], station["lon"])
        out.append(
            {
                "id": station["id"],
                "name": station["name"],
                "where": station["where"],
                "url": f"{reverse('explore:page')}?station={station['id']}",
                "first": station["first"],
                "change": numbers.signed(station["change"], 1),
                "recent": _years(station["recent"]),
                "baseline": _years(station["baseline"]),
                "stripes": _stripes(station["stripes"]),
                # Its mark on the picture of the map, with its name over it.
                "marked": station["id"] in MARKS,
                "px": round(x * MAP_SIZE[0]),
                "py": round(y * MAP_SIZE[1]),
                "label_y": round(y * MAP_SIZE[1]) - 22,
            }
        )
    return tuple(out)


def stations() -> tuple[dict, ...]:
    """The stations the page offers, with their numbers written in the reader's language."""
    return _stations(get_language())


def cards() -> tuple[dict, ...]:
    return stations()[:CARDS]


def marks() -> tuple[dict, ...]:
    """The stations marked on the picture of the map."""
    return tuple(station for station in stations() if station["marked"])


def picks() -> tuple[tuple[str, int, bool], ...]:
    """Three stations as someone choosing public records would tick them, for the picture
    on "Use public records": a name, the years of its record, and whether it is ticked."""
    after = _bundled()[CARDS : CARDS + 3]
    return tuple(
        (station["name"], station["recent"][1] - station["first"] + 1, n < 2)
        for n, station in enumerate(after)
    )


def facts() -> dict:
    return {
        "indices": INDEX_COUNT,
        "runs": REFERENCE_RUNS,
        "stations": REFERENCE_STATIONS,
        "test_cases": REFERENCE_TEST_CASES,
        "files": numbers.grouped(REFERENCE_FILES),
        "r_version": R_VERSION,
    }
