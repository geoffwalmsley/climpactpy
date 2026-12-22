"""``climpact stations``."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
import re
import shlex
import sys
from pathlib import Path

import pandas as pd

from climpact.io.output_files import software_credit
from climpact.sources import ghcn
from climpact.sources.ghcn import VARIABLES, Record, SourceError

_LABELS = {"prcp": "rain", "tmax": "tmax", "tmin": "tmin"}


def _variables(text: str) -> tuple[str, ...]:
    names = tuple(dict.fromkeys(t.strip() for t in text.split(",") if t.strip()))
    if not names or set(names) - set(VARIABLES):
        raise argparse.ArgumentTypeError(f"expected some of {','.join(VARIABLES)}")
    return names


def _years(text: str) -> tuple[int, int]:
    match = re.fullmatch(r"(\d{4})-(\d{4})", text.strip())
    if not match or match[1] > match[2]:
        raise argparse.ArgumentTypeError("expected FIRST-LAST, such as 1961-1990")
    return int(match[1]), int(match[2])


def _positive(text: str) -> int:
    if not text.isdigit() or int(text) == 0:
        raise argparse.ArgumentTypeError("expected a whole number from 1")
    return int(text)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    actions = parser.add_subparsers(dest="action", required=True, metavar="{search,get}")

    find = actions.add_parser(
        "search",
        help="find stations by name, country or distance",
        description="Find stations in GHCN-Daily, NOAA's public archive of daily records. "
        "The first search downloads the list of stations (48 MB) and keeps it for a month.",
    )
    find.add_argument("text", nargs="*", metavar="WORDS", help="words of the name, or an id")
    find.add_argument("--country", default="", help="the country's name, or its code in the ids")
    find.add_argument(
        "--near", nargs=2, type=float, metavar=("LAT", "LON"), help="nearest to this place first"
    )
    find.add_argument(
        "--within", type=float, metavar="KM", help="with --near: at most this far away"
    )
    find.add_argument(
        "--variables",
        type=_variables,
        default=VARIABLES,
        metavar="LIST",
        help="what the station must have; prcp is rain (default: prcp,tmax,tmin)",
    )
    find.add_argument(
        "--years",
        type=_years,
        metavar="FIRST-LAST",
        help="years the records must reach, such as 1961-1990",
    )
    find.add_argument(
        "--min-years", type=int, default=0, metavar="N", help="length of the records at least"
    )
    find.add_argument(
        "--limit",
        type=_positive,
        default=20,
        metavar="N",
        help="how many to show (default: %(default)s)",
    )
    find.add_argument("--refresh", action="store_true", help="download the list again")

    get = actions.add_parser(
        "get",
        help="download stations and write Climpact station files",
        description="Download stations from GHCN-Daily and show how complete they are. With "
        "--out, also write a station file for each, ready for `climpact run`.",
    )
    get.add_argument("ids", nargs="+", metavar="ID", help="station ids, from the search")
    get.add_argument(
        "--out",
        type=Path,
        help="folder for the station files (NAME_ID.txt) and a record of the source of each "
        "(NAME_ID.source.json); without it, only show how complete the records are",
    )
    get.add_argument(
        "--start", type=int, metavar="YEAR", help="first year (default: the first with a value)"
    )
    get.add_argument(
        "--end", type=int, metavar="YEAR", help="last year (default: the last with a value)"
    )
    for name, year in (("--base-start", 1971), ("--base-end", 2000)):
        get.add_argument(
            name,
            type=int,
            default=year,
            metavar="YEAR",
            help="the base period, to show how complete it is (default: %(default)s)",
        )
    get.add_argument("--refresh", action="store_true", help="download today's copy again")


def _say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _span(first: float, last: float) -> str:
    return "-" if math.isnan(first) else f"{first:.0f}-{last:.0f}"


def _search(args: argparse.Namespace) -> int:
    if args.within is not None and args.near is None:
        raise SourceError("--within needs --near LAT LON")
    if args.near is not None and not (abs(args.near[0]) <= 90 and abs(args.near[1]) <= 180):
        raise SourceError("--near is a latitude (-90 to 90) and a longitude (-180 to 180)")
    stations = ghcn.get_station_list(args.refresh, _say)
    if stations.problem:
        _say(f"Offline: {stations.problem}. Using the list of {stations.downloaded}.")

    def search(variables: tuple[str, ...]) -> pd.DataFrame:
        return ghcn.search(
            stations.table,
            " ".join(args.text),
            country=args.country,
            near=args.near,
            within_km=args.within,
            variables=variables,
            years=args.years,
            min_years=args.min_years,
        )

    found = search(args.variables)
    shown = found.head(args.limit)
    if len(shown):
        table = pd.DataFrame(
            {
                "id": shown["id"],
                "name": shown["name"] + shown["state"].map(lambda s: f", {s}" if s else ""),
                "country": shown["country"],
                "lat": shown["lat"].map("{:.2f}".format),
                "lon": shown["lon"].map("{:.2f}".format),
            }
        )
        if args.near is not None:
            table["km"] = shown["km"].map("{:.0f}".format)
        for v in VARIABLES:
            years = zip(shown[f"{v}_first"], shown[f"{v}_last"], strict=True)
            table[_LABELS[v]] = [_span(*pair) for pair in years]
        print(_left_aligned(table))
        print()
    wanted = ", ".join(_LABELS[v] for v in args.variables)
    more = f"; showing {len(shown)}, --limit shows more" if len(shown) < len(found) else ""
    print(f"{len(found)} station{'s' * (len(found) != 1)} with {wanted}{more}.")
    if args.variables == VARIABLES and (rain := len(search(("prcp",))) - len(found)) > 0:
        print(f"{rain} more with rain but not both temperatures: --variables prcp")
    if len(found):
        print(
            "The years are the first and the last with a value. There can be gaps between: "
            "`climpact stations get ID` shows how complete a record is."
        )
    print(f"Source: GHCN-Daily, NOAA. List of {stations.downloaded}.")
    return 0 if len(found) else 1


def _left_aligned(table: pd.DataFrame) -> str:
    rows = [list(table.columns), *table.astype(str).to_numpy().tolist()]
    widths = [max(len(row[i]) for row in rows) for i in range(len(table.columns))]
    return "\n".join(
        "  ".join(cell.ljust(w) for cell, w in zip(row, widths, strict=True)).rstrip()
        for row in rows
    )


def file_stem(record: Record) -> str:
    """The station's name and id: two stations can have the same name."""
    name = re.sub(r"[^\w.-]+", "_", record.name).strip("._-")
    return f"{name}_{record.id}" if name else record.id


