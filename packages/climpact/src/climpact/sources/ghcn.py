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
import ssl
import time
import urllib.error
import urllib.parse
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
HOSTS = ("www.ncei.noaa.gov",)  # nothing is downloaded from anywhere else
# The ids are 11 characters. Some networks in the United States use lower case, - and _.
_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_LISTS = ("ghcnd-stations.txt", "ghcnd-inventory.txt", "ghcnd-countries.txt")
LIST_DAYS = 30  # NOAA updates the list about once a week, but the stations change little
RECORD_DAYS = 1
LIST_BYTES = 48_000_000  # the three files in December 2026, to show progress
# The most that is downloaded. The longest records were 18 MB in December 2026.
LIST_MAX_BYTES = 100_000_000
RECORD_MAX_BYTES = 50_000_000
_MAX_DAYS = 200_000  # in one record: 547 years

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


class NotFound(SourceError):
    """The archive has no such station."""


class Unavailable(SourceError):
    """The archive's server can't be reached, answers with an error or breaks off: it may
    work later."""


# ---- downloads ---------------------------------------------------------------------------


def cache_dir() -> Path:
    if folder := os.environ.get("CLIMPACT_CACHE"):
        return Path(folder) / "ghcn"
    return user_cache_path("climpact", appauthor=False) / "ghcn"


def _nothing(*args: object) -> None:
    pass


@dataclass(frozen=True)
class Download:
    """How to download. The command line uses the defaults; the web app sets all of it."""

    folder: Path | None = None  # where the files are kept; None for ``cache_dir()``
    proxy: str = ""  # an HTTP proxy; without one, those of the environment
    timeout: float = 60  # seconds without any answer
    seconds: float = math.inf  # for a whole file
    offline: bool = False  # don't try: use what is kept
    # Called with the bytes so far and in all (0 when not known). It may raise, to stop.
    progress: Callable[[int, int], None] = _nothing
    # Called with the file and the most bytes it can take, before it is downloaded.
    make_room: Callable[[Path, int], None] = _nothing

    def kept_in(self) -> Path:
        return self.folder or cache_dir()


