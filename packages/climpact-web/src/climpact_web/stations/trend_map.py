"""The trend grid's map (#412): one index's trend at every station of a workspace, where
the stations are.

Each station is a triangle: up for an increase, down for a decrease, larger for a larger
slope, filled when the 95% interval excludes zero and hollow when it does not. Direction,
size and fill carry everything, so the map reads in black and white; the colour (the trend
scale's strong steps) repeats the direction. A slope of zero is a circle, and a station
without a trend of the index a small cross. The slopes, their significance and their words
are the trend grid's own (``results.Card.trend``), so the two cannot disagree.

The coastline is Natural Earth's, from the package (:mod:`climpact_web.gridded.outline`), so
the map works offline. Stations closer together than their marks are moved apart, each with
a line back to its place (:func:`spread`). The positions are the same for every index: a
column chosen in the grid changes the marks and nothing moves.

:func:`build` makes the map the page draws as SVG, every column's marks in it and only the
selected ones shown (js/trends.js), and :func:`figure` the same map as a file, PNG or SVG,
with a title and its key.
"""

from __future__ import annotations

import io
import math
from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
from django.utils.translation import gettext as _

from climpact_web.core import numbers
from climpact_web.gridded import outline

WIDTH, HEIGHT = 880, 420
MARGIN = 48  # from the outermost station to the frame, for its mark and its name
SLOT = 14.0  # the space kept round a station's mark: its radius
LEAST, MOST = 4.5, 12.5  # a mark's radius: for no slope, and for the largest
NONE = 3.5  # the cross of a station without a trend
SMALLEST = 1.2  # degrees of latitude across the map, at least: close stations keep a coast
MOVED = 2.0  # a mark further than this from its place has a line to it
FONT, LINE = 12, 15  # the names' size and line height
LETTER = 6.4  # a letter's width at that size, about


def _turn(degrees):
    """Longitudes as differences of −180 to 180."""
    return (np.asarray(degrees, dtype=float) + 180) % 360 - 180


# ---- where things are ----------------------------------------------------------------------


@dataclass(frozen=True)
class View:
    """The box of the map: its north-west corner and the degrees a unit is."""

    west: float
    north: float
    per_x: float
    per_y: float

    @property
    def box(self) -> outline.Box:
        return outline.Box(
            west=self.west,
            east=self.west + WIDTH * self.per_x,
            south=max(self.north - HEIGHT * self.per_y, -90.0),
            north=min(self.north, 90.0),
        )

    def x(self, lon):
        middle = self.west + WIDTH / 2 * self.per_x
        return WIDTH / 2 + _turn(np.asarray(lon, dtype=float) - middle) / self.per_x

    def y(self, lat):
        return (self.north - np.asarray(lat, dtype=float)) / self.per_y


def fitting(lats, lons) -> View:
    """The view that holds every station, a degree of longitude as wide as it is at the
    map's middle latitude, and never more than one turn of the earth."""
    lats, lons = np.asarray(lats, dtype=float), np.asarray(lons, dtype=float)
    # The widest gap between neighbours is behind the map, so it may lie across 180°.
    turned = np.sort(lons % 360)
    gaps = np.diff(np.concatenate([turned, [turned[0] + 360]]))
    widest = int(np.argmax(gaps))
    span = 360 - float(gaps[widest])
    lon = float(turned[(widest + 1) % len(turned)]) + span / 2
    if span > 180:  # stations all round the earth: the usual map of the world
        ends = _turn(lons)
        span = float(np.ptp(ends))
        lon = float(ends.min()) + span / 2
    lat = float(lats.min() + lats.max()) / 2
    cosine = max(math.cos(math.radians(lat)), 0.2)
    per_y = max(
        float(np.ptp(lats)) / (HEIGHT - 2 * MARGIN),
        span * cosine / (WIDTH - 2 * MARGIN),
        SMALLEST / HEIGHT,
    )
    per_x = min(per_y / cosine, 360 / WIDTH)
    lon = float(_turn(lon))
    return View(lon - WIDTH / 2 * per_x, lat + HEIGHT / 2 * per_y, per_x, per_y)


def slot_for(count: int) -> float:
    """The space round each mark: less on a map with so many stations that marks of the
    usual size would cover it."""
    return min(SLOT, math.sqrt(0.15 * WIDTH * HEIGHT / (math.pi * max(count, 1))))


