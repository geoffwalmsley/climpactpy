"""GHCN-Daily, NOAA's archive of daily station records (Menne et al. 2012).

``get_station_list()`` gives every station with rain or temperatures, ``search()`` picks some
of them, ``get_record()`` downloads one and ``station_lines()`` writes it as a Climpact text
file. ``reference/fetch_ghcn.py`` makes the parity tests' input files with the same code.

What is downloaded is kept in the user's cache folder (``$CLIMPACT_CACHE`` changes it). When a
newer copy can't be downloaded, the kept one is used and says so (``problem``).
"""

from __future__ import annotations

import csv
import datetime as dt
import http.client
import math
import os
import re
import shutil
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import pandas as pd
from platformdirs import user_cache_path

VARIABLES = ("prcp", "tmax", "tmin")
_ELEMENTS = {"PRCP": "prcp", "TMAX": "tmax", "TMIN": "tmin"}

LIST_URL = "https://www.ncei.noaa.gov/pub/data/ghcn/daily/{name}"
RECORD_URL = (
    "https://www.ncei.noaa.gov/data/global-historical-climatology-network-daily/access/{id}.csv"
)
# The ids are 11 characters. Some networks in the United States use lower case, - and _.
_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_LISTS = ("ghcnd-stations.txt", "ghcnd-inventory.txt", "ghcnd-countries.txt")
LIST_DAYS = 30  # NOAA updates the list about once a week, but the stations change little
RECORD_DAYS = 1

DATASET = "GHCN-Daily (Global Historical Climatology Network - Daily), Version 3, NOAA NCEI"
TERMS = (
    "NOAA's data are free to use. Records that other countries gave to NOAA may be for research, "
    "education and other non-commercial use only: ask the national weather service before you "
    "sell or pass on their data commercially."
)


def citation(accessed: dt.date) -> str:
    """How NOAA asks to be cited (GHCN-Daily's readme.txt), for data of one day."""
    return (
        "Menne, M.J., I. Durre, B. Korzeniewski, S. McNeill, K. Thomas, X. Yin, S. Anthony, "
        "R. Ray, R.S. Vose, B.E. Gleason, and T.G. Houston, 2012: Global Historical Climatology "
        "Network - Daily (GHCN-Daily), Version 3. NOAA National Climatic Data Center. "
        f"https://doi.org/10.7289/V5D21VHZ, accessed {accessed.isoformat()}. "
        "Menne, M.J., I. Durre, R.S. Vose, B.E. Gleason, and T.G. Houston, 2012: An overview of "
        "the Global Historical Climatology Network-Daily database. Journal of Atmospheric and "
        "Oceanic Technology, 29, 897-910. https://doi.org/10.1175/JTECH-D-11-00103.1"
    )


class SourceError(ValueError):
    """The archive can't be reached, or doesn't have what was asked for."""


class _NotFound(SourceError):
    pass


# ---- downloads ---------------------------------------------------------------------------


def cache_dir() -> Path:
    if folder := os.environ.get("CLIMPACT_CACHE"):
        return Path(folder) / "ghcn"
    return user_cache_path("climpact", appauthor=False) / "ghcn"