class _SameHost(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        to = urllib.parse.urlsplit(newurl)
        if to.scheme != "https" or to.hostname not in HOSTS:
            raise Unavailable(f"NOAA's server sent the download on to {to.hostname}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(
    url: str,
    path: Path,
    how: Download = Download(),  # noqa: B008  (frozen)
    max_bytes: int = RECORD_MAX_BYTES,
    check: Callable[[Path], None] = _nothing,
) -> None:
    """Download to ``path``, which is replaced only by a complete file that ``check`` (given
    the new file, raises :class:`SourceError`) accepts."""
    if how.offline:
        raise Unavailable("NOAA's server can't be reached")
    path.parent.mkdir(parents=True, exist_ok=True)
    how.make_room(path, max_bytes)
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    proxies = [urllib.request.ProxyHandler({"https": how.proxy})] if how.proxy else []
    opener = urllib.request.build_opener(_SameHost, *proxies)
    deadline = time.monotonic() + how.seconds
    try:
        with opener.open(url, timeout=how.timeout) as response, part.open("wb") as f:
            # None is asked for. Refused, as the size limit is on what arrives.
            if response.headers.get("Content-Encoding", "identity") != "identity":
                raise SourceError(f"{url} came compressed")
            length = response.headers.get("Content-Length", "")
            expected = int(length) if length.isdecimal() else 0
            done = 0
            # read1 returns what has arrived, so a slow server can't hold the loop.
            while expected <= max_bytes and (chunk := response.read1(1 << 16)):
                done += len(chunk)
                if done > max_bytes:
                    break
                if time.monotonic() > deadline:
                    raise Unavailable(f"the download of {url} took over {how.seconds:.0f} s")
                f.write(chunk)
                how.progress(done, expected)
        if max(done, expected) > max_bytes:
            raise SourceError(f"{url} is larger than {max_bytes / 1e6:.0f} MB")
        if length.isdecimal() and done != expected:
            raise Unavailable(f"the download of {url} stopped before the end: try again")
        check(part)
        part.replace(path)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise NotFound(f"{url} does not exist") from None
        raise Unavailable(f"NOAA's server answered {exc.code} {exc.reason} for {url}") from None
    except urllib.error.URLError as exc:
        raise Unavailable(f"NOAA's server can't be reached ({exc.reason})") from None
    except (TimeoutError, ConnectionError, ssl.SSLError, http.client.HTTPException) as exc:
        raise Unavailable(f"the download of {url} failed ({exc or type(exc).__name__})") from None
    finally:
        part.unlink(missing_ok=True)


def _day(path: Path) -> dt.date:
    return dt.date.fromtimestamp(path.stat().st_mtime)


def _is_older(path: Path, days: int) -> bool:
    return dt.date.today() - _day(path) >= dt.timedelta(days=days)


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
    unavailable: bool = False  # the problem was the server's (Unavailable)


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


def _list_path(folder: Path) -> Path:
    return folder / "stations.csv.gz"


def kept_station_list(folder: Path | None = None) -> StationList | None:
    """The list as it was last downloaded, whatever its age; None before the first time."""
    kept = _list_path(folder or cache_dir())
    return StationList(_read_list(kept), _day(kept)) if kept.exists() else None


def _download_list(kept: Path, how: Download) -> None:
    parts = [kept.with_name(name) for name in _LISTS]
    before = 0

    def progress(done: int, total: int) -> None:
        how.progress(before + done, max(LIST_BYTES, before + total))

    try:
        for part in parts:
            fetch(
                LIST_URL.format(name=part.name),
                part,
                replace(how, progress=progress),
                LIST_MAX_BYTES - before,
            )
            before += part.stat().st_size
        try:
            table = _parse_lists(*parts)
        except (ValueError, IndexError) as exc:
            raise SourceError(f"NOAA's station list can't be read: {exc}") from None
        if kept.exists() and len(table) < (had := len(_read_list(kept))) / 2:
            raise SourceError(f"NOAA's station list has {len(table)} stations, and had {had}")
        new = kept.with_name(f"{os.getpid()}.part.csv.gz")
        try:
            table.to_csv(new, index=False)
            new.replace(kept)
        finally:
            new.unlink(missing_ok=True)
    finally:
        for part in parts:
            part.unlink(missing_ok=True)


def get_station_list(
    refresh: bool = False,
    say: Callable[[str], None] = _nothing,
    how: Download = Download(),  # noqa: B008
) -> StationList:
    """The station list, downloaded again when the kept copy is a month old."""
    kept = _list_path(how.kept_in())
    problem, unavailable = "", False
    if refresh or not kept.exists() or _is_older(kept, LIST_DAYS):
        say("Downloading NOAA's list of stations (48 MB, once a month)")
        try:
            _download_list(kept, how)
        except SourceError as exc:
            if not kept.exists():
                raise type(exc)(
                    f"{exc}. No list of stations has been downloaded yet, so an internet "
                    "connection is needed"
                ) from None
            problem, unavailable = str(exc), isinstance(exc, Unavailable)
    return StationList(_read_list(kept), _day(kept), problem, unavailable)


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
    unavailable: bool = False  # the problem was the server's (Unavailable)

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
    try:
        return _read_record(Path(path))
    except SourceError:
        raise
    except (csv.Error, ValueError) as exc:
        raise SourceError(f"{Path(path).name} can't be read: {exc}") from None


def _read_record(path: Path) -> Record:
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
            if len(dates) > _MAX_DAYS:
                raise SourceError(f"{path.name} has more than {_MAX_DAYS} days")
            for element, variable in _ELEMENTS.items():
                raw = (row.get(element) or "").strip()
                attributes = (row.get(f"{element}_ATTRIBUTES") or "").split(",")
                failed = bool(raw) and len(attributes) > 1 and bool(attributes[1].strip())
                flagged[variable].append(failed)
                values[variable].append(int(raw) / 10 if raw and not failed else math.nan)
    if not dates:
        raise SourceError(f"{path.name} has no data")
    index = pd.DatetimeIndex(pd.to_datetime(dates, format="%Y-%m-%d"), name="date")
    if index.has_duplicates:
        raise SourceError(f"{path.name} has the same day twice")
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


def is_station_id(text: str) -> bool:
    """Whether ``text`` could be an id: nothing else is ever put in an address."""
    return bool(_ID.fullmatch(text))


def get_record(
    station_id: str,
    refresh: bool = False,
    say: Callable[[str], None] = _nothing,
    how: Download = Download(),  # noqa: B008
) -> Record:
    """Download a station's record, unless today's copy is kept."""
    if not is_station_id(station_id):
        raise SourceError(f"{station_id!r} is not a GHCN-Daily station id, such as UK000056225")
    path = how.kept_in() / "records" / f"{station_id}.csv"
    if not refresh and path.exists() and not _is_older(path, RECORD_DAYS):
        return read_record(path)
    new: list[Record] = []

    def check(part: Path) -> None:
        record = read_record(part)
        if record.id != station_id:
            raise SourceError(f"NOAA's file for {station_id} has the station {record.id}")
        new.append(replace(record, path=path))

    say(f"Downloading {station_id}")
    try:
        fetch(RECORD_URL.format(id=station_id), path, how, RECORD_MAX_BYTES, check)
    except NotFound:
        raise NotFound(
            f"GHCN-Daily has no station {station_id}. Find the id with `climpact stations search`"
        ) from None
    except SourceError as exc:
        if not path.exists():
            raise
        unavailable = isinstance(exc, Unavailable)
        return replace(read_record(path), problem=str(exc), unavailable=unavailable)
    return new[0]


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


def missing_days(record: Record) -> pd.DataFrame:
    """The days of each year without a value: a row per year, from the first with a value to
    the last, and a column per variable. The days before the first value and after the last
    count too."""
    if record.period is None:
        return pd.DataFrame(columns=list(VARIABLES), index=pd.Index([], name="year"), dtype=int)
    first, last = (day.year for day in record.period)
    days = pd.date_range(dt.date(first, 1, 1), dt.date(last, 12, 31), freq="D", name="date")
    return record.values.reindex(days).isna().groupby(days.year).sum().rename_axis("year")
