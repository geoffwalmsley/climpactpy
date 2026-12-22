"""What Find a station (#399, board ``FindStation.dc.html``) searches for and shows.

The page's whole state is its address (:class:`Query`): what is searched for, the page of the
list, the map's zoom, the station opened and those ticked. :func:`page` makes the page from it
and from what is kept of NOAA's list (:mod:`climpact_web.archive.service`); nothing here
downloads. What someone types can be a place (:mod:`climpact_web.archive.places`), a pair of
coordinates, a station's id, a country, or words of a station's name (:func:`resolve`).
"""

from __future__ import annotations

import calendar
import datetime as dt
import json
import re
import threading
from dataclasses import dataclass, field, replace
from urllib.parse import parse_qsl, urlencode

import numpy as np
import pandas as pd
from django.http import QueryDict
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from climpact_web.archive import places
from climpact_web.core import numbers
from climpact_web.stations import find_map
from climpact_web.stations.imports_page import and_list, quoted
from climpact_web.stations.station_file import VARIABLES, codes, codes_or

WITHIN = (25, 50, 100, 250, 500)  # km
YEARS = 30
ROWS = 12  # a page of the list
NEAREST = 5  # stations listed when none is within the distance
FEW = 10  # a country with fewer long records than this has few public ones
OTHER_PLACES = 4  # of the same name, offered under the form
NEARLY_COMPLETE = 15  # days missing in a year, at most (the board, and the review table)
ENOUGH = 5 / 6  # of the base period's years, for "covers the base period"
SHORT, RAIN = "short", "rain"  # what ``show`` can add to, or have instead of, the list

# The chart of the first and last years: its first year, and its width in pixels.
SPAN_FROM, SPAN_WIDTH = 1880, 220


# ---- the address -------------------------------------------------------------------------


def _number(text: str | None, default: int, least: int, most: int) -> int:
    try:
        return min(max(int(text or ""), least), most)
    except ValueError:
        return default


@dataclass(frozen=True)
class Query:
    q: str = ""
    within: int = 100
    country: str = ""  # GHCN-Daily's code
    must: tuple[str, ...] = VARIABLES
    years: int = YEARS
    show: str = ""
    page: int = 1
    zoom: int = 0
    station: str = ""  # opened
    choose: tuple[str, ...] = ()  # ticked

    @classmethod
    def read(cls, data: QueryDict) -> Query:
        """From an address or a form. What it can't be is the default."""
        from climpact.sources.ghcn import is_station_id

        within = _number(data.get("within"), 100, 0, 10_000)
        must = tuple(v for v in VARIABLES if v in data.getlist("must"))
        show, station = data.get("show", ""), data.get("station", "")
        return cls(
            q=" ".join(data.get("q", "").replace("\x00", "").split())[:100],
            within=within if within in WITHIN else 100,
            country=re.sub(r"[^A-Z]", "", data.get("country", "").upper())[:2],
            must=must or VARIABLES,
            years=_number(data.get("years"), YEARS, 1, 300),
            show=show if show in (SHORT, RAIN) else "",
            page=_number(data.get("page"), 1, 1, 100_000),
            zoom=_number(data.get("zoom"), 0, find_map.ZOOMS[0], find_map.ZOOMS[-1]),
            station=station if is_station_id(station) else "",
            choose=tuple(dict.fromkeys(i for i in data.getlist("choose") if is_station_id(i)))[
                :100
            ],
        )

    def encoded(self, **changes) -> str:
        """The address's query, without what is the default."""
        chosen, default = replace(self, **changes), Query()
        return urlencode(
            {
                name: value
                for name in default.__dataclass_fields__
                if (value := getattr(chosen, name)) != getattr(default, name)
            },
            doseq=True,
        )

    def with_set(self, text: str) -> Query:
        """With what a button changes: ``page=2``."""
        data = QueryDict(self.encoded(), mutable=True)
        for name, value in parse_qsl(text, keep_blank_values=True):
            data[name] = value
            if name == "q":
                data.update({"show": "", "zoom": "0", "station": ""})
            if name != "zoom":
                data["page"] = value if name == "page" else "1"
        return Query.read(data)

    def toggled(self, station: str) -> Query:
        if station in self.choose:
            return replace(self, choose=tuple(i for i in self.choose if i != station))
        return replace(self, choose=(*self.choose, station))

    @property
    def is_default_filter(self) -> bool:
        return self.must == VARIABLES and self.years == YEARS


