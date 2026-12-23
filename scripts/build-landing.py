r"""Build what the landing page shows (#475): the stations it offers and the picture of the map.

    uv run python scripts/build-landing.py stations
    uv run python scripts/build-landing.py map

``stations`` gets each station of ``STATIONS`` from NOAA (GHCN-Daily), calculates its indices
and summarises them as Explore does (``climpact_web.explore``), and writes what the page
needs of that to ``core/data/landing.json``: where the station is, how much warmer its last
ten years were than 1961-1990, and its stripes, a colour for each year. A station whose
record cannot say how much it has warmed is refused: choose another. Run it before a
release, so the numbers are those Explore shows.

``map`` draws the world and every station of Explore's map, as Explore opens (the same
projection, colours and dots, without the names of places), to
``core/static/climpact_web/landing/map-light.avif`` and ``map-dark.avif``. It reads Explore's
outline of the world (``explore/world.json``, Natural Earth) and NOAA's list of stations,
which it downloads when the kept copy is a month old. It needs Pillow, which the
development environment has.

Both use the core's folder of downloads (``climpact.sources.ghcn.cache_dir``).
"""

from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import warnings
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "packages/climpact-web/src/climpact_web"
DATA = WEB / "core/data/landing.json"
STATIC = WEB / "core/static/climpact_web"

# The stations the page offers: the name to show, where it is, and its GHCN-Daily id. Each has
# a long record that runs to the present. The first four are the cards and the next three
# the picture on "Use public records"; core/landing.py's MARKS are those marked on the map,
# which are near the picture's sides and apart from each other.
STATIONS = (
    ("USW00094728", "New York", "Central Park, United States"),
    ("AU000005901", "Vienna", "Hohe Warte, Austria"),
    ("ASN00066062", "Sydney", "Observatory Hill, Australia"),
    ("USW00023183", "Phoenix", "Sky Harbor, United States"),
    ("EI000003969", "Dublin", "Phoenix Park, Ireland"),
    ("SP000003195", "Madrid", "Retiro, Spain"),
    ("SWM00002485", "Stockholm", "Sweden"),
    ("USW00024233", "Seattle", "Seattle-Tacoma, United States"),
    ("ASN00014015", "Darwin", "Airport, Australia"),
    ("ASN00015590", "Alice Springs", "Australia"),
    ("ASN00009021", "Perth", "Airport, Australia"),
)

# Explore's stripes (js/explore.js, STRIPES): sixteen colours from cold to warm.
COLOURS = 16


def _configure() -> None:
    """Django, as the web app sets it up: Explore's summary is made by its own code."""
    import django

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "climpact_web.settings")
    django.setup()


def summary(station_id: str) -> dict:
    """The station's summary, made as Explore's job makes it (explore/runners.py)."""
    import climpact
    from climpact.sources import ghcn
    from climpact.sources.files import whole_years, write_station_files

    _configure()
    from climpact_web.explore.runners import _base_period
    from climpact_web.explore.summary import summarise

    record = ghcn.get_record(station_id)
    start, end = whole_years(record)
    with tempfile.TemporaryDirectory() as folder, warnings.catch_warnings():
        warnings.simplefilter("ignore")
        paths = write_station_files(record, Path(folder), start, end)
        results = climpact.calculate(
            paths[0],
            latitude=record.lat,
            longitude=record.lon,
            name=record.name or station_id,
            base_period=_base_period(start.year, end.year),
        )
        station = {"id": station_id, "name": record.name, "lat": record.lat, "lon": record.lon}
        return summarise(results, station)


def stripes(values: list, reference: float) -> str:
    """A hexadecimal digit for each year, as js/explore.js colours it; ``-`` without a value."""
    sizes = sorted(abs(v - reference) for v in values if v is not None)
    reach = max(0.8, sizes[int(len(sizes) * 0.97)] if sizes else 0)
    out = []
    for v in values:
        if v is None:
            out.append("-")
        else:
            k = math.floor(((v - reference) / reach + 1) / 2 * COLOURS)
            out.append(f"{min(COLOURS - 1, max(0, k)):x}")
    return "".join(out)


def entry(station_id: str, name: str, where: str) -> dict:
    made = summary(station_id)
    t = made.get("temperature") or {}
    if t.get("change") is None or not t.get("baseline"):
        raise SystemExit(f"{station_id} ({name}): its record does not say how much it has warmed")
    # The summary names the years compared only when they ended long ago ("recent_span").
    recent = t["recent_span"] or [t["last_year"] - t["recent"] + 1, t["last_year"]]
    return {
        "id": station_id,
        "name": name,
        "where": where,
        "lat": round(made["lat"], 3),
        "lon": round(made["lon"], 3),
        "first": t["first"],
        "change": round(t["change"], 1),
        "baseline": t["baseline"],
        "recent": recent,
        "stripes": stripes(t["values"], t["reference"]),
    }


