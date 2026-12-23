r"""Build Explore's map of the world (#469) from Natural Earth's data.

Natural Earth (https://www.naturalearthdata.com) is in the public domain: "No permission
is needed to use Natural Earth. Crediting the authors is unnecessary." The files come from
the project's repository at a fixed release::

    NE=https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson
    for f in ne_50m_land ne_50m_lakes ne_50m_admin_0_boundary_lines_land \
        ne_50m_populated_places_simple; do curl -LO $NE/$f.geojson; done
    uv run python scripts/build-explore-map.py .

It writes ``core/static/climpact_web/explore/world.json``, which ``js/explore.js`` draws:
the land and the larger lakes as rings, the borders as lines, and the places to name. A
ring or a line is a flat list of whole numbers: its first point in hundredths of a degree
(longitude, latitude), then each point as the difference from the one before. No map tiles
or other network services are used, so the map works offline.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

OUT = (
    Path(__file__).resolve().parents[1]
    / "packages/climpact-web/src/climpact_web/core/static/climpact_web/explore/world.json"
)
SCALE = 100  # hundredths of a degree: about 1 km, the detail of the 1:50m data
MIN_LAKE = 0.6  # degrees across: smaller lakes are left out
MIN_PLACE_RANK = 6  # Natural Earth's scale rank: 0 is the most prominent


def _parts(geometry: dict) -> list[list]:
    kind, coordinates = geometry["type"], geometry["coordinates"]
    if kind == "LineString":
        return [coordinates]
    if kind in ("MultiLineString", "Polygon"):
        return list(coordinates)
    if kind == "MultiPolygon":
        return [ring for polygon in coordinates for ring in polygon]
    raise ValueError(kind)


def _encoded(points: list, least: int) -> list[int] | None:
    whole = np.rint(np.asarray(points, dtype=float)[:, :2] * SCALE).astype(np.int64)
    moved = np.concatenate([[True], np.any(np.diff(whole, axis=0) != 0, axis=1)])
    whole = whole[moved]
    if len(whole) < least:
        return None
    deltas = np.diff(whole, axis=0, prepend=np.zeros((1, 2), np.int64))
    return [int(v) for v in deltas.reshape(-1)]


def shapes(path: Path, least: int, smallest: float = 0.0) -> list[list[int]]:
    out = []
    for feature in json.loads(path.read_text())["features"]:
        for part in _parts(feature["geometry"]):
            span = np.ptp(np.asarray(part, dtype=float)[:, :2], axis=0)
            if span.max() < smallest:
                continue
            if (line := _encoded(part, least)) is not None:
                out.append(line)
    return out


def places(path: Path) -> list[list]:
    out = []
    for feature in json.loads(path.read_text())["features"]:
        p = feature["properties"]
        if p["scalerank"] <= MIN_PLACE_RANK:
            out.append(
                [p["name"], round(p["longitude"], 2), round(p["latitude"], 2), p["scalerank"]]
            )
    return sorted(out, key=lambda place: place[3])


def main(folder: str) -> None:
    source = Path(folder)
    world = {
        "scale": SCALE,
        "land": shapes(source / "ne_50m_land.geojson", least=4),
        "lakes": shapes(source / "ne_50m_lakes.geojson", least=4, smallest=MIN_LAKE),
        "borders": shapes(source / "ne_50m_admin_0_boundary_lines_land.geojson", least=2),
        "places": places(source / "ne_50m_populated_places_simple.geojson"),
        "source": "Natural Earth 1:50m, v5.1.2; public domain",
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(world, separators=(",", ":"), ensure_ascii=False) + "\n")
    counts = ", ".join(f"{len(world[k])} {k}" for k in ("land", "lakes", "borders", "places"))
    print(f"wrote {OUT} ({OUT.stat().st_size:,} bytes: {counts})")


if __name__ == "__main__":
    main(sys.argv[1])