def fetch(url: str, path: Path) -> None:
    """Download to ``path``, which is replaced only by a complete file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    try:
        with urllib.request.urlopen(url, timeout=60) as response, part.open("wb") as f:
            shutil.copyfileobj(response, f)
            expected = response.headers.get("Content-Length")
        if expected is not None and part.stat().st_size != int(expected):
            raise SourceError(f"the download of {url} stopped before the end: try again")
        part.replace(path)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise _NotFound(f"{url} does not exist") from None
        raise SourceError(f"NOAA's server answered {exc.code} {exc.reason} for {url}") from None
    except urllib.error.URLError as exc:
        raise SourceError(f"NOAA's server can't be reached ({exc.reason})") from None
    except (TimeoutError, ConnectionError, http.client.HTTPException) as exc:
        raise SourceError(f"the download of {url} failed ({exc or type(exc).__name__})") from None
    finally:
        part.unlink(missing_ok=True)


def _day(path: Path) -> dt.date:
    return dt.date.fromtimestamp(path.stat().st_mtime)


def _is_older(path: Path, days: int) -> bool:
    return dt.date.today() - _day(path) >= dt.timedelta(days=days)


def _nothing(message: str) -> None:
    pass


# ---- the station list --------------------------------------------------------------------


_TEXT = ("id", "name", "state", "country_code", "country")
_YEARS = tuple(f"{v}_{end}" for v in VARIABLES for end in ("first", "last"))


@dataclass(frozen=True)
class StationList:
    """Every station with rain, tmax or tmin.

    ``table`` has a row per station: ``id``, ``name``, ``state``, ``country_code``,
    ``country``, ``lat``, ``lon``, ``elevation`` (m), and the first and last year with a value
    of each variable, ``prcp_first``, ``prcp_last`` and so on (NaN without the variable).
    """

    table: pd.DataFrame
    downloaded: dt.date
    problem: str = ""  # why a newer list could not be downloaded


def _parse_lists(stations: Path, inventory: Path, countries: Path) -> pd.DataFrame:
    """The three fixed-width files as one table. Their layout is in GHCN-Daily's readme.txt."""
    names = {}
    for line in countries.read_text(encoding="utf-8").splitlines():
        names[line[:2]] = line[3:].strip()

    years: dict[str, dict[str, int]] = {}
    with inventory.open(encoding="utf-8") as f:
        for line in f:
            if variable := _ELEMENTS.get(line[31:35]):
                station = years.setdefault(line[:11], {})
                station[f"{variable}_first"] = int(line[36:40])
                station[f"{variable}_last"] = int(line[41:45])

    rows = []
    with stations.open(encoding="utf-8") as f:
        for line in f:
            if (found := years.get(line[:11])) is None:
                continue
            elevation = float(line[31:37])
            rows.append(
                {
                    "id": line[:11],
                    "name": " ".join(line[41:71].split()),
                    "state": line[38:40].strip(),
                    "country_code": line[:2],
                    "country": names.get(line[:2], ""),
                    "lat": float(line[12:20]),
                    "lon": float(line[21:30]),
                    "elevation": math.nan if elevation <= -999 else elevation,
                    **found,
                }
            )
    if not rows:
        raise SourceError("NOAA's station list has no stations: its layout may have changed")
    return pd.DataFrame(rows, columns=[*_TEXT, "lat", "lon", "elevation", *_YEARS])


def _read_list(path: Path) -> pd.DataFrame:
    # Without pandas' own missing codes: NA could be a name.
    blank = dict.fromkeys(("elevation", *_YEARS), [""])
    text = dict.fromkeys(_TEXT, str)
    return pd.read_csv(path, dtype=text, keep_default_na=False, na_values=blank)


def get_station_list(refresh: bool = False, say: Callable[[str], None] = _nothing) -> StationList:
    """The station list, downloaded again when the kept copy is a month old."""
    kept = cache_dir() / "stations.csv.gz"
    problem = ""
    if refresh or not kept.exists() or _is_older(kept, LIST_DAYS):
        say("Downloading NOAA's list of stations (48 MB, once a month)")
        parts = [kept.with_name(name) for name in _LISTS]
        try:
            for part in parts:
                fetch(LIST_URL.format(name=part.name), part)
            table = _parse_lists(*parts)
            new = kept.with_name(f"{os.getpid()}.part.csv.gz")
            table.to_csv(new, index=False)
            new.replace(kept)
        except SourceError as exc:
            if not kept.exists():
                raise SourceError(
                    f"{exc}. No list of stations has been downloaded yet, so an internet "
                    "connection is needed"
                ) from None
            problem = str(exc)
        finally:
            for part in parts:
                part.unlink(missing_ok=True)
    return StationList(_read_list(kept), _day(kept), problem)