def spread(xs, ys, slot: float) -> tuple[np.ndarray, np.ndarray]:
    """Places at least two ``slot`` apart, and as near to ``xs`` and ``ys`` as that allows:
    each pair too close is pushed apart along the line between them, until none is. Two
    stations at one place part sideways, in the stations' order. Always the same answer for
    the same stations."""
    x, y = np.array(xs, dtype=float), np.array(ys, dtype=float)
    n = len(x)
    if n < 2:
        return x, y
    first, second = np.triu_indices(n, 1)
    # Which way a pair at one place parts: a little turned for each, so that three or more
    # do not stay on one line.
    angle = 2.4 * (second - first - 1)
    for _round in range(300):
        dx, dy = x[second] - x[first], y[second] - y[first]
        apart = np.hypot(dx, dy)
        short = 2 * slot - apart
        close = short > 0.05
        if not close.any():
            break
        a, b = first[close], second[close]
        together = apart[close] < 1e-6
        safe = np.where(together, 1.0, apart[close])
        ux = np.where(together, np.cos(angle[close]), dx[close] / safe)
        uy = np.where(together, np.sin(angle[close]), dy[close] / safe)
        push = short[close] / 2
        # Shared among a station's close neighbours, so that a cluster opens smoothly.
        share = np.maximum(np.bincount(np.concatenate([a, b]), minlength=n), 1)
        moved_x, moved_y = np.zeros(n), np.zeros(n)
        np.add.at(moved_x, a, -ux * push)
        np.add.at(moved_x, b, ux * push)
        np.add.at(moved_y, a, -uy * push)
        np.add.at(moved_y, b, uy * push)
        x = np.clip(x + 1.2 * moved_x / share, slot, WIDTH - slot)
        y = np.clip(y + 1.2 * moved_y / share, slot, HEIGHT - slot)
    return x, y


# ---- the marks -----------------------------------------------------------------------------


def radius(slope: float, most: float, slot: float = SLOT) -> float:
    """A mark's radius: its area grows with the slope's size, up to ``most``."""
    largest = MOST * slot / SLOT
    least = LEAST * slot / SLOT
    if most <= 0:
        return least
    return least + (largest - least) * math.sqrt(min(abs(slope) / most, 1.0))


def _points(x: float, y: float, r: float, direction: str) -> list[tuple[float, float]]:
    """A triangle of radius ``r`` about ``x`` and ``y`` (y down the page)."""
    side, up = r * math.cos(math.radians(30)), -1 if direction == "increase" else 1
    return [(x, y + up * r), (x + side, y - up * r / 2), (x - side, y - up * r / 2)]


def _shape(x: float, y: float, r: float, direction: str) -> str:
    d = 2 * r
    if direction == "none":
        return f"M{x - r:.1f} {y - r:.1f}l{d:.1f} {d:.1f}m0 {-d:.1f}l{-d:.1f} {d:.1f}"
    if direction == "flat":
        arc = f"a{r:.1f} {r:.1f} 0 1 0"
        return f"M{x - r:.1f} {y:.1f}{arc} {d:.1f} 0{arc} {-d:.1f} 0z"
    a, b, c = _points(x, y, r, direction)
    return f"M{a[0]:.1f} {a[1]:.1f}L{b[0]:.1f} {b[1]:.1f}L{c[0]:.1f} {c[1]:.1f}z"


@dataclass
class Mark:
    """One station's mark for one index."""

    direction: str  # increase, decrease, flat, none
    significant: bool
    r: float
    path: str
    label: str  # "Oxford: TXx +1.04 °C/decade, 95% interval 0.52 to 1.49, significant"
    url: str = ""
    x: float = 0.0
    y: float = 0.0

    @property
    def state(self) -> str:
        """What it is drawn as: "increase", "increase-hollow", "flat", "none"..."""
        if self.direction in ("increase", "decrease") and not self.significant:
            return f"{self.direction}-hollow"
        return self.direction


@dataclass
class Key:
    """A size of the key: a slope and the triangle drawn for it."""

    text: str
    path: str
    r: float


@dataclass
class Layer:
    """One index on the map: every station's mark, and the key's sizes."""

    code: str
    title: str
    units: str
    marks: list[Mark]
    sizes: list[Key]
    summary: str
    selected: bool = False
    png_url: str = ""
    svg_url: str = ""

    @property
    def key(self) -> list[dict]:
        """The page's key: each mark drawn in a 16 x 16 box, and its words."""
        return [
            {
                "state": Mark(direction, significant, 0, "", "").state,
                "path": _shape(8, 8, NONE if direction == "none" else 6.0, direction),
                "text": words,
            }
            for direction, significant, words in key_items(self)
        ]