def _window(record: Record, args: argparse.Namespace) -> tuple[dt.date, dt.date]:
    """Whole years, except that nothing is written after the last day with a value."""
    if record.period is None:
        raise SourceError(f"{record.id} has no rain, tmax or tmin values")
    first, last = record.period
    start = dt.date(args.start or first.year, 1, 1)
    end = min(dt.date(args.end or last.year, 12, 31), last)
    if end < start or first > end:
        raise SourceError(f"{record.id} has values from {first} to {last} only")
    return start, end


def _percent(share: float) -> str:
    """Rounded down, so that 100 % means every day."""
    return f"{math.floor(share * 1000) / 10:.1f}%"


def _describe(record: Record, start: dt.date, end: dt.date, base: tuple[int, int]) -> str:
    base_days = dt.date(base[0], 1, 1), dt.date(base[1], 12, 31)
    in_base = ghcn.completeness(record, *base_days)
    values = record.values.loc[pd.Timestamp(start) : pd.Timestamp(end)]
    flagged = record.flagged.loc[pd.Timestamp(start) : pd.Timestamp(end)].sum()
    rows = []
    for v in VARIABLES:
        days = values[v].dropna().index
        if len(days) == 0:
            rows.append([_LABELS[v], "none", "", "", ""])
            continue
        first, last = days.min().date(), days.max().date()
        share = ghcn.completeness(record, first, last)[v]
        rows.append([_LABELS[v], f"{first} to {last}", _percent(share), _percent(in_base[v]),
                     str(int(flagged[v]))])  # fmt: skip
    columns = ["", "values", "days with one", f"{base[0]}-{base[1]}", "failed NOAA's checks"]
    return _left_aligned(pd.DataFrame(rows, columns=columns))


def _source(record: Record, stem: str, start: dt.date, end: dt.date) -> dict:
    flagged = record.flagged.loc[pd.Timestamp(start) : pd.Timestamp(end)].sum()

    def number(value: float) -> float | None:
        return None if math.isnan(value) else value

    return {
        "software": software_credit(),
        "created": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "station_file": f"{stem}.txt",
        "first_day": start.isoformat(),
        "last_day": end.isoformat(),
        "source": {
            "dataset": ghcn.DATASET,
            "station": record.id,
            "name": record.name,
            "latitude": number(record.lat),
            "longitude": number(record.lon),
            "elevation_m": number(record.elevation),
            "url": ghcn.RECORD_URL.format(id=record.id),
            "downloaded": record.downloaded.isoformat(),
            "sha256": hashlib.sha256(record.path.read_bytes()).hexdigest(),
            "failed_checks_read_as_missing": {v: int(flagged[v]) for v in VARIABLES},
            "citation": ghcn.citation(record.downloaded),
            "terms": ghcn.TERMS,
        },
    }


def _get(args: argparse.Namespace) -> int:
    if args.base_end < args.base_start:
        raise SourceError("--base-end is before --base-start")
    base = args.base_start, args.base_end
    failed, accessed = False, []
    for station_id in dict.fromkeys(args.ids):
        try:
            record = ghcn.get_record(station_id, args.refresh, _say)
            start, end = _window(record, args)
        except SourceError as exc:
            print(f"climpact stations: error: {exc}", file=sys.stderr)
            failed = True
            continue
        if record.problem:
            _say(f"Offline: {record.problem}. Using the copy of {record.downloaded}.")
        accessed.append(record.downloaded)
        height = "" if math.isnan(record.elevation) else f", {record.elevation:.0f} m"
        print(f"{record.id} {record.name} ({record.lat}, {record.lon}{height})")
        print("  " + _describe(record, start, end, base).replace("\n", "\n  "))
        if args.out is not None:
            args.out.mkdir(parents=True, exist_ok=True)
            stem = file_stem(record)
            target = args.out / f"{stem}.txt"
            target.write_text("\n".join(ghcn.station_lines(record, start, end)) + "\n")
            text = json.dumps(_source(record, stem, start, end), indent=2, ensure_ascii=False)
            (args.out / f"{stem}.source.json").write_text(text + "\n", encoding="utf-8")
            print(f"  Wrote {target}, {start} to {end}. For its indices:")
            place = f"--lat {record.lat} --lon {record.lon}"
            print(f"  climpact run {shlex.quote(str(target))} {place} --out RESULTS")
    if accessed:
        print()
        if args.out is None:
            print("Nothing written: give --out to write the station files.")
        print(f"Cite: {ghcn.citation(min(accessed))}")
        print(f"Terms: {ghcn.TERMS}")
    return 1 if failed else 0


def stations_command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    try:
        return _search(args) if args.action == "search" else _get(args)
    except SourceError as exc:
        print(f"climpact stations: error: {exc}", file=sys.stderr)
    except OSError as exc:
        print(f"climpact stations: error: {exc.filename}: {exc.strerror}", file=sys.stderr)
    return 1
