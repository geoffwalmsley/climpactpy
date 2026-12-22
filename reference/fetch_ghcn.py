"""Download GHCN-Daily stations and convert them to Climpact's station input format.

    uv run python reference/fetch_ghcn.py              # every station in stations.csv
    uv run python reference/fetch_ghcn.py minneapolis  # selected runs only

Source: NOAA NCEI GHCN-Daily, one CSV per station (Menne et al. 2012, doi:10.7289/V5D21VHZ):
https://www.ncei.noaa.gov/data/global-historical-climatology-network-daily/access/<ID>.csv

The conversion is `climpact.sources.ghcn`, the code of `climpact stations get`. Its rules (see
reference/README.md):
  - one row per calendar day from 1 January of ``start`` to 31 December of ``end``;
  - tab-separated ``year month day prcp tmax tmin``;
  - GHCN values are tenths of mm / degC, so they are divided by 10;
  - a value whose QFLAG (second attribute) is not blank failed GHCN quality control and is
    written as missing;
  - missing is written as -99.9.

Rows of stations.csv whose ``source`` is not ``ghcn`` (lat0 and sydney, which use Climpact's own
sample file) are skipped.

Downloads are cached in reference/.ghcn-cache/ (gitignored). Use --refresh to download again.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import sys
from pathlib import Path

import pandas as pd

from climpact.sources import ghcn

HERE = Path(__file__).resolve().parent
STATIONS_CSV = HERE / "stations.csv"
INPUT_DIR = HERE / "input"
CACHE_DIR = HERE / ".ghcn-cache"
MISSING = "-99.9"


def read_stations(path: Path = STATIONS_CSV) -> list[dict[str, str]]:
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def station_file(row: dict[str, str]) -> str:
    """File stem used for the input file and the R output folder."""
    return f"{row['name']}_{row['start']}-{row['end']}"


def download(station_id: str, refresh: bool = False) -> Path:
    CACHE_DIR.mkdir(exist_ok=True)
    path = CACHE_DIR / f"{station_id}.csv"
    if refresh or not path.exists():
        ghcn.fetch(ghcn.RECORD_URL.format(id=station_id), path)
    return path


def convert(ghcn_csv: Path, start: int, end: int) -> tuple[list[str], dict[str, int]]:
    """Return the Climpact input lines and the number of QC-flagged values per element."""
    record = ghcn.read_record(ghcn_csv)
    first, last = dt.date(start, 1, 1), dt.date(end, 12, 31)
    flagged = record.flagged.loc[pd.Timestamp(first) : pd.Timestamp(last)].sum()
    return ghcn.station_lines(record, first, last), {v: int(flagged[v]) for v in ghcn.VARIABLES}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("runs", nargs="*", help="runs from stations.csv (default: all)")
    parser.add_argument("--refresh", action="store_true", help="download again")
    parser.add_argument("--out-dir", type=Path, default=INPUT_DIR)
    args = parser.parse_args(argv)

    rows = read_stations()
    known = {r["run"] for r in rows}
    unknown = set(args.runs) - known
    if unknown:
        parser.error(f"unknown run(s): {', '.join(sorted(unknown))}")

    done = set()
    for row in rows:
        if args.runs and row["run"] not in args.runs:
            continue
        if row["source"] != "ghcn":  # lat0/sydney use Climpact's own sample file
            print(f"{row['run']:12s} skipped: source is {row['source']}, not ghcn")
            continue
        stem = station_file(row)
        if stem in done:  # several runs can share one input file
            continue
        done.add(stem)
        src = download(row["id"], refresh=args.refresh)
        lines, flagged = convert(src, int(row["start"]), int(row["end"]))
        out = args.out_dir / f"{stem}.txt"
        out.write_text("\n".join(lines) + "\n")
        missing = [sum(1 for line in lines if line.split("\t")[i] == MISSING) for i in (3, 4, 5)]
        print(
            f"{row['run']:12s} {row['id']} -> {out.name}: {len(lines)} days, "
            f"missing prcp/tmax/tmin {missing[0]}/{missing[1]}/{missing[2]}, "
            f"QC-flagged {flagged['prcp']}/{flagged['tmax']}/{flagged['tmin']}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