# ---- what is searched for ----------------------------------------------------------------


@dataclass(frozen=True)
class Centre:
    lat: float
    lon: float
    name: str
    country_code: str = ""
    country: str = ""


@dataclass
class Target:
    """What the text in the first field is. ``kind``: ``near`` a place or a point, ``one``
    station, ``country``, ``names`` (stations with these words in their name), ``unknown``,
    or ``world``: nothing was asked for."""

    kind: str
    centre: Centre | None = None
    others: list[places.Place] = field(default_factory=list)
    country: str = ""  # its code


_NUMBER = r"([-+]?\d{1,3}(?:\.\d+)?)\s*°?\s*"
_COORDINATES = re.compile(rf"{_NUMBER}([NS]?)\s*[,;\s]\s*{_NUMBER}([EW]?)", re.IGNORECASE)


def coordinates(text: str) -> tuple[float, float] | None:
    """``−30.30, 153.11`` or ``30.30° S 153.11° E``: a latitude and a longitude."""
    text = text.strip().replace(numbers.MINUS, "-").replace("–", "-")
    match = _COORDINATES.fullmatch(text)
    if not match:
        return None
    lat, lon = float(match[1]), float(match[3])
    if match[2].upper() == "S":
        lat = -abs(lat)
    if match[4].upper() == "W":
        lon = -abs(lon)
    return (lat, lon) if abs(lat) <= 90 and abs(lon) <= 180 else None


def point_text(lat: float, lon: float) -> str:
    """Coordinates as the field takes them back."""
    return f"{numbers.minus(f'{lat:.2f}')}, {numbers.minus(f'{lon:.2f}')}"


def resolve(query: Query, table: pd.DataFrame, countries: dict[str, str]) -> Target:
    if not query.q:
        return Target("country", country=query.country) if query.country else Target("world")
    if point := coordinates(query.q):
        return Target("near", Centre(*point, numbers.coordinates(*point)))
    station = table[table["id"] == query.q.upper()]
    if station.empty:
        station = table[table["id"] == query.q]
    if len(station):
        row = station.iloc[0]
        return Target("one", Centre(row["lat"], row["lon"], "", row["country_code"]))
    wanted = places.key(query.q)
    named = {places.key(name): code for code, name in countries.items()}
    if code := named.get(wanted) or places.countries().get(wanted, ("",))[0]:
        if query.country in ("", code):
            return Target("country", country=code)
    if found := places.find(query.q, query.country):
        first, others = found[0], found[1 : OTHER_PLACES + 1]
        centre = Centre(first.lat, first.lon, first.name, first.country_code, first.country)
        return Target("near", centre, others)
    return Target("names" if wanted else "unknown")


# ---- the search --------------------------------------------------------------------------


@dataclass
class Found:
    """The stations for a target. ``fits`` is the list: what was asked for and, with
    ``show``, the shorter records too, or those with rain only instead."""

    fits: pd.DataFrame
    count: int  # that fit what was asked for, whatever ``show`` says
    short: int
    rain: int
    rings: pd.DataFrame | None = None  # rain only, for the map


def _near(table: pd.DataFrame, centre: Centre, km: float) -> pd.DataFrame:
    from climpact.sources.ghcn import distance_km

    away = distance_km(centre.lat, centre.lon, table["lat"].to_numpy(), table["lon"].to_numpy())
    return table[away <= km]