@dataclass
class Place:
    """A station on the map: where it is, where its mark is, and its name's place ("" when
    there is no room for it)."""

    name: str
    url: str
    latitude: str
    longitude: str
    x: float
    y: float
    at_x: float
    at_y: float
    text_x: float = 0.0
    text_y: float = 0.0
    anchor: str = ""

    @property
    def moved(self) -> bool:
        return math.hypot(self.at_x - self.x, self.at_y - self.y) > MOVED


@dataclass
class Map:
    view: View
    coast: str
    places: list[Place]
    layers: list[Layer]
    slot: float
    missing: list[str] = field(default_factory=list)  # stations without coordinates

    view_box = f"0 0 {WIDTH} {HEIGHT}"
    width, height = WIDTH, HEIGHT

    @property
    def layer(self) -> Layer | None:
        return next((la for la in self.layers if la.selected), None)

    @property
    def leaders(self) -> str:
        """The lines from the marks that were moved back to their stations' places."""
        return "".join(
            f"M{p.x:.1f} {p.y:.1f}L{p.at_x:.1f} {p.at_y:.1f}" for p in self.places if p.moved
        )

    @property
    def dots(self) -> str:
        """The places the lines lead to (a round cap makes the dot)."""
        return "".join(f"M{p.x:.1f} {p.y:.1f}h0" for p in self.places if p.moved)

    @property
    def any_moved(self) -> bool:
        return any(p.moved for p in self.places)


def _coast(view: View) -> str:
    lines = outline.coastline(view.box, tolerance=1.5 * view.per_y)
    parts = []
    for line in lines:
        xs = (line[:, 0] - view.west) / view.per_x
        ys = (view.north - line[:, 1]) / view.per_y
        parts.append("M" + " ".join(f"{x:.0f} {y:.0f}" for x, y in zip(xs, ys, strict=True)))
    return "".join(parts)


def name_places(places: list[Place], slot: float) -> None:
    """Each station's name beside its mark: to the right, the left, above, below or at a
    corner, the first that covers no mark, no other name and no edge. A name with no room is
    left out (the mark's own words and the table have it)."""
    marks = [(p.at_x - slot, p.at_y - slot, p.at_x + slot, p.at_y + slot) for p in places]
    taken: list[tuple[float, float, float, float]] = []

    def free(box, own: int) -> bool:
        left, top, right, bottom = box
        if left < 2 or top < 2 or right > WIDTH - 2 or bottom > HEIGHT - 2:
            return False
        others = [m for i, m in enumerate(marks) if i != own] + taken
        return all(right <= a or left >= c or bottom <= b or top >= d for a, b, c, d in others)

    for i, p in enumerate(places):
        wide = LETTER * len(p.name)
        half = LINE / 2
        above, below = p.at_y - slot - half, p.at_y + slot + half
        for anchor, x, y in (
            ("start", p.at_x + slot, p.at_y),
            ("end", p.at_x - slot, p.at_y),
            ("middle", p.at_x, above),
            ("middle", p.at_x, below),
            ("start", p.at_x, above),
            ("end", p.at_x, above),
            ("start", p.at_x, below),
            ("end", p.at_x, below),
        ):
            left = {"start": x, "end": x - wide, "middle": x - wide / 2}[anchor]
            box = (left, y - half, left + wide, y + half)
            if free(box, i):
                taken.append(box)
                p.anchor, p.text_x, p.text_y = anchor, round(x, 1), round(y + FONT * 0.35, 1)
                break


# ---- the map ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Trend:
    """What the grid knows of a station's index, for its mark. ``slope`` is None without a
    trend, and ``words`` say why."""

    slope: float | None
    significant: bool
    words: str
    url: str = ""


def largest(trends: list[Trend]) -> tuple[float, list[float]]:
    """The slope of the largest mark and the key's sizes: round values, up to three."""
    from climpact_web.stations.index_page import nice_ticks

    sizes = [abs(t.slope) for t in trends if t.slope]
    if not sizes:
        return 0.0, []
    ticks = [t for t in nice_ticks(0.0, max(sizes), 2) if t > 0]
    return ticks[-1], ticks[-3:]