def _find_country(table: pd.DataFrame, country: str) -> str:
    """The code of a country given by its name, part of it, or its code."""
    names = dict(zip(table["country_code"], table["country"], strict=True))
    wanted = country.strip().casefold()
    exact = [c for c, name in names.items() if wanted in (c.casefold(), name.casefold())]
    if len(exact) == 1:
        return exact[0]
    # One country can hold the name of another: "Gibraltar [United Kingdom]".
    part = sorted((name, c) for c, name in names.items() if wanted in name.casefold())
    if len(part) == 1:
        return part[0][1]
    if not part:
        raise SourceError(f"no stations in a country named {country!r}")
    listed = ", ".join(f"{name} ({c})" for name, c in part)
    raise SourceError(f"several countries match {country!r}: {listed}. Give the name or the code")


def distance_km(lat: float, lon: float, lats: np.ndarray, lons: np.ndarray) -> np.ndarray:
    """Great-circle distances (haversine)."""
    a, b = np.radians(lat), np.radians(np.asarray(lats, dtype=float))
    half = np.radians(np.asarray(lons, dtype=float) - lon) / 2
    h = np.sin((b - a) / 2) ** 2 + np.cos(a) * np.cos(b) * np.sin(half) ** 2
    return 2 * 6371.0 * np.arcsin(np.sqrt(np.clip(h, 0, 1)))


def search(
    table: pd.DataFrame,
    text: str = "",
    *,
    country: str = "",
    near: tuple[float, float] | None = None,
    within_km: float | None = None,
    variables: tuple[str, ...] = VARIABLES,
    years: tuple[int, int] | None = None,
    min_years: int = 0,
) -> pd.DataFrame:
    """The stations that match everything given, nearest first with ``near``, otherwise those
    with the longest records first.

    ``text`` is an id, or words of the name. A station must have all of ``variables``.
    ``first`` and ``last`` in the result are the years that all of them reach: ``years`` and
    ``min_years`` go by these. There may be gaps between, which NOAA's list doesn't show.
    """
    found = table
    if text.strip():
        words = text.casefold().split()
        names = found["name"].str.casefold()
        match = np.logical_and.reduce([names.str.contains(w, regex=False) for w in words])
        found = found[match | (found["id"].str.casefold() == text.strip().casefold())]
    if country.strip():
        found = found[found["country_code"] == _find_country(table, country)]
    first = found[[f"{v}_first" for v in variables]].max(axis=1, skipna=False)
    last = found[[f"{v}_last" for v in variables]].min(axis=1, skipna=False)
    found = found.assign(first=first, last=last)[first <= last]
    found = found.astype({"first": int, "last": int})
    if years is not None:
        found = found[(found["first"] <= years[0]) & (found["last"] >= years[1])]
    found = found[found["last"] - found["first"] + 1 >= min_years]
    if near is not None:
        km = distance_km(*near, found["lat"].to_numpy(), found["lon"].to_numpy())
        found = found.assign(km=km).sort_values(["km", "id"])
        if within_km is not None:
            found = found[found["km"] <= within_km]
    else:
        length = found["last"] - found["first"]
        found = found.assign(_length=-length).sort_values(["_length", "name", "id"])
        found = found.drop(columns="_length")
    return found.reset_index(drop=True)


# ---- one station -------------------------------------------------------------------------


@dataclass(frozen=True)
class Record:
    """A station's daily values, in mm and °C.

    ``values`` has the columns ``prcp``, ``tmax`` and ``tmin`` and a row, by date, for each day
    of the source file. ``flagged`` has the same shape and is true where NOAA's checks failed;
    those values are missing in ``values``.
    """

    id: str
    name: str
    lat: float
    lon: float
    elevation: float
    values: pd.DataFrame
    flagged: pd.DataFrame
    path: Path
    downloaded: dt.date
    problem: str = ""  # why a newer copy could not be downloaded

    @property
    def period(self) -> tuple[dt.date, dt.date] | None:
        """The first and last day with a value; None without any."""
        days = self.values.dropna(how="all").index
        return (days.min().date(), days.max().date()) if len(days) else None