def look(query: Query, target: Target, table: pd.DataFrame) -> Found:
    from climpact.sources import ghcn

    near = None
    if target.kind == "one":
        text = query.q
        row = table[table["id"].isin([text, text.upper()])].iloc[:1]
        has = tuple(v for v in VARIABLES if row[f"{v}_first"].notna().all())
        return Found(ghcn.search(row, variables=has), 1, 0, 0)
    code = query.country or target.country
    if code:
        table = table[table["country_code"] == code]
    if target.kind == "near":
        near = (target.centre.lat, target.centre.lon)
        table = _near(table, target.centre, query.within)
    text = query.q if target.kind == "names" else ""
    every = ghcn.search(table, text, near=near, variables=query.must)
    long = every["last"] - every["first"] + 1 >= query.years
    fits, rings = every[long], None
    if "prcp" in query.must and len(query.must) > 1:
        rings = ghcn.search(table, text, near=near, variables=("prcp",))
        rings = rings[~rings["id"].isin(every["id"])]
    listed = {SHORT: every, RAIN: rings}.get(query.show)
    listed = fits if listed is None else listed
    return Found(
        listed.reset_index(drop=True),
        len(fits),
        len(every) - len(fits),
        0 if rings is None else len(rings),
        rings,
    )


def nearest(query: Query, centre: Centre, table: pd.DataFrame) -> pd.DataFrame:
    """The nearest stations that fit, however far."""
    from climpact.sources import ghcn

    if query.country:
        table = table[table["country_code"] == query.country]
    near = (centre.lat, centre.lon)
    found = ghcn.search(table, near=near, variables=query.must, min_years=query.years)
    return found.head(NEAREST)


# What is made from the whole list, once for each list: the countries, and the world map for
# the last filter.
_lock = threading.Lock()
_made: dict = {"table": None}


def _once(table: pd.DataFrame, name: str, key, make):
    with _lock:
        if _made["table"] is not table:
            _made.clear()
            _made["table"] = table
        if name not in _made or _made[name][0] != key:
            _made[name] = key, make()
        return _made[name][1]


def countries(table: pd.DataFrame) -> dict[str, str]:
    """The countries with a station: their names by GHCN-Daily's code, in order."""

    def make():
        pairs = table[["country_code", "country"]].drop_duplicates()
        named = pairs[pairs["country"].fillna("") != ""].sort_values("country")
        return dict(zip(named["country_code"], named["country"], strict=True))

    return _once(table, "countries", None, make)


@dataclass(frozen=True)
class World:
    count: int
    squares: str
    coast: str


def world(query: Query, table: pd.DataFrame) -> World:
    from climpact.sources import ghcn

    def make():
        found = ghcn.search(table, variables=query.must, min_years=query.years)
        squares = find_map.world_squares(found["lat"], found["lon"])
        return World(len(found), squares, find_map.world_coast())

    return _once(table, "world", (query.must, query.years), make)


# ---- the words ---------------------------------------------------------------------------


def names_of(variables) -> list[str]:
    return [codes([v]) for v in variables]


def filter_text(query: Query) -> str:
    """ "PR, TX and TN for 30 years or more"."""
    return ngettext(
        "%(variables)s for %(count)d year or more",
        "%(variables)s for %(count)d years or more",
        query.years,
    ) % {"variables": and_list(names_of(query.must)), "count": query.years}


def km_text(km: float) -> str:
    return _("%(km)s km") % {"km": numbers.grouped(round(km))}


def heading(query: Query, target: Target, found: Found, country: str) -> tuple[str, str]:
    """The list's heading, and which stations they are."""
    count = len(found.fits)
    if query.show == RAIN:
        text = ngettext(
            "%(count)s station with rain only", "%(count)s stations with rain only", count
        )
    else:
        text = ngettext("%(count)s station", "%(count)s stations", count)
    text %= {"count": numbers.grouped(count)}
    if target.kind == "near":
        note = _("within %(km)s of %(place)s, nearest first") % {
            "km": km_text(query.within),
            "place": target.centre.name,
        }
    elif target.kind == "one":
        note = _("with this id")
    elif target.kind == "country":
        note = _("in %(country)s, the longest records first") % {"country": country}
    else:
        note = _("with %(words)s in the name, the longest records first") % {
            "words": quoted(query.q)
        }
    return text, note


@dataclass
class Nothing:
    """What the page says when no station fits."""

    title: str
    text: str
    wider: int = 0  # km, the next distance to try


