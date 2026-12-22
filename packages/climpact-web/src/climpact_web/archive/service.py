"""What the pages need to find a station and get its record (#398, for #399). No function
here waits for NOAA: the worker downloads, as jobs, and pages read what is kept.

- :func:`stations` is the list to search, with :func:`climpact.sources.ghcn.search`.
- :func:`start_list_download` gets the list on a local install, when the user asks. The
  hosted site gets it by itself (:func:`refresh_list_if_due`).
- :func:`start_fetch` gets one station, to show its gaps, or up to ``STATIONS_PER_FETCH``.
- :func:`recent_fetch` is the visitor's last fetch of the same stations, if any.
- :func:`fetched` is what a finished one brought.
- :func:`server_down` says whether NOAA's server failed the last download.

A view whose POST calls one of the two ``start_`` functions needs ``human_required`` or
``disk_required`` and its address in ``deploy/cloudflare/rate-limit.txt``.
"""

from __future__ import annotations

import datetime as dt
import threading
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from django.conf import settings
from django.utils import timezone, translation
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from climpact_web.archive import cache
from climpact_web.archive.messages import UNAVAILABLE, failure_message, unavailable_message
from climpact_web.archive.runners import FETCH_KIND, LIST_KIND
from climpact_web.jobs.models import SPECULATIVE, Job, Status

_UNFINISHED = (Status.QUEUED, Status.RUNNING)
# After a failed refresh of the hosted site's list, before it is tried again by itself.
LIST_RETRY = dt.timedelta(hours=6)
# How long the pages say that NOAA's server can't be reached, after a download failed.
DOWN_FOR = dt.timedelta(minutes=10)


# ---- the list ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Stations:
    """The kept list and how it stands."""

    table: pd.DataFrame | None  # as climpact.sources.ghcn.StationList; None without a list
    downloaded: dt.date | None
    outdated: bool  # a week old or more, or no list at all
    job: Job | None  # downloading it now (``percent``), or waiting to
    problem: str  # why the last download failed, when nothing has replaced it since


_lock = threading.Lock()
_loaded: tuple[tuple, object] | None = None


def _kept_list():
    """The kept list, read again only when the file has changed (50 MB of memory). Shared
    between requests: don't change its table."""
    from climpact.sources import ghcn

    global _loaded
    path = cache.list_file()
    with _lock:
        try:
            now = path.stat()
        except FileNotFoundError:
            return None
        version = (path, now.st_mtime_ns, now.st_size)
        if _loaded is None or _loaded[0] != version:
            _loaded = version, ghcn.kept_station_list(cache.folder())
        return _loaded[1]


def _list_job() -> Job | None:
    """The job that downloads the list now, or waits to."""
    return Job.objects.filter(kind=LIST_KIND, status__in=_UNFINISHED).first()


def stations() -> Stations:
    """The list to search. It works whatever the state of NOAA's server."""
    kept = _kept_list()
    outdated = cache.list_outdated()
    last = Job.objects.filter(kind=LIST_KIND).order_by("-created_at").first()
    failed = outdated and last is not None and last.status == Status.FAILED
    return Stations(
        table=kept.table if kept else None,
        downloaded=kept.downloaded if kept else None,
        outdated=outdated,
        job=_list_job(),
        problem=last.error if failed else "",
    )


def start_list_download(request) -> Job | None:
    """Queue the download of the list (48 MB) because the user asked. The job that is already
    doing it, whoever started it, is returned instead; None when the list is up to date.

    May raise :class:`~climpact_web.core.limits.Refused`."""
    from climpact_web.jobs.views import create_job

    if (job := _list_job()) is not None or not cache.list_outdated():
        return job
    return create_job(request, LIST_KIND, {}, title=_("NOAA's list of stations"))


def refresh_list_if_due() -> None:
    """Every hour, on the hosted site: queue a new list when it is a week old. It belongs to nobody
    and waits, as a speculative run does, until the lane has nothing else to do."""
    if not settings.IS_HOSTED or not cache.list_outdated():
        return
    tried = Job.objects.filter(kind=LIST_KIND, created_at__gt=timezone.now() - LIST_RETRY)
    if _list_job() is None and not tried.exists():
        Job.objects.create(
            kind=LIST_KIND, owner="", title="NOAA's list of stations", params={SPECULATIVE: True}
        )


def server_down() -> bool:
    """Whether the last download, anyone's, in the last few minutes failed because NOAA's
    server could not be reached."""
    last = (
        Job.objects.filter(
            kind__in=(LIST_KIND, FETCH_KIND),
            status__in=(Status.SUCCEEDED, Status.FAILED),
            finished_at__gt=timezone.now() - DOWN_FOR,
        )
        .order_by("-finished_at")
        .first()
    )
    if last is None:
        return False
    if last.status == Status.FAILED:  # the job keeps the words, in the worker's language
        with translation.override(settings.LANGUAGE_CODE):
            return unavailable_message() in last.error
    return any(f["reason"] == UNAVAILABLE for f in last.result.get("failed", []))


