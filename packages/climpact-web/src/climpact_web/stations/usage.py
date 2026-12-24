"""What counts as success on the hosted site: totals for each week, and nothing else (#379).

Five things are counted (:data:`MEASURES`), in one table (:class:`.models.UsageCount`) of
week, measure and count, with the kind of problem for files that could not be read. No row
says which workspace, station, browser or person it came from. A workspace is counted once
for each measure: the marks for that are on its own row (``Workspace.USAGE_MARKS``) and are
deleted with it.

- Counting is off unless the site runs in hosted mode with ``CLIMPACT_WEB_USAGE_COUNTS``
  (:func:`enabled`). Otherwise every function here returns before it reads or writes
  anything.
- Only a station with data of the user's own takes a workspace into a count (:func:`own`):
  the sample data never do, by the contents of the file, whatever way they came in. A public
  record (NOAA's archive, #399) does, as the analysis is the user's, but is not a station
  added from the user's own files.
- Counting never gets in the way (:func:`_counter`): it runs once the caller's transaction
  has been committed, in one of its own, and an error is logged and forgotten.
- Weeks are ISO weeks and days are days in UTC, as the site doesn't know the visitor's.

Explore's summaries (#469) are not workspaces, so nothing here sees them.
``climpact-web manage usage`` prints the totals.
"""

from __future__ import annotations

import datetime as dt
import functools
import logging
from collections import Counter
from collections.abc import Callable, Iterable
from pathlib import PurePosixPath

from django.conf import settings
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from climpact_web.jobs.models import Job, Status
from climpact_web.stations.models import Station, UsageCount, Workspace, file_digest

logger = logging.getLogger("climpact_web.stations")

CALCULATED = "calculated"
RETURNED = "returned"
STATIONS = "stations"
UNREAD = "unread"
DOWNLOADED = "downloaded"
# The measures, in the order they are printed, as an operator reads them.
MEASURES = {
    CALCULATED: "Workspaces with their first calculated indices",
    RETURNED: "Workspaces changed on two or more days",
    STATIONS: "Stations added from people's own files",
    UNREAD: "Files that could not be read",
    DOWNLOADED: "Workspaces whose results were downloaded",
}


def enabled() -> bool:
    return bool(settings.IS_HOSTED and settings.USAGE_COUNTS)


def _counter(func: Callable) -> Callable:
    """A function that counts: does nothing unless :func:`enabled`, and never raises or
    disturbs the caller's transaction."""

    def run(*args, **kwargs) -> None:
        try:
            with transaction.atomic():
                func(*args, **kwargs)
        except Exception:
            logger.exception("Usage was not counted (%s)", func.__name__)

    @functools.wraps(func)
    def count(*args, **kwargs) -> None:
        if enabled():
            transaction.on_commit(functools.partial(run, *args, **kwargs))

    return count


def week_of(day: dt.date) -> dt.date:
    """The Monday of the day's ISO week."""
    return day - dt.timedelta(days=day.weekday())


def _today() -> dt.date:
    return timezone.now().astimezone(dt.UTC).date()


def _add(measure: str, count: int = 1, problem: str = "") -> None:
    row = {"week": week_of(_today()), "measure": measure, "problem": problem}
    if not UsageCount.objects.filter(**row).update(count=F("count") + count):
        UsageCount.objects.get_or_create(**row)  # another process may be making it too
        UsageCount.objects.filter(**row).update(count=F("count") + count)


def _count_once(workspaces: Iterable, mark: str, measure: str) -> None:
    """Count each workspace that doesn't have the mark yet, and mark it."""
    for pk in sorted(set(workspaces)):
        if Workspace.objects.filter(pk=pk, **{mark: False}).update(**{mark: True}):
            _add(measure)


# ---- whose data ----------------------------------------------------------------------------


@functools.lru_cache(maxsize=1)
def sample_hashes() -> frozenset[str]:
    """``Station.file_hash`` of the sample station; the sample batch has the same file."""
    from climpact_web.stations.station_file import decode
    from climpact_web.stations.views import sample_bytes

    return frozenset({file_digest(decode(sample_bytes()))})


def own(station: Station) -> bool:
    """Whether the station's data are the user's choice: any but the sample's."""
    return bool(station.file_hash) and station.file_hash not in sample_hashes()


# ---- the measures ----------------------------------------------------------------------------


@_counter
def calculated(job: Job) -> None:
    """A run has finished, or the user has asked for one that may have (a speculative run,
    #178, which is not theirs until then): both sides call this, whichever is last."""
    if job.kind not in ("station", "batch"):
        return
    job = Job.objects.filter(pk=job.pk, status=Status.SUCCEEDED).first()
    if job is None or job.is_speculative:
        return
    if job.kind == "station":
        stations = list(Station.objects.filter(indices_job=job))
    else:
        done = {s["name"] for s in job.result.get("stations", []) if s.get("ok")}
        stations = [
            s
            for s in Station.objects.filter(workspace__batches__job=job)
            if (s.origin.get("run") or {}).get("job") == str(job.pk)
            and s.origin.get("station") in done
        ]
    _count_once((s.workspace_id for s in stations if own(s)), "usage_calculated", CALCULATED)


@_counter
def changed(workspace_id, since: dt.datetime | None = None) -> None:
    """The user has changed a workspace: with ``since``, only if it was changed after that
    (``Workspace.updated_at``)."""
    spaces = Workspace.objects.filter(pk=workspace_id, usage_returned=False)
    if since is not None:
        spaces = spaces.filter(updated_at__gte=since)
    space = spaces.first()
    if space is None or not any(map(own, space.stations.only("file_hash"))):
        return
    today = _today()
    if space.usage_first_day is None:
        spaces.filter(usage_first_day=None).update(usage_first_day=today)
    elif space.usage_first_day < today:
        _count_once([space.pk], "usage_returned", RETURNED)


@_counter
def stations_added(stations: list[Station]) -> None:
    """Stations were added to a workspace: those from the user's own files count."""
    from climpact_web.stations.archive_files import source_of

    if count := sum(own(s) and not source_of(s) for s in stations):
        _add(STATIONS, count)


@_counter
def not_read(problems: list[str]) -> None:
    """Files that Add stations could not read, by the kind of each one's first problem
    (``station_file.Problem.kind``, the core's ``TableError.kind``)."""
    for problem, count in sorted(Counter(p or "other" for p in problems).items()):
        _add(UNREAD, count, problem)


@_counter
def downloaded(stations: list[Station]) -> None:
    """A file with the results of these stations was downloaded."""
    _count_once((s.workspace_id for s in stations if own(s)), "usage_downloaded", DOWNLOADED)


@_counter
def job_file_downloaded(job: Job, relative: str) -> None:
    """A file of a job was downloaded: it has the results of the stations that show the job,
    or of one station when its name in a batch is in the file's path."""
    pk = str(job.pk)
    shown = Q(origin__job=pk)
    for field in ("qc_job", "indices_job", "sector_job"):
        # A finished job is still shown while the one that replaces it runs (#179).
        shown |= Q(**{field: job.pk}) | Q(**{f"{field}__params__replaces": pk})
    stations = list(Station.objects.filter(shown, owner=job.owner))
    parts = set(PurePosixPath(relative).parts)

    def named(station: Station) -> bool:
        name = station.origin.get("station")
        return bool(name) and not parts.isdisjoint({name, f"{name}.zip", f"{name}_report.pdf"})

    of_one = [s for s in stations if named(s)]
    downloaded(of_one or stations)