def nothing(query: Query, target: Target, found: Found, table: pd.DataFrame, country: str):
    asked = filter_text(query)
    service = _(
        "The national weather service may have them: ask for daily values, and add the file "
        "it sends as it is."
    )
    if target.kind == "names" and not found.short and not found.rain:
        return Nothing(
            _("No place or station is called %(text)s") % {"text": quoted(query.q)},
            _(
                "Climpact knows towns with more than 5,000 people. Try a larger town nearby, "
                "part of a station's name, or coordinates."
            ),
        )
    if target.kind == "near":
        title = _("No station within %(km)s of %(place)s fits") % {
            "km": km_text(query.within),
            "place": target.centre.name,
        }
        if found.short or found.rain:
            text = _("GHCN-Daily has none there with %(asked)s.") % {"asked": asked}
        elif len(query.must) > 1 and "prcp" in query.must:
            text = _(
                "GHCN-Daily has none there with %(asked)s, nor with shorter records or rain only."
            ) % {"asked": asked}
        else:
            text = _("GHCN-Daily has none there with %(asked)s, nor with shorter records.") % {
                "asked": asked
            }
        code = target.centre.country_code
        name = target.centre.country
        if code and _long_records(query, code, table) < FEW:
            text += " " + _("Few records from %(country)s are public.") % {"country": name}
        wider = next((km for km in WITHIN if km > query.within), 0)
        return Nothing(title, f"{text} {service}", wider)
    where = country if target.kind == "country" else quoted(query.q)
    title = _("No station in %(country)s fits") if target.kind == "country" else ""
    title = title or _("No station with %(country)s in its name fits")
    text = _("GHCN-Daily has none with %(asked)s.") % {"asked": asked}
    return Nothing(title % {"country": where}, f"{text} {service}")


def _long_records(query: Query, code: str, table: pd.DataFrame) -> int:
    from climpact.sources import ghcn

    table = table[table["country_code"] == code]
    return len(ghcn.search(table, variables=query.must, min_years=query.years))


# ---- the list ----------------------------------------------------------------------------


@dataclass
class Row:
    id: str
    name: str
    km: str
    years: str
    alt: str
    bars: dict[str, str]
    chosen: bool
    opened: bool


class Spans:
    """The small chart of each row: the first and last year of each variable."""

    width = SPAN_WIDTH

    def __init__(self, base: tuple[int, int], today: dt.date | None = None):
        last = (today or dt.date.today()).year
        self.per_year = SPAN_WIDTH / (last + 1 - SPAN_FROM)
        self.base_x = self.x(base[0])
        self.base_width = round(self.x(base[1] + 1) - self.base_x, 1)
        self.ticks = [{"x": self.x(y), "text": str(y)} for y in (1900, 1950, 2000)]

    def x(self, year: int) -> float:
        return round(min(max((year - SPAN_FROM) * self.per_year, 0), SPAN_WIDTH), 1)

    def bar(self, first: int, last: int, y: int) -> str:
        start = min(self.x(first), SPAN_WIDTH - 2)
        return f"M{start} {y}H{max(self.x(last + 1), start + 2)}"


def _rows(shown: pd.DataFrame, query: Query, spans: Spans, with_country: bool) -> list[Row]:
    rows = []
    for s in shown.to_dict("records"):
        bars, alt = {}, []
        for k, v in enumerate(VARIABLES):
            first, last = s[f"{v}_first"], s[f"{v}_last"]
            if first == first:  # not NaN
                bars[v] = spans.bar(int(first), int(last), 5 + 6 * k)
                alt.append(
                    _("%(variable)s %(first)d to %(last)d")
                    % {"variable": codes([v]), "first": first, "last": last}
                )
            else:
                alt.append(_("no %(variable)s") % {"variable": codes([v])})
        name = f"{s['name']}, {s['country']}" if with_country and s["country"] else s["name"]
        rows.append(
            Row(
                id=s["id"],
                name=name,
                km=km_text(s["km"]) if "km" in s else "",
                years=f"{s['first']}–{s['last']}",
                alt=", ".join(alt),
                bars=bars,
                chosen=s["id"] in query.choose,
                opened=s["id"] == query.station,
            )
        )
    return rows