# ---- records -----------------------------------------------------------------------------


class StationChoiceError(ValueError):
    """The stations can't be fetched as asked; the message is for the user."""


def _checked(ids: list[str]) -> list[str]:
    from climpact.sources import ghcn

    ids = list(dict.fromkeys(ids))
    most = settings.STATIONS_PER_FETCH
    if not ids:
        raise StationChoiceError(_("Choose at least one station."))
    if len(ids) > most:
        raise StationChoiceError(
            ngettext(
                "Choose at most %(count)d station at a time.",
                "Choose at most %(count)d stations at a time.",
                most,
            )
            % {"count": most}
        )
    kept = _kept_list()
    known = None if kept is None else set(kept.table["id"][kept.table["id"].isin(ids)])
    for station_id in ids:
        if not ghcn.is_station_id(station_id) or (known is not None and station_id not in known):
            raise StationChoiceError(failure_message(station_id[:20], "not-found"))
    return ids


def start_fetch(request, ids: list[str], change: str = "") -> Job:
    """Queue the download of these stations, by their ids: one when a station is opened, or
    those chosen. Follow it as any job of the session, then read :func:`fetched`.

    The same stations again give the job that is fetching them, or that fetched them in the
    last day, so opening a station twice counts once in the visitor's limits. ``change`` is
    that of :func:`~climpact_web.jobs.views.create_job`.

    May raise :class:`StationChoiceError` and :class:`~climpact_web.core.limits.Refused`."""
    from climpact_web.jobs.views import create_job

    ids = _checked(ids)
    for job in _recent(request, ids):
        if job.status in _UNFINISHED or _complete(job):
            return job
    title = _("Station data from NOAA: %(stations)s") % {"stations": ", ".join(ids)}
    return create_job(request, FETCH_KIND, {"stations": ids}, title=title, change=change)


def _recent(request, ids: list[str]) -> list[Job]:
    """The visitor's fetches of exactly these stations in the last day, the latest first."""
    from climpact_web.jobs.views import OWNER_KEY

    recent = Job.objects.filter(
        kind=FETCH_KIND,
        owner=request.session.get(OWNER_KEY) or "-",
        cancel_requested=False,
        created_at__gt=timezone.now() - dt.timedelta(days=1),
    ).exclude(status=Status.CANCELLED)
    return [
        job for job in recent.order_by("-created_at") if set(job.params["stations"]) == set(ids)
    ]


def recent_fetch(request, ids: list[str]) -> Job | None:
    """The visitor's last fetch of exactly these stations, whatever became of it; None when
    there is none in the last day. It starts nothing."""
    jobs = _recent(request, ids)
    useful = [job for job in jobs if job.status in _UNFINISHED or job.status == Status.SUCCEEDED]
    return next(iter(useful or jobs), None)


def _complete(job: Job) -> bool:
    """Whether every station came, with none from an older copy."""
    return (
        job.status == Status.SUCCEEDED
        and not job.result["failed"]
        and not any(station["older_copy"] for station in job.result["stations"])
    )


@dataclass(frozen=True)
class Fetched:
    """A station's record, as the job left it."""

    id: str
    name: str
    latitude: float | None
    longitude: float | None
    elevation: float | None  # m
    first: dt.date  # the first and last day with a value
    last: dt.date
    downloaded: dt.date  # for climpact.sources.ghcn.citation()
    older_copy: bool  # NOAA had no newer one to give: say which day this is from
    file: Path  # Climpact's format, every day from 1 January of the first year
    source: Path  # JSON: the source, its citation and terms
    # For each of prcp, tmax and tmin, the days without a value in each year, every day of
    # the first and last year counted.
    missing: dict[str, dict[int, int]]


@dataclass(frozen=True)
class Failure:
    id: str
    reason: str  # a code of climpact_web.archive.messages
    message: str


def fetched(job: Job) -> tuple[list[Fetched], list[Failure]]:
    """The stations of a finished :func:`start_fetch` job, and those that could not be
    fetched. Both are empty for a job that failed or isn't done: see ``job.error``."""
    if job.kind != FETCH_KIND or job.status != Status.SUCCEEDED:
        return [], []
    found = []
    for s in job.result["stations"]:
        first, last = dt.date.fromisoformat(s["first"]), dt.date.fromisoformat(s["last"])
        years = range(first.year, last.year + 1)
        found.append(
            Fetched(
                **{k: s[k] for k in ("id", "name", "latitude", "longitude", "elevation")},
                first=first,
                last=last,
                downloaded=dt.date.fromisoformat(s["downloaded"]),
                older_copy=s["older_copy"],
                file=job.output_dir / s["file"],
                source=job.output_dir / s["source"],
                missing={v: dict(zip(years, n, strict=True)) for v, n in s["missing"].items()},
            )
        )
    failures = [
        Failure(f["id"], f["reason"], failure_message(f["id"], f["reason"]))
        for f in job.result["failed"]
    ]
    return found, failures
