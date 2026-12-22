"""The two jobs that download from NOAA's GHCN-Daily (#398). They run in the worker's
download lane (``register(..., downloads=True)``), so a slow server delays no calculation.

``station-list``
    The list of stations, to ``<MEDIA_ROOT>/ghcn``. No parameters. A list that is less than
    ``STATIONS_LIST_DAYS`` old is left as it is.
``station-fetch``
    ``stations``: station ids. Each record is downloaded, unless today's copy is kept, and
    written to ``output/`` as ``NAME_ID.txt`` (Climpact's format, the whole record) with
    ``NAME_ID.source.json`` (the source and its citation). Those are the job's own: they stay
    when the kept copy goes. The result has ``files``, ``stations`` (what
    :class:`~climpact_web.archive.service.Fetched` reads) and ``failed`` (``id`` and
    ``reason``, see :mod:`~climpact_web.archive.messages`). It fails only when no station
    could be fetched.
"""

from __future__ import annotations

import errno
import math
import time
from contextlib import contextmanager

from django.conf import settings

from climpact_web.archive import cache, messages
from climpact_web.jobs.registry import JobContext, JobError, register

LIST_KIND = "station-list"
FETCH_KIND = "station-fetch"

# Seconds: without any answer, for one record, for all of a job's, and for each of the
# list's three files.
ANSWER_SECONDS = 15
RECORD_SECONDS = 180
FETCH_SECONDS = 600
LIST_SECONDS = 600
# After a failure, the next jobs use what is kept, without waiting for the server again.
PAUSE_SECONDS = 60
_paused_until = -math.inf


def _pause() -> None:
    global _paused_until
    if time.monotonic() >= _paused_until:  # a job that didn't try doesn't make it longer
        _paused_until = time.monotonic() + PAUSE_SECONDS


def _how(seconds: float, progress):
    from climpact.sources.ghcn import Download

    return Download(
        folder=cache.folder(),
        proxy=settings.STATIONS_PROXY,
        timeout=ANSWER_SECONDS,
        seconds=max(seconds, 0),
        offline=seconds <= 0 or time.monotonic() < _paused_until,
        progress=progress,
        make_room=cache.make_room,
    )


@contextmanager
def _disk_errors():
    """A full disk, found before or during a write, as a message for the user."""
    try:
        yield
    except OSError as exc:
        if isinstance(exc, cache.NoSpace) or exc.errno == errno.ENOSPC:
            raise JobError(messages.no_space_message()) from exc
        raise


@register(LIST_KIND, downloads=True)
def run_station_list(ctx: JobContext) -> dict:
    from climpact.sources import ghcn

    if not cache.list_outdated():  # another job was first
        return {}

    def progress(done: int, total: int) -> None:
        ctx.progress("download", min(done, total), total)

    try:
        with _disk_errors():
            stations = ghcn.get_station_list(refresh=True, how=_how(LIST_SECONDS, progress))
        problem, unavailable = stations.problem, stations.unavailable
    except ghcn.SourceError as exc:
        problem, unavailable = str(exc), isinstance(exc, ghcn.Unavailable)
    if not problem:
        return {}
    ctx.log(problem)
    if unavailable:
        _pause()
        raise JobError(messages.unavailable_message())
    raise JobError(messages.list_unusable_message())


@register(FETCH_KIND, downloads=True)
def run_station_fetch(ctx: JobContext) -> dict:
    from climpact.sources import ghcn
    from climpact.sources.files import whole_years, write_station_files

    ids = list(ctx.params["stations"])
    deadline = time.monotonic() + FETCH_SECONDS
    stations, failed, files = [], [], []
    for n, station_id in enumerate(ids):

        def progress(done: int, total: int, n: int = n) -> None:
            share = int(99 * done / total) if total else 0
            ctx.progress("download", 100 * n + min(share, 99), 100 * len(ids))

        progress(0, 0)
        left = min(RECORD_SECONDS, deadline - time.monotonic())
        try:
            with _disk_errors():
                record = ghcn.get_record(station_id, how=_how(left, progress))
                if record.problem:
                    ctx.log(f"{station_id}: {record.problem}")
                if record.unavailable:
                    _pause()
                if record.period is None:
                    failed.append({"id": station_id, "reason": messages.EMPTY})
                    continue
                paths = write_station_files(record, ctx.output_dir, *whole_years(record))
        except ghcn.SourceError as exc:
            ctx.log(f"{station_id}: {exc}")
            reason = messages.UNUSABLE
            if isinstance(exc, ghcn.NotFound):
                reason = messages.NOT_FOUND
            elif isinstance(exc, ghcn.Unavailable):
                reason = messages.UNAVAILABLE
                _pause()
            failed.append({"id": station_id, "reason": reason})
            continue
        files += [path.name for path in paths]
        stations.append(_summary(record, *(path.name for path in paths)))
    if not stations:
        reasons = (messages.failure_message(f["id"], f["reason"]) for f in failed)
        raise JobError(" ".join(dict.fromkeys(reasons)))
    ctx.progress("download", 100 * len(ids), 100 * len(ids))
    return {"files": files, "stations": stations, "failed": failed}


def _summary(record, station_file: str, source_file: str) -> dict:
    """A station of the result. JSON has no NaN: None for a place that isn't known."""
    from climpact.sources.ghcn import VARIABLES, missing_days

    def number(value: float) -> float | None:
        return None if math.isnan(value) else value

    first, last = record.period
    missing = missing_days(record)
    return {
        "id": record.id,
        "name": record.name,
        "latitude": number(record.lat),
        "longitude": number(record.lon),
        "elevation": number(record.elevation),
        "first": first.isoformat(),
        "last": last.isoformat(),
        "downloaded": record.downloaded.isoformat(),
        "older_copy": bool(record.problem),
        "file": station_file,
        "source": source_file,
        "missing": {v: [int(days) for days in missing[v]] for v in VARIABLES},
    }
