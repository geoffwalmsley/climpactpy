"""What Explore's pages read and start (#469).

- :func:`map_stations` is the map's list: the stations of NOAA's list (#398) with a record
  long enough to show change, as columns.
- :func:`kept_summary` is a station's summary, when one is kept. A summary is made from
  public data and is the same for everyone, so it is kept for all visitors, in
  ``<MEDIA_ROOT>/explore``.
- :func:`start` queues the job that makes one (:mod:`.runners`), unless a job is already
  making it; :func:`state` says how far that is. The hosted site's limits on it are in
  :mod:`.limits`.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import threading
from pathlib import Path

import numpy as np
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from climpact_web.archive import service as archive
from climpact_web.core.limits import client_key_if_hosted
from climpact_web.explore import limits
from climpact_web.explore.summary import VERSION
from climpact_web.jobs.models import Job, Status
from climpact_web.jobs.storage import get_storage

KIND = "explore-station"
MIN_YEARS = 30  # of rain and both temperatures together, for a station to be on the map
KEEP_DAYS = 30  # then a summary is made again, with the record as it is by then
_UNFINISHED = (Status.QUEUED, Status.RUNNING)


# ---- the map's stations ------------------------------------------------------------------

_lock = threading.Lock()
_made: tuple[object, dict] | None = None


def map_stations() -> dict | None:
    """The stations on the map, as columns of equal length; None without NOAA's list.

    ``first`` and ``last`` are the years that rain and both temperatures share. Made once
    for each list, and shared between requests."""
    global _made
    kept = archive.stations()
    if kept.table is None:
        return None
    with _lock:
        if _made is not None and _made[0] is kept.table:
            return _made[1]
        table = kept.table
        first = table[["prcp_first", "tmax_first", "tmin_first"]].max(axis=1, skipna=False)
        last = table[["prcp_last", "tmax_last", "tmin_last"]].min(axis=1, skipna=False)
        on_map = ((last - first + 1) >= MIN_YEARS) & table["lat"].notna() & table["lon"].notna()
        rows = table[on_map]
        countries = sorted(set(rows["country"]))
        number = {name: i for i, name in enumerate(countries)}
        made = {
            "downloaded": kept.downloaded.isoformat() if kept.downloaded else None,
            "countries": countries,
            "id": rows["id"].tolist(),
            "name": [_tidy(name) for name in rows["name"]],
            "country": [number[name] for name in rows["country"]],
            "lat": np.round(rows["lat"].to_numpy(), 3).tolist(),
            "lon": np.round(rows["lon"].to_numpy(), 3).tolist(),
            "elevation": [
                None if np.isnan(e) or e < -900 else round(float(e)) for e in rows["elevation"]
            ],
            "first": first[on_map].astype(int).tolist(),
            "last": last[on_map].astype(int).tolist(),
        }
        _made = (kept.table, made)
        return made


_SMALL = {"of", "de", "du", "da", "del", "la", "le", "el", "am", "an", "der", "and", "on"}
_KEPT = {"AP", "AFB", "NAS", "WSO", "INTL", "AWS", "AMO", "UK", "US", "NSW", "NZ", "II", "III"}


def _tidy(name: str) -> str:
    """NOAA's capitals as a name: ``SYDNEY (OBSERVATORY HILL)`` -> ``Sydney (Observatory
    Hill)``."""

    def word(match: re.Match) -> str:
        text = match.group()
        if text in _KEPT:
            return text
        if match.start() and text.lower() in _SMALL:
            return text.lower()
        return text.capitalize()

    return re.sub(r"[^\W\d_]+(?:'[^\W\d_]+)?", word, " ".join(name.split()))


def on_map(station_id: str) -> dict | None:
    """A station of the map, by its id."""
    stations = map_stations()
    if stations is None:
        return None
    try:
        at = _positions(stations)[station_id]
    except KeyError:
        return None
    return {
        "id": station_id,
        "name": stations["name"][at],
        "country": stations["countries"][stations["country"][at]],
        "lat": stations["lat"][at],
        "lon": stations["lon"][at],
        "elevation": stations["elevation"][at],
    }


_written: tuple[object, bytes] | None = None


def map_stations_json() -> bytes | None:
    """:func:`map_stations` as the JSON the map reads, written once for each list."""
    global _written
    stations = map_stations()
    if stations is None:
        return None
    if _written is None or _written[0] is not stations:
        text = json.dumps(stations, ensure_ascii=False, separators=(",", ":"))
        _written = (stations, text.encode())
    return _written[1]


_positions_of: tuple[object, dict] | None = None


def _positions(stations: dict) -> dict[str, int]:
    global _positions_of
    if _positions_of is None or _positions_of[0] is not stations:
        _positions_of = (stations, {i: n for n, i in enumerate(stations["id"])})
    return _positions_of[1]


# ---- summaries ---------------------------------------------------------------------------


def folder() -> Path:
    return Path(settings.MEDIA_ROOT) / "explore"


def _file(station_id: str) -> Path:
    return folder() / f"{station_id}.json"


def kept_summary(station_id: str) -> dict | None:
    """The station's summary, if one of this version was made in the last ``KEEP_DAYS``."""
    path = _file(station_id)
    try:
        age = dt.datetime.now().timestamp() - path.stat().st_mtime
        if age > KEEP_DAYS * 86400:
            return None
        summary = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None
    return summary if summary.get("version") == VERSION else None


def keep_summary(station_id: str, summary: dict) -> None:
    folder().mkdir(parents=True, exist_ok=True)
    path = _file(station_id)
    partial = path.with_suffix(f".{os.getpid()}.part")
    partial.write_text(json.dumps(summary, ensure_ascii=False), encoding="utf-8")
    partial.replace(path)


def _job(station_id: str) -> Job | None:
    """The last job for the station, anyone's, of the last hour."""
    recent = Job.objects.filter(
        kind=KIND,
        params__station=station_id,
        created_at__gt=timezone.now() - dt.timedelta(hours=1),
    )
    return recent.order_by("-created_at").first()


def start(request, station_id: str) -> Job:
    """Queue the job that makes the station's summary, or give the one already making it.

    The job is nobody's: it is on no visitor's Jobs page, and it is left out of the hosted
    limits on other jobs. Explore's own (:mod:`.limits`) are checked here, and may raise
    :class:`~climpact_web.core.limits.Refused`."""
    job = _job(station_id)
    if job is not None and job.status in _UNFINISHED:
        return job
    limits.check(request, KIND)
    station = on_map(station_id)
    title = _("Explore: %(station)s") % {"station": station["name"] if station else station_id}
    with transaction.atomic():
        job = Job.objects.create(
            kind=KIND,
            owner="",
            client=client_key_if_hosted(request),
            params={"station": station_id},
            title=title[:200],
        )
        get_storage().create(job)
    return job


def state(station_id: str) -> dict:
    """How the station's summary stands: ``ready`` with the ``summary``, ``working`` with
    its ``stage`` and ``percent``, ``failed`` with a ``message``, or ``none``."""
    summary = kept_summary(station_id)
    if summary is not None:
        return {"state": "ready", "summary": summary}
    job = _job(station_id)
    if job is None or job.status in (Status.SUCCEEDED, Status.CANCELLED):
        return {"state": "none"}
    if job.status == Status.FAILED:
        return {"state": "failed", "message": job.error}
    return {
        "state": "working",
        "stage": job.stage if job.status == Status.RUNNING else "queued",
        "percent": job.percent if job.status == Status.RUNNING else 0,
    }