def layer(code: str, title: str, units: str, trends: list[Trend], places, slot: float) -> Layer:
    """The marks of one index, ``trends`` in the order of ``places``."""
    most, ticks = largest(trends)
    marks = []
    for t, p in zip(trends, places, strict=True):
        if t.slope is None:
            direction, r = "none", min(NONE, slot)
        elif t.slope == 0:
            direction, r = "flat", radius(0.0, most, slot)
        else:
            direction = "increase" if t.slope > 0 else "decrease"
            r = radius(t.slope, most, slot)
        marks.append(
            Mark(
                direction=direction,
                significant=t.significant,
                r=r,
                path=_shape(p.at_x, p.at_y, r, direction),
                label=f"{p.name}: {t.words}",
                url=t.url,
                x=p.at_x,
                y=p.at_y,
            )
        )
    keys = [
        Key(numbers.number(t), _shape(MOST + 1, MOST + 1, radius(t, most, slot), "increase"),
            radius(t, most, slot))
        for t in ticks
    ]  # fmt: skip
    return Layer(code, title, units, marks, keys, summary(code, marks))


def summary(code: str, marks: list[Mark]) -> str:
    """The map in words: how many stations rise and fall, and how many significantly."""

    def count(direction: str, significant: bool = False) -> int:
        return sum(m.direction == direction and (m.significant or not significant) for m in marks)

    text = _(
        "%(code)s: an increase at %(up)s stations (%(up_significant)s significant), a decrease "
        "at %(down)s (%(down_significant)s significant)"
    ) % {
        "code": code,
        "up": count("increase"),
        "up_significant": count("increase", True),
        "down": count("decrease"),
        "down_significant": count("decrease", True),
    }
    if flat := count("flat"):
        text += _(", no change at %(count)s") % {"count": flat}
    if none := count("none"):
        text += _(", no trend at %(count)s") % {"count": none}
    return text + "."


def located(latitude, longitude) -> bool:
    return (
        latitude is not None
        and longitude is not None
        and math.isfinite(latitude)
        and math.isfinite(longitude)
    )


def build(stations: list[dict], columns: list[dict]) -> Map | None:
    """The map of ``stations`` (``name``, ``url``, ``latitude``, ``longitude``) with a layer
    a column (``code``, ``title``, ``units``, and ``trends``: a :class:`Trend` a station, in
    the same order). None when fewer than two stations have coordinates."""
    here = [i for i, s in enumerate(stations) if located(s["latitude"], s["longitude"])]
    if len(here) < 2:
        return None
    lats = np.array([stations[i]["latitude"] for i in here], dtype=float)
    lons = np.array([stations[i]["longitude"] for i in here], dtype=float)
    view = fitting(lats, lons)
    slot = slot_for(len(here))
    xs, ys = view.x(lons), view.y(lats)
    at_x, at_y = spread(xs, ys, slot)
    places = [
        Place(
            name=stations[i]["name"],
            url=stations[i]["url"],
            latitude=numbers.coordinate(float(lats[k]), "N"),
            longitude=numbers.coordinate(float(lons[k]), "E"),
            x=round(float(xs[k]), 1),
            y=round(float(ys[k]), 1),
            at_x=round(float(at_x[k]), 1),
            at_y=round(float(at_y[k]), 1),
        )
        for k, i in enumerate(here)
    ]
    name_places(places, slot)
    layers = [
        layer(c["code"], c["title"], c["units"], [c["trends"][i] for i in here], places, slot)
        for c in columns
    ]
    missing = [s["name"] for i, s in enumerate(stations) if i not in set(here)]
    return Map(view, _coast(view), places, layers, slot, missing)


# ---- as a file --------------------------------------------------------------------------------

FORMATS = {"png": "image/png", "svg": "image/svg+xml"}
HEAD, FOOT = 52, 78  # the title's and the key's height, in the map's units
INCHES = 7.2  # as wide as a page of a journal
DPI = 300


