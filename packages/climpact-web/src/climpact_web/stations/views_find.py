"""Find a station (#399, board ``FindStation.dc.html``): search NOAA's archive and choose
stations, which join the files waiting on Add stations.

The page has three addresses, by where its stations go: ``/add/find`` (a new workspace),
``/w/<id>/add/find`` (a workspace) and ``/w/<id>/add/<run>/find`` (the files waiting there).
Its state is its address (:class:`~climpact_web.stations.find_page.Query`), so Back, reload and
bookmarks work, and it asks NOAA for nothing.

It is one form, so what is ticked goes with every button and it works without JavaScript. The
form is sent by POST, and answered with the address that shows the result: Search
(:func:`find`), or a button that changes part of the address (``set``, ``toggle``) and leaves
what is typed but not searched for. The buttons that download go to the page's address with
``/get`` (:func:`get`), the only ones the hosted site counts against its limits: ``open`` gets
a station's record to show its gaps, ``get`` those ticked, and ``list`` the list itself.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import replace

from django.conf import settings
from django.contrib import messages
from django.http import HttpResponse, QueryDict
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from climpact_web.archive import service
from climpact_web.batch.models import BatchRun
from climpact_web.core.limits import disk_required
from climpact_web.jobs.models import Status
from climpact_web.jobs.views import progress_context
from climpact_web.stations import archive_files, find_page
from climpact_web.stations.models import Workspace
from climpact_web.stations.views_add import get_staged, get_workspace, review_url, stage

LIST_MB = 48
OFFER_LIST_DAYS = 30  # on a local install, which downloads only when asked


class Place:
    """Where the chosen stations go, and the page's addresses there."""

    def __init__(self, request, workspace_id=None, run_id=None):
        self.space: Workspace | None = None
        self.run: BatchRun | None = None
        if run_id is not None:
            self.run = get_staged(request, workspace_id, run_id)
            self.space = self.run.workspace
        elif workspace_id is not None:
            self.space = get_workspace(request, workspace_id)
        self._args = [a for a in (workspace_id, run_id) if a is not None]

    @property
    def _suffix(self) -> str:
        return ("", "_to", "_run")[len(self._args)]

    @property
    def find(self) -> str:
        return reverse(f"stations:find{self._suffix}", args=self._args)

    @property
    def get(self) -> str:
        return reverse(f"stations:find_get{self._suffix}", args=self._args)

    @property
    def back(self) -> str:
        if self.run is not None:
            return review_url(self.run)
        if self.space is not None:
            return reverse("stations:add_to", args=[self.space.pk])
        return reverse("stations:add")

    def url(self, query: find_page.Query, at: str = "") -> str:
        state = query.encoded()
        return f"{self.find}{'?' if state else ''}{state}{'#' if at else ''}{at}"


def sent(request) -> find_page.Query:
    """The page's state from its form, whose ``state`` is the address without the ticks."""
    state = find_page.Query.read(QueryDict(request.POST.get("state", "")))
    return replace(state, choose=find_page.Query.read(request.POST).choose)


@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def find(request, workspace_id=None, run_id=None):
    place = Place(request, workspace_id, run_id)
    if request.method == "POST":
        if change := request.POST.get("set"):
            name = change.partition("=")[0]
            at = "map" if name == "zoom" else "found" if name in ("page", "show") else ""
            return redirect(place.url(sent(request).with_set(change), at))
        if station := request.POST.get("toggle"):
            return redirect(place.url(sent(request).toggled(station), "record"))
        # Search: what was typed, on its first page, with nothing opened.
        query = find_page.Query.read(request.POST)
        return redirect(place.url(replace(query, show="", page=1, zoom=0, station="")))
    query = find_page.Query.read(request.GET)
    context = page_context(request, place, query)
    if request.headers.get("HX-Target") == "find-list" and context["list_job"] is None:
        response = HttpResponse()  # the list has come, or can't
        response["HX-Refresh"] = "true"
        return response
    return render(request, "stations/find.html", context)