def _number(text: str) -> float:
    try:
        return float(text)
    except ValueError:
        return math.nan


def read_record(path: str | Path) -> Record:
    """Read one of NOAA's CSV files by station.

    The values are in tenths of a mm or °C. A second attribute (QFLAG) that isn't blank means
    that the value failed NOAA's checks, so it is read as missing.
    """
    path = Path(path)
    dates: list[str] = []
    values: dict[str, list[float]] = {v: [] for v in VARIABLES}
    flagged: dict[str, list[bool]] = {v: [] for v in VARIABLES}
    first: dict[str, str] = {}
    with path.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            first = first or row
            if not row.get("DATE"):
                raise SourceError(f"{path.name} is not one of NOAA's files by station")
            dates.append(row["DATE"])
            for element, variable in _ELEMENTS.items():
                raw = (row.get(element) or "").strip()
                attributes = (row.get(f"{element}_ATTRIBUTES") or "").split(",")
                failed = bool(raw) and len(attributes) > 1 and bool(attributes[1].strip())
                flagged[variable].append(failed)
                values[variable].append(int(raw) / 10 if raw and not failed else math.nan)
    if not dates:
        raise SourceError(f"{path.name} has no data")
    index = pd.DatetimeIndex(pd.to_datetime(dates, format="%Y-%m-%d"), name="date")
    elevation = _number(first.get("ELEVATION") or "")
    return Record(
        id=(first.get("STATION") or path.stem).strip(),
        name=" ".join((first.get("NAME") or "").split()),
        lat=_number(first.get("LATITUDE") or ""),
        lon=_number(first.get("LONGITUDE") or ""),
        elevation=math.nan if elevation <= -999 else elevation,
        values=pd.DataFrame(values, index=index),
        flagged=pd.DataFrame(flagged, index=index),
        path=path,
        downloaded=_day(path),
    )


def get_record(
    station_id: str, refresh: bool = False, say: Callable[[str], None] = _nothing
) -> Record:
    """Download a station's record, unless today's copy is kept."""
    if not _ID.fullmatch(station_id):
        raise SourceError(f"{station_id!r} is not a GHCN-Daily station id, such as UK000056225")
    path = cache_dir() / "records" / f"{station_id}.csv"
    problem = ""
    if refresh or not path.exists() or _is_older(path, RECORD_DAYS):
        say(f"Downloading {station_id}")
        try:
            fetch(RECORD_URL.format(id=station_id), path)
        except _NotFound:
            raise SourceError(
                f"GHCN-Daily has no station {station_id}. Find the id with "
                "`climpact stations search`"
            ) from None
        except SourceError as exc:
            if not path.exists():
                raise
            problem = str(exc)
    return replace(read_record(path), problem=problem)


def _text(value: float) -> str:
    """As in Climpact's sample file: no trailing zeros, -99.9 for missing."""
    if math.isnan(value):
        return "-99.9"
    return "0" if value == 0 else f"{value:.1f}".removesuffix(".0")


def station_lines(record: Record, start: dt.date, end: dt.date) -> list[str]:
    """The lines of a Climpact text file, one for each day from ``start`` to ``end``: year,
    month, day, precipitation, maximum and minimum temperature, separated by tabs."""
    days = pd.date_range(start, end, freq="D")
    values = record.values.reindex(days)
    return [
        f"{day.year}\t{day.month}\t{day.day}\t{_text(p)}\t{_text(x)}\t{_text(n)}"
        for day, p, x, n in zip(days, values["prcp"], values["tmax"], values["tmin"], strict=True)
    ]


def completeness(record: Record, start: dt.date, end: dt.date) -> dict[str, float]:
    """The share of the days from ``start`` to ``end`` that have a value, 0 to 1."""
    days = pd.date_range(start, end, freq="D")
    share = record.values.reindex(days).notna().mean()
    return {v: float(share[v]) for v in VARIABLES}
