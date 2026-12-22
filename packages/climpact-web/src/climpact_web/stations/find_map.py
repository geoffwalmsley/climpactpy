"""The two maps of Find a station (#399, board ``FindStation.dc.html``): drawn here as SVG
paths over Natural Earth's coastline (:mod:`climpact_web.gridded.outline`), so they ask no
server for tiles and work without JavaScript. ``js/find-station.js`` adds a click that
searches near a point: the map's ``west``, ``north``, ``per_x`` and ``per_y`` (degrees a
unit) turn the point into coordinates.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np

from climpact_web.gridded import outline

WIDTH, HEIGHT = 460, 380
KM_PER_DEGREE = 6371.0 * math.pi / 180
CIRCLE = 160  # the circle's radius in units, when the map is made for it
ZOOMS = range(-3, 5)  # each step doubles the scale
MOST_MARKS = 1500  # small marks on one map
MOST_RINGS = 1000  # stations with rain only: more would hide the rest

WORLD_WIDTH, WORLD_HEIGHT = 1000, 400
WORLD = outline.Box(west=-180, east=180, south=-60, north=84)
SQUARE = 4  # units: about 1.4 degrees


def _turn(degrees):
    """Longitudes as differences of −180 to 180."""
    return (degrees + 180) % 360 - 180


@dataclass(frozen=True)
class View:
    """What the map shows: its centre, and kilometres a unit."""

    lat: float
    lon: float
    km: float

    @property
    def per_y(self) -> float:
        return self.km / KM_PER_DEGREE

    @property
    def per_x(self) -> float:
        return self.per_y / max(math.cos(math.radians(self.lat)), 0.15)

    @property
    def west(self) -> float:
        return self.lon - WIDTH / 2 * self.per_x

    @property
    def north(self) -> float:
        return self.lat + HEIGHT / 2 * self.per_y

    def x(self, lon):
        return WIDTH / 2 + _turn(np.asarray(lon, dtype=float) - self.lon) / self.per_x

    def y(self, lat):
        return HEIGHT / 2 - (np.asarray(lat, dtype=float) - self.lat) / self.per_y

    def zoomed(self, step: int) -> View:
        """Nearer or further, never more than a turn of the earth wide."""
        most = 360 / WIDTH * KM_PER_DEGREE * max(math.cos(math.radians(self.lat)), 0.15)
        return View(self.lat, self.lon, min(self.km / 2**step, most))


def around(lat: float, lon: float, km: float) -> View:
    """The map with a circle of ``km`` in it."""
    return View(lat, lon, km / CIRCLE)


def fitting(lats, lons) -> View:
    """The map that holds every point."""
    lats, lons = np.asarray(lats, dtype=float), np.asarray(lons, dtype=float)
    # The middle of the longitudes, also when they lie on both sides of 180°.
    angles = np.radians(lons)
    middle = math.degrees(math.atan2(np.sin(angles).mean(), np.cos(angles).mean()))
    turned = _turn(lons - middle)
    lon = float(_turn(middle + (turned.min() + turned.max()) / 2))
    lat = float(lats.min() + lats.max()) / 2
    cosine = max(math.cos(math.radians(lat)), 0.15)
    wide = float(np.ptp(turned)) * cosine * KM_PER_DEGREE / (WIDTH - 60)
    high = float(np.ptp(lats)) * KM_PER_DEGREE / (HEIGHT - 60)
    return View(lat, lon, max(wide, high, 50 / CIRCLE)).zoomed(0)


@dataclass
class Pin:
    id: str
    name: str
    x: float
    y: float
    chosen: bool
    opened: bool

    @property
    def r(self) -> int:
        return 7 if self.opened else 5


@dataclass
class Label:
    """A name over the map, in the page's own text size whatever the map's width: placed in
    percent, moved a little by ``dx`` and ``dy`` pixels."""

    text: str
    left: float
    top: float
    dx: int
    dy: int
    anchor: str = "start"
    strong: bool = False


@dataclass
class Map:
    view: View
    coast: str
    circle: float | None = None  # its radius, in units
    cross: tuple[float, float] | None = None
    pins: list[Pin] = field(default_factory=list)
    others: str = ""  # stations of the list on its other pages
    rings: str = ""  # stations with rain only
    labels: list[Label] = field(default_factory=list)
    zoom_in: int | None = None
    zoom_out: int | None = None

    view_box = f"0 0 {WIDTH} {HEIGHT}"


def _inside(xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    return (xs >= 0) & (xs <= WIDTH) & (ys >= 0) & (ys <= HEIGHT)


def _marks(view: View, lats, lons, shape: str) -> str:
    """One path of a small mark at each place. Those a pixel apart are drawn once, and those
    further apart too when there are very many."""
    xs, ys = view.x(lons), view.y(lats)
    keep = _inside(xs, ys)
    step, points = 1, []
    while step == 1 or len(points) > MOST_MARKS:
        places = np.column_stack([xs[keep], ys[keep]])
        points = np.unique(np.round(places / step) * step, axis=0).tolist()
        step += 1
    return "".join(f"M{x:g} {y:g}{shape}" for x, y in points)


def dots(view: View, lats, lons) -> str:
    return _marks(view, lats, lons, "h0")  # a round cap makes the dot


def rings(view: View, lats, lons) -> str:
    return _marks(view, lats, lons, "m-1.8 0a1.8 1.8 0 1 0 3.6 0a1.8 1.8 0 1 0-3.6 0")


def _path(line: np.ndarray, west: float, north: float, per_x: float, per_y: float) -> str:
    xs, ys = (line[:, 0] - west) / per_x, (north - line[:, 1]) / per_y
    return "M" + " ".join(f"{x:.1f} {y:.1f}" for x, y in zip(xs, ys, strict=True))


def coast(view: View) -> str:
    box = outline.Box(
        west=view.west,
        east=view.west + WIDTH * view.per_x,
        south=max(view.north - HEIGHT * view.per_y, -90),
        north=min(view.north, 90),
    )
    lines = outline.coastline(box, tolerance=2 * view.per_y)
    return "".join(_path(line, view.west, view.north, view.per_x, view.per_y) for line in lines)


def _label(text: str, x: float, y: float, dx: int, dy: int, strong: bool = False) -> Label:
    end = x > WIDTH * 0.62
    return Label(
        text,
        round(100 * x / WIDTH, 1),
        round(100 * y / HEIGHT, 1),
        -dx if end else dx,
        dy,
        "end" if end else "start",
        strong,
    )


def draw(view: View, pins: list[Pin], centre_name: str = "") -> Map:
    """The map of ``view`` with its coastline, the ``pins`` and the names: the place searched
    for, the opened station, and a few towns."""
    out = Map(view, coast(view), pins=[p for p in pins if 0 <= p.x <= WIDTH and 0 <= p.y <= HEIGHT])
    taken = []
    if centre_name:
        x, y = float(view.x(view.lon)), float(view.y(view.lat))
        out.labels.append(_label(centre_name, x, y, 8, -8, strong=True))
        taken.append((x, y))
    for pin in out.pins:
        if pin.opened:
            out.labels.append(_label(pin.name, pin.x, pin.y, 11, 17))
            taken.append((pin.x, pin.y))
    box = outline.Box(
        view.west, view.west + WIDTH * view.per_x, view.north - HEIGHT * view.per_y, view.north
    )
    for place in outline.places(box):
        x, y = float(view.x(place.lon)), float(view.y(place.lat))
        if all(abs(x - a) > 90 or abs(y - b) > 32 for a, b in taken):
            out.labels.append(_label(place.name, x, y, 7, 14))
            taken.append((x, y))
    return out


@lru_cache(maxsize=1)
def world_coast() -> str:
    per = 360 / WORLD_WIDTH
    lines = outline.coastline(WORLD, tolerance=3 * per)
    return "".join(_path(line, WORLD.west, WORLD.north, per, per) for line in lines)


def world_squares(lats, lons) -> str:
    """The squares of the world map that have a station, those side by side as one shape."""
    per = 360 / WORLD_WIDTH * SQUARE
    lats, lons = np.asarray(lats, dtype=float), np.asarray(lons, dtype=float)
    keep = (lats < WORLD.north) & (lats > WORLD.south)
    columns = np.floor((lons[keep] - WORLD.west) / per).astype(int) % (WORLD_WIDTH // SQUARE)
    rows = np.floor((WORLD.north - lats[keep]) / per).astype(int)
    grid = np.zeros((WORLD_HEIGHT // SQUARE, WORLD_WIDTH // SQUARE + 2), dtype=np.int8)
    grid[rows, columns + 1] = 1
    parts = []
    for r, c in zip(*np.nonzero(np.diff(grid, axis=1) == 1), strict=True):
        length = int(np.argmin(grid[r, c + 1 :]))
        side = length * SQUARE
        parts.append(f"M{c * SQUARE} {r * SQUARE}h{side}v{SQUARE}h-{side}z")
    return "".join(parts)