def page_context(request, place: Place, query: find_page.Query) -> dict:
    kept = service.stations()
    base = (place.space.base_start, place.space.base_end) if place.space else (1971, 2000)
    chosen = find_page.chosen(query, kept.table)
    context = {
        "data_page": True,
        "space": place.space if place.space and place.space.stations.exists() else None,
        "run": place.run,
        "place": place,
        "query": query,
        "state": replace(query, choose=()).encoded(),
        "address": place.url(query),
        "list": kept,
        "list_job": kept.job if kept.table is None or not settings.IS_HOSTED else None,
        "list_mb": LIST_MB,
        "list_old": _is_old(kept),
        "down": service.server_down(),
        "within": [{"km": km, "text": find_page.km_text(km)} for km in find_page.WITHIN],
        "variables": [
            {"key": v, "code": code, "on": v in query.must}
            for v, code in zip(
                find_page.VARIABLES, find_page.names_of(find_page.VARIABLES), strict=True
            )
        ],
        "chosen": chosen,
        "foot": find_page.foot(chosen, settings.STATIONS_PER_FETCH),
        "most": settings.STATIONS_PER_FETCH,
    }
    if context["list_job"] is not None:
        context["list_progress"] = progress_context(request, kept.job)
    if kept.table is None:
        return context
    context["countries"] = find_page.countries(kept.table)
    context["page"] = page = find_page.page(query, kept.table, base)
    if page is None:
        context["world"] = find_page.world(query, kept.table)
        context["filter_text"] = find_page.filter_text(query)
        elsewhere = chosen
    else:
        listed = {row.id for row in page.rows}
        elsewhere = [c for c in chosen if c["id"] not in listed]
    context["elsewhere"] = elsewhere
    if query.station:
        context["opened"] = opened(request, query, kept.table, base)
    return context


def _is_old(kept: service.Stations) -> bool:
    if settings.IS_HOSTED or kept.table is None or kept.job is not None:
        return False
    return dt.date.today() - kept.downloaded >= dt.timedelta(days=OFFER_LIST_DAYS)


def opened(request, query: find_page.Query, table, base: tuple[int, int]) -> dict | None:
    """The opened station: its record, or how far getting it is. None when the list hasn't
    got it."""
    names = table.loc[table["id"] == query.station, "name"]
    if names.empty:
        return None
    out = {"id": query.station, "name": names.iloc[0], "chosen": query.station in query.choose}
    job = service.recent_fetch(request, [query.station])
    if job is None:
        return out
    if not job.is_finished:
        return {**out, "progress": progress_context(request, job)}
    found, _failures = service.fetched(job)
    if found and found[0].file.exists():
        return {**out, "record": find_page.record(found[0], base)}
    if job.status == Status.FAILED:
        out["error"] = job.error
    return out


@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
@disk_required
def get(request, workspace_id=None, run_id=None):
    """What downloads: the list, an opened station's record, or the records of those
    ticked."""
    place = Place(request, workspace_id, run_id)
    if request.method != "POST":
        return redirect(place.find)
    query = sent(request)
    if request.POST.get("intent") == "list":
        service.start_list_download(request)
        return redirect(place.url(query))
    if station := request.POST.get("open"):
        query = replace(query, station=station)
        try:
            service.start_fetch(request, [station])
        except service.StationChoiceError as exc:
            messages.error(request, str(exc))
            query = replace(query, station="")
        return redirect(place.url(query, "record"))
    if place.run is not None and archive_files.fetching(place.run):
        messages.error(request, _("The records you chose before are still on their way."))
        return redirect(review_url(place.run))
    try:
        job = service.start_fetch(request, list(query.choose))
    except service.StationChoiceError as exc:
        messages.error(request, str(exc))
        return redirect(place.url(query))
    run = place.run or stage(request, place.space, [])
    archive_files.take(run)  # one that finished unseen, before this one takes its place
    archive_files.expect(run, job)
    return redirect(review_url(run))