@dataclass
class Page:
    """Everything between the form and the foot."""

    query: Query
    target: Target
    found: Found
    heading: str
    note: str
    rows: list[Row]
    spans: Spans
    years_label: str  # the column of the years that all variables asked for have
    has_distance: bool
    nothing: Nothing | None
    map: find_map.Map | None
    map_alt: str
    map_key: list[str]
    first: int  # the page's first row, from 1
    last: int
    total: int
    previous: int = 0
    next: int = 0
    base: tuple[int, int] = (1971, 2000)

    @property
    def also(self) -> list[dict]:
        """What the filter leaves out, or how to go back: a button for each."""
        query, found = self.query, self.found
        out = []
        if query.show:
            back = ngettext("%(count)d with %(asked)s", "%(count)d with %(asked)s", found.count) % {
                "count": found.count,
                "asked": filter_text(query),
            }
            out.append({"set": "show=", "text": back})
        if found.short and query.show != SHORT:
            text = ngettext(
                "%(count)s with a shorter record", "%(count)s with shorter records", found.short
            )
            out.append(
                {"set": "show=short", "text": text % {"count": numbers.grouped(found.short)}}
            )
        if found.rain and query.show != RAIN:
            text = _("%(count)s with rain only") % {"count": numbers.grouped(found.rain)}
            out.append({"set": "show=rain", "text": text})
        return out


def _map(query: Query, target: Target, found: Found, shown, rows: list[Row], listed) -> tuple:
    """The map with its alternative text and key."""
    from climpact.sources import ghcn

    centre = target.centre
    away = target.kind == "near" and shown is not None and "km" in shown and len(shown)
    if target.kind in ("near", "one"):
        reach = query.within
        if away and listed is not found.fits:  # the nearest that fit
            reach = max(float(shown["km"].max()), query.within)
        view = find_map.around(centre.lat, centre.lon, reach)
    elif len(listed):
        view = find_map.fitting(listed["lat"], listed["lon"])
    else:
        return None, "", []
    view = view.zoomed(query.zoom)
    pins = [
        find_map.Pin(
            r.id,
            r.name,
            round(float(view.x(lon)), 1),
            round(float(view.y(lat)), 1),
            r.chosen,
            r.opened,
        )
        for r, lat, lon in zip(rows, shown["lat"], shown["lon"], strict=True)
    ]
    pins.sort(key=lambda p: (p.opened, p.chosen))  # drawn last, so on top
    drawn = find_map.draw(view, pins, centre.name if target.kind == "near" else "")
    rest = listed[~listed["id"].isin(shown["id"])]
    drawn.others = find_map.dots(view, rest["lat"], rest["lon"])
    if 0 < found.rain <= find_map.MOST_RINGS and query.show != RAIN:
        drawn.rings = find_map.rings(view, found.rings["lat"], found.rings["lon"])
    key = []
    if target.kind == "near":
        drawn.circle = round(query.within / view.km, 1)
        drawn.cross = (find_map.WIDTH / 2, find_map.HEIGHT / 2)
        key.append(_("Circle: %(km)s.") % {"km": km_text(query.within)})
    if query.zoom < find_map.ZOOMS[-1]:
        drawn.zoom_in = query.zoom + 1
    if query.zoom > find_map.ZOOMS[0]:
        drawn.zoom_out = query.zoom - 1
    if len(listed):
        key.append(_("Dots: the stations in the list, blue when chosen."))
    if drawn.others:
        key.append(_("Smaller dots: those on its other pages."))
    if drawn.rings:
        key.append(_("Small rings: rain only."))
    if target.kind == "near" and len(shown):
        far = ghcn.distance_km(centre.lat, centre.lon, shown["lat"], shown["lon"]).max()
        alt = ngettext(
            "Map around %(place)s with the %(count)d station listed, at most %(km)s away.",
            "Map around %(place)s with the %(count)d stations listed, at most %(km)s away.",
            len(shown),
        ) % {"place": centre.name, "count": len(shown), "km": km_text(far)}
    elif target.kind == "near":
        alt = _("Map around %(place)s. It has no station that fits.") % {"place": centre.name}
    else:
        alt = ngettext(
            "Map of the %(count)d station listed.",
            "Map of the %(count)d stations listed.",
            len(shown),
        ) % {"count": len(shown)}
    return drawn, alt, key