def figure(found: Map, la: Layer, kind: str, details: Sequence[str] = (), note: str = "") -> bytes:
    """The map of one index as a file to put in a paper, ``kind`` ``"png"`` (300 dots an inch)
    or ``"svg"``: always light, with a title, ``details`` under it (the years), the key of the
    marks and their sizes, and ``note`` at the foot. Drawn from the same places and marks as
    the page's."""
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    from climpact_web.core.tokens import theme_tokens

    tokens = theme_tokens()["light"]
    ink, muted = tokens["color-text"], tokens["color-text-muted"]
    colours = {"increase": tokens["chart-increase-2"], "decrease": tokens["chart-decrease-2"]}
    sea, surface = tokens["color-surface-sunken"], tokens["color-surface"]
    tall = HEAD + HEIGHT + FOOT
    fig = Figure(figsize=(INCHES, INCHES * tall / WIDTH), dpi=DPI, facecolor="white")
    renderer = FigureCanvasAgg(fig).get_renderer()
    ax = fig.add_axes((0, 0, 1, 1))
    ax.set_xlim(0, WIDTH)
    ax.set_ylim(HEIGHT + FOOT, -HEAD)
    ax.axis("off")
    unit = INCHES * 72 / WIDTH  # points a unit

    def text(x, y, words, size=FONT, colour=ink, **more):
        # parse_math off: a station's name may have a dollar sign in it.
        more = {"fontsize": size * unit, "color": colour, "parse_math": False, **more}
        return ax.text(x, y, words, **more)

    def wide(drawn) -> float:
        """A text's width in the map's units."""
        return drawn.get_window_extent(renderer).width / fig.dpi / INCHES * WIDTH

    def mark(x, y, r, direction, significant):
        from matplotlib.patches import Circle, Polygon

        if direction == "none":
            for sign in (1, -1):
                ax.plot([x - r, x + r], [y - sign * r, y + sign * r], color=muted, lw=0.9)
            return
        colour = colours.get(direction, muted)
        fill = colour if significant else surface
        look = {"facecolor": fill, "edgecolor": ink if significant else colour, "zorder": 3}
        look |= {"linewidth": 0.5 if significant else 1.1, "joinstyle": "round"}
        if direction == "flat":
            ax.add_patch(Circle((x, y), r, **look))
        else:
            ax.add_patch(Polygon(_points(x, y, r, direction), **look))

    from matplotlib.patches import Rectangle

    frame = Rectangle((0.5, 0), WIDTH - 1, HEIGHT, facecolor=sea, edgecolor="none", zorder=0)
    ax.add_patch(frame)
    for line in outline.coastline(found.view.box, tolerance=found.view.per_y / 1.5):
        xs = (line[:, 0] - found.view.west) / found.view.per_x
        ys = (found.view.north - line[:, 1]) / found.view.per_y
        (drawn,) = ax.plot(xs, ys, color=muted, linewidth=0.5, zorder=1)
        drawn.set_clip_path(frame)
    for p in found.places:
        if p.moved:
            ax.plot([p.x, p.at_x], [p.y, p.at_y], color=muted, linewidth=0.5, zorder=2)
            ax.plot(p.x, p.y, "o", color=ink, markersize=1.6, zorder=2)
    for m in la.marks:
        mark(m.x, m.y, m.r, m.direction, m.significant)
    from matplotlib.patheffects import withStroke

    halo = [withStroke(linewidth=1.8, foreground=sea)]
    for p in found.places:
        if p.anchor:
            ha = {"start": "left", "end": "right", "middle": "center"}[p.anchor]
            text(p.text_x, p.text_y, p.name, ha=ha, path_effects=halo, zorder=4)

    per = _("%(units)s per decade") % {"units": la.units} if la.units else _("per decade")
    text(4, -30, f"{la.code}  {la.title}", size=16, fontweight="bold")
    under = _("Trend (Sen's slope), %(per)s") % {"per": per}
    text(4, -11, " · ".join([under, *details]), colour=muted)

    # The key: what a triangle's direction and fill mean, then the sizes.
    row, x = HEIGHT + 22, 12.0
    for direction, significant, words in key_items(la):
        mark(x, row, NONE if direction == "none" else 7.0, direction, significant)
        x += 13 + wide(text(x + 13, row + 4, words)) + 24
    if la.sizes:
        x = 4 + wide(text(4, row + 30, _("Size, %(per)s:") % {"per": per})) + 22
        for key in la.sizes:
            mark(x, row + 26, key.r, "increase", False)
            x += key.r + 5 + wide(text(x + key.r + 5, row + 30, key.text)) + 24
    if note:
        text(WIDTH - 4, row + 48, note, size=10, colour=muted, ha="right")
    buffer = io.BytesIO()
    # The same map gives the same file: no date in it, and no random ids.
    with matplotlib.rc_context({"svg.hashsalt": "climpact"}):
        fig.savefig(buffer, format=kind, metadata={"Date": None} if kind == "svg" else None)
    return buffer.getvalue()


def key_items(la: Layer) -> list[tuple[str, bool, str]]:
    """The key's marks, ``(direction, significant, words)``: the four triangles always, a
    circle and a cross when the map has one."""
    seen = {m.direction for m in la.marks}
    items = [
        ("increase", True, _("Increase, significant")),
        ("increase", False, _("Increase, not significant")),
        ("decrease", True, _("Decrease, significant")),
        ("decrease", False, _("Decrease, not significant")),
    ]
    if "flat" in seen:
        items.append(("flat", False, _("No change")))
    if "none" in seen:
        items.append(("none", False, _("No trend")))
    return items
