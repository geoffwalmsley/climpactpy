"""The job that makes a station's summary for Explore (#469).

``explore-station``
    ``station``: a GHCN-Daily station id. The record is downloaded as Find a station's is
    (:mod:`climpact_web.archive.runners`: today's copy is kept, and a server that fails is
    not asked again for a minute), its indices are calculated with the default settings,
    and the summary (:mod:`.summary`) is kept for every visitor
    (:func:`.service.keep_summary`). It runs in the worker's download lane: most of its
    time is the download, and the calculation takes a few seconds. It is a background job:
    the worker takes it only when no other download waits, so a workspace never waits
    behind someone exploring.
"""

from __future__ import annotations

import math
import warnings

from climpact_web.archive import messages
from climpact_web.archive.runners import RECORD_SECONDS, _disk_errors, _how, _pause
from climpact_web.explore import service
from climpact_web.explore.summary import summarise
from climpact_web.jobs.registry import JobContext, JobError, register

BASE_PERIODS = ((1961, 1990), (1971, 2000), (1981, 2010), (1991, 2020))
STEPS = 100


@register(service.KIND, downloads=True, background=True)
def run_explore_station(ctx: JobContext) -> dict:
    import climpact
    from climpact.sources import ghcn
    from climpact.sources.files import whole_years, write_station_files

    station_id = str(ctx.params["station"])

    def progress(done: int, total: int) -> None:
        share = int(80 * done / total) if total else 0
        ctx.progress("download", min(share, 80), STEPS)

    progress(0, 0)
    try:
        with _disk_errors():
            record = ghcn.get_record(station_id, how=_how(RECORD_SECONDS, progress))
            if record.unavailable:
                _pause()
            if record.period is None:
                raise JobError(messages.failure_message(station_id, messages.EMPTY))
            start, end = whole_years(record)
            paths = write_station_files(record, ctx.output_dir, start, end)
    except ghcn.SourceError as exc:
        ctx.log(f"{station_id}: {exc}")
        reason = messages.UNUSABLE
        if isinstance(exc, ghcn.NotFound):
            reason = messages.NOT_FOUND
        elif isinstance(exc, ghcn.Unavailable):
            reason = messages.UNAVAILABLE
            _pause()
        raise JobError(messages.failure_message(station_id, reason)) from exc
    if math.isnan(record.lat) or math.isnan(record.lon):
        raise JobError(messages.failure_message(station_id, messages.UNUSABLE))

    ctx.progress("calculate", 85, STEPS)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        results = climpact.calculate(
            paths[0],
            latitude=record.lat,
            longitude=record.lon,
            name=record.name or station_id,
            base_period=_base_period(start.year, end.year),
        )
    listed = service.on_map(station_id) or {}
    station = {
        "id": station_id,
        "name": listed.get("name") or record.name or station_id,
        "country": listed.get("country", ""),
        "lat": round(record.lat, 4),
        "lon": round(record.lon, 4),
        "elevation": None if math.isnan(record.elevation) else round(record.elevation),
        "downloaded": record.downloaded.isoformat(),
        "citation": ghcn.citation(record.downloaded),
        "source_url": ghcn.RECORD_URL.format(id=record.id),
    }
    service.keep_summary(station_id, summarise(results, station))
    for path in paths:  # the summary is what is kept, not the record
        path.unlink(missing_ok=True)
    ctx.progress("calculate", STEPS, STEPS)
    return {"station": station_id}


def _base_period(first: int, last: int) -> tuple[int, int]:
    """The base period of the percentile indices, which the summary doesn't show: the
    earliest of the usual ones that the record covers, or its first 30 years."""
    for start, end in BASE_PERIODS:
        if first <= start and last >= end:
            return start, end
    return first, min(first + 29, last)