def page(query: Query, table: pd.DataFrame, base: tuple[int, int]) -> Page | None:
    """The results; None when nothing is searched for (the world map shows then)."""
    names = countries(table)
    target = resolve(query, table, names)
    if target.kind == "world":
        return None
    code = query.country or target.country
    country = names.get(code) or places.countries().get(places.key(query.q), ("", code))[1]
    if target.kind == "unknown":
        found = Found(table.iloc[:0].assign(first=0, last=0), 0, 0, 0)
    else:
        found = look(query, target, table)
    listed, none = found.fits, None
    text, note = heading(query, target, found, country)
    if not len(listed):
        none = nothing(query, target, found, table, country)
        if target.kind == "near":
            listed = nearest(query, target.centre, table)
            text = _("The nearest that fit")
            note = _("their climate may differ: distance, height and the coast matter")
    pages = max(-(-len(listed) // ROWS), 1)
    number = min(query.page, pages)
    shown = listed.iloc[(number - 1) * ROWS : number * ROWS]
    spans = Spans(base)
    rows = _rows(shown, query, spans, with_country=none is not None)
    drawn, alt, key = _map(query, target, found, shown, rows, listed)
    kept = ("prcp",) if query.show == RAIN else query.must
    if target.kind == "one":
        kept = tuple(v for v in VARIABLES if v in rows[0].bars)
    return Page(
        query=query,
        target=target,
        found=found,
        heading=text,
        note=note,
        rows=rows,
        spans=spans,
        years_label=_("All three") if len(kept) == 3 else _("Years of %(v)s") % {"v": codes(kept)},
        has_distance="km" in shown,
        nothing=none,
        map=drawn,
        map_alt=alt,
        map_key=key,
        first=(number - 1) * ROWS + 1,
        last=(number - 1) * ROWS + len(shown),
        total=len(listed),
        previous=number - 1,
        next=number + 1 if number < pages else 0,
        base=base,
    )


# ---- an opened station's record ----------------------------------------------------------


@dataclass
class Record:
    """A record's years, as NOAA has them (:class:`~climpact_web.archive.service.Fetched`),
    against the base period."""

    id: str
    name: str
    line: str
    covers: bool
    verdict: str
    alt: str
    labels: list[str]
    good: str  # paths in a box of ``width`` years by 72
    poor: str
    first: int
    width: int
    base_x: int
    base_width: int
    ticks: list[dict]
    days: list[str]  # the base period's days with a value, for each variable
    years: list[str]  # its nearly complete years
    checks: str
    older: dt.date | None  # the day of the copy, when NOAA had no newer one to give


def _length(year: int) -> int:
    return 366 if calendar.isleap(year) else 365


def failed_checks(fetched) -> int:
    source = json.loads(fetched.source.read_text(encoding="utf-8"))["source"]
    return sum(source["failed_checks_read_as_missing"].values())


def record(fetched, base: tuple[int, int]) -> Record:
    start, end = base
    total = end - start + 1
    first, last = fetched.first.year, fetched.last.year
    low, high = min(first, start - 1), max(last, end + 1)
    width = high - low + 1
    good, poor, days, years, complete = [], [], [], [], {}
    for k, v in enumerate(VARIABLES):
        missing = fetched.missing[v]
        for year, gone in missing.items():
            if gone <= NEARLY_COMPLETE:
                good.append(f"M{year - low} {24 * k}h.86v20h-.86z")
            elif gone < _length(year):
                poor.append(f"M{year - low} {24 * k}h.86v20h-.86z")
        have = sum(_length(y) - missing[y] for y in range(start, end + 1) if y in missing)
        share = 100 * have / sum(_length(y) for y in range(start, end + 1))
        # "100.0%" is for a base period without a day missing.
        days.append(_("%(percent)s%%") % {"percent": numbers.fixed(_down(share), 1)})
        complete[v] = sum(
            1 for y in range(start, end + 1) if y in missing and missing[y] <= NEARLY_COMPLETE
        )
        years.append(_("%(n)d of %(total)d") % {"n": complete[v], "total": total})
    has = [v for v in VARIABLES if any(gone < _length(y) for y, gone in fetched.missing[v].items())]
    counts = [complete[v] for v in has]
    covers = min(counts) >= ENOUGH * total
    if covers:
        verdict = _(
            "Covers the base period: at least %(n)d of its %(total)d years are nearly complete "
            "for %(variables)s."
        ) % {"n": min(counts), "total": total, "variables": and_list(names_of(has))}
    elif any(counts):
        verdict = _(
            "Covers part of the base period: %(years)s of its %(total)d years are nearly complete."
        ) % {
            "years": ", ".join(f"{codes([v])} {complete[v]}" for v in has),
            "total": total,
        }
    else:
        verdict = _(
            "Does not cover the base period: no year of %(start)d–%(end)d is nearly complete."
        ) % {"start": start, "end": end}
    if lacks := [v for v in VARIABLES if v not in has]:
        verdict += " " + _("It has no %(variables)s.") % {"variables": codes_or(lacks)}
    flagged = failed_checks(fetched)
    checks = _("No value failed NOAA's own checks.")
    if flagged:
        checks = ngettext(
            "%(count)s value failed NOAA's own checks and will be read as missing.",
            "%(count)s values failed NOAA's own checks and will be read as missing.",
            flagged,
        ) % {"count": numbers.grouped(flagged)}
    step = 25 if width > 90 else 10
    line = [fetched.id, numbers.coordinates(fetched.latitude, fetched.longitude)]
    if fetched.elevation is not None:
        line.append(_("%(m)s m") % {"m": numbers.number(round(fetched.elevation), 0)})
    line.append(f"{first}–{last}")
    return Record(
        id=fetched.id,
        name=fetched.name,
        line=" · ".join(filter(None, line)),
        covers=covers,
        verdict=verdict,
        alt=_("The years of %(variables)s, %(first)d to %(last)d. %(verdict)s")
        % {
            "variables": and_list(names_of(has)),
            "first": first,
            "last": last,
            "verdict": verdict,
        },
        labels=names_of(VARIABLES),
        good="".join(good),
        poor="".join(poor),
        first=low,
        width=width,
        base_x=start - low,
        base_width=total,
        ticks=[
            {"x": round(100 * (y - low + 0.5) / width, 2), "text": str(y)}
            for y in range(-(-low // step) * step, high + 1, step)
        ],
        days=days,
        years=years,
        checks=checks,
        older=fetched.downloaded if fetched.older_copy else None,
    )


def _down(share: float) -> float:
    return np.floor(share * 10) / 10 if share < 100 else share


# ---- the foot ----------------------------------------------------------------------------


def chosen(query: Query, table: pd.DataFrame | None) -> list[dict]:
    """The ticked stations, in the order they were ticked."""
    if table is None or not query.choose:
        return []
    rows = table[table["id"].isin(query.choose)]
    names = dict(zip(rows["id"], rows["name"], strict=True))
    return [{"id": i, "name": names[i]} for i in query.choose if i in names]


def foot(chosen: list[dict], most: int) -> dict:
    """The line beside the last button and the button's words. ``one``, ``many``, ``none``
    and the others are for the script, which changes them as stations are ticked."""
    count = len(chosen)
    line = {
        "none": _("Tick the stations you want, up to %(most)d at a time.") % {"most": most},
        "one": _(
            "1 station chosen: {names}. Next: the table of your stations. Nothing is added yet."
        ),
        "many": _(
            "{n} stations chosen: {names}. Next: the table of your stations. Nothing is added yet."
        ),
        "over": _("{n} stations chosen, and at most %(most)d can be fetched at a time.")
        % {"most": most},
    }
    button = {
        "none": _("Get the records"),
        "one": _("Get 1 record"),
        "many": _("Get {n} records"),
        "over": _("Get {n} records"),
    }
    kind = "none" if not count else "one" if count == 1 else "many" if count <= most else "over"
    names = ", ".join(c["name"] for c in chosen)

    def fill(text: str) -> str:
        return text.replace("{n}", str(count)).replace("{names}", names)

    return {
        "line": fill(line[kind]),
        "button": fill(button[kind]),
        "lines": line,
        "buttons": button,
    }