def build_stations() -> None:
    from climpact.sources import ghcn

    out = []
    for station_id, name, where in STATIONS:
        made = entry(station_id, name, where)
        out.append(made)
        years = f"{made['recent'][0]}-{made['recent'][1]}"
        print(f"{name:14} {made['first']}  {made['change']:+.1f} °C  ({years})")
    record = ghcn.get_record(STATIONS[0][0])
    DATA.parent.mkdir(parents=True, exist_ok=True)
    DATA.write_text(
        json.dumps({"downloaded": record.downloaded.isoformat(), "stations": out}, indent=1) + "\n"
    )
    print(DATA)


# ---- the picture of the map -----------------------------------------------------------------

SUPER = 3  # drawn this many times larger and reduced, for smooth edges
# The picture as it is served: a backdrop under the page's words, so small enough that the
# landing page stays within its budget of 100 KB (tests/test_page_budget.py).
PICTURE_WIDTH = 1120
PICTURE_QUALITY = 42
MIN_YEARS = 30  # explore/service.py: a station of the map has this many of rain and temperature
# css/explore.css: the map's colours, and a dot's by its years of record (30, 60, 100).
THEMES = {
    "light": {
        "ocean": "#dce7ef", "land": "#fbfaf7", "coast": "#b9c6d1", "border": "#dfe2e1",
        "dots": ("#f0ae7c", "#cf5a17", "#9c3406"), "add": False,
    },
    "dark": {
        "ocean": "#08121d", "land": "#15222f", "coast": "#2c4257", "border": "#223344",
        "dots": ("#8a5a2b", "#f2ad45", "#ffe08a"), "add": True,
    },
}  # fmt: skip


def map_stations() -> tuple[list[float], list[float], list[int]]:
    """Latitude, longitude and years of record of each station of Explore's map."""
    from climpact.sources import ghcn

    table = ghcn.get_station_list(say=print).table
    first = table[["prcp_first", "tmax_first", "tmin_first"]].max(axis=1, skipna=False)
    last = table[["prcp_last", "tmax_last", "tmin_last"]].min(axis=1, skipna=False)
    years = last - first + 1
    rows = (years >= MIN_YEARS) & table["lat"].notna() & table["lon"].notna()
    found = table[rows]
    return found["lat"].tolist(), found["lon"].tolist(), years[rows].astype(int).tolist()


def build_map() -> None:
    from PIL import Image, ImageChops, ImageDraw

    from climpact_web.core.landing import MAP_SIZE, map_point

    width, height = MAP_SIZE  # landing.py places the stations' marks on the same picture
    world = json.loads((STATIC / "explore/world.json").read_text())
    scale = world["scale"]
    lats, lons, years = map_stations()
    w, h = width * SUPER, height * SUPER

    def lines(flat: list[int]) -> list[list[tuple[float, float]]]:
        """A ring or a line of the outline as points of the picture, in each copy of the
        world that the picture shows (the map wraps at 180°)."""
        lon = lat = 0
        points = []
        for i in range(0, len(flat), 2):
            lon += flat[i]
            lat += flat[i + 1]
            x, y = map_point(lat / scale, lon / scale, wrap=False)
            points.append((x * w, y * h))
        turn = map_point(0, 180, wrap=False)[0] * w - map_point(0, -180, wrap=False)[0] * w
        copies = []
        for k in (-1, 0, 1):
            moved = [(x + k * turn, y) for x, y in points]
            if any(-50 < x < w + 50 for x, _ in moved):
                copies.append(moved)
        return copies

    for theme, colours in THEMES.items():
        image = Image.new("RGB", (w, h), colours["ocean"])
        draw = ImageDraw.Draw(image)
        for ring in world["land"]:
            for points in lines(ring):
                draw.polygon(points, fill=colours["land"], outline=colours["coast"], width=SUPER)
        for ring in world["lakes"]:
            for points in lines(ring):
                draw.polygon(points, fill=colours["ocean"], outline=colours["coast"], width=SUPER)
        for line in world["borders"]:
            for points in lines(line):
                draw.line(points, fill=colours["border"], width=SUPER)
        # The dots, as js/explore.js draws them with the whole world in view: each kind of
        # station at once, so dots of a kind that touch don't add up.
        for bucket, colour in enumerate(colours["dots"]):
            r = 1.1 * (1 + bucket * 0.16) * SUPER
            mask = Image.new("L", (w, h), 0)
            dots = ImageDraw.Draw(mask)
            for lat, lon, n in zip(lats, lons, years, strict=True):
                if (2 if n >= 100 else 1 if n >= 60 else 0) != bucket:
                    continue
                x, y = map_point(lat, lon)
                dots.ellipse((x * w - r, y * h - r, x * w + r, y * h + r), fill=153)  # 60%
            layer = Image.new("RGB", (w, h), colour)
            if colours["add"]:
                black = Image.new("RGB", (w, h), 0)
                image = ImageChops.add(image, Image.composite(layer, black, mask))
            else:
                image = Image.composite(layer, image, mask)
        out = STATIC / f"landing/map-{theme}.avif"
        out.parent.mkdir(parents=True, exist_ok=True)
        size = (PICTURE_WIDTH, round(PICTURE_WIDTH * height / width))
        image.resize(size, Image.LANCZOS).save(out, quality=PICTURE_QUALITY, speed=2)
        print(out, f"{out.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    what = sys.argv[1:] or ["stations", "map"]
    if "stations" in what:
        build_stations()
    if "map" in what:
        build_map()
