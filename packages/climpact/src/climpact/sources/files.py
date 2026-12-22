"""The files made from a downloaded record: a Climpact station file, and where it is from."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import re
from pathlib import Path

import pandas as pd

from climpact.io.output_files import software_credit
from climpact.sources import ghcn
from climpact.sources.ghcn import VARIABLES, Record, SourceError


def file_stem(record: Record) -> str:
    """The station's name and id: two stations can have the same name."""
    name = re.sub(r"[^\w.-]+", "_", record.name).strip("._-")
    return f"{name}_{record.id}" if name else record.id


def whole_years(
    record: Record, start: int | None = None, end: int | None = None
) -> tuple[dt.date, dt.date]:
    """Whole years, except that nothing is written after the last day with a value."""
    if record.period is None:
        raise SourceError(f"{record.id} has no rain, tmax or tmin values")
    first, last = record.period
    start = dt.date(start or first.year, 1, 1)
    end = min(dt.date(end or last.year, 12, 31), last)
    if end < start or first > end:
        raise SourceError(f"{record.id} has values from {first} to {last} only")
    return start, end


def source_of(record: Record, stem: str, start: dt.date, end: dt.date) -> dict:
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


def write_station_files(
    record: Record, folder: Path, start: dt.date, end: dt.date
) -> tuple[Path, Path]:
    """Write ``NAME_ID.txt``, the days from ``start`` to ``end``, and ``NAME_ID.source.json``:
    the station, the download and how to cite it."""
    folder.mkdir(parents=True, exist_ok=True)
    stem = file_stem(record)
    station_file, source_file = folder / f"{stem}.txt", folder / f"{stem}.source.json"
    station_file.write_text("\n".join(ghcn.station_lines(record, start, end)) + "\n")
    text = json.dumps(source_of(record, stem, start, end), indent=2, ensure_ascii=False)
    source_file.write_text(text + "\n", encoding="utf-8")
    return station_file, source_file
