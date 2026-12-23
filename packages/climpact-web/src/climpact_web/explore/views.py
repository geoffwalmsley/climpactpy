"""Explore (#469): a map of the world's stations, and a station at a glance.

The page is one map (``js/explore.js``) that asks for three things: the stations to draw
(:func:`stations`), a place someone types (:func:`places`) and a station's summary
(:func:`station`, which the page asks again and again while one is made). Only
:func:`make` starts work: it queues the job that gets the record from NOAA and calculates
its indices, unless the summary is kept already. It has a URL of its own because the
edge's rate limit counts by path (``deploy/cloudflare/rate-limit.txt``).
"""

from __future__ import annotations

import logging

from django.conf import settings
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils.translation import get_language
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe

from climpact.sources.ghcn import is_station_id
from climpact_web.archive import places as gazetteer
from climpact_web.archive import service as archive
from climpact_web.core.limits import Refused, client_ip, turnstile_enabled
from climpact_web.explore import limits, service

MOST_PLACES = 6
LIST_SECONDS = 3600  # how long a browser and the edge keep the map's stations
logger = logging.getLogger("climpact_web.limits")


@require_safe
def page(request):
    kept = archive.stations()
    stations = service.map_stations()
    context = {
        "bleed": True,
        "station_count": len(stations["id"]) if stations else 0,
        "has_list": stations is not None,
        "list_job": kept.job,
        "find_url": reverse("stations:find"),
        "human": _human(),
        "strings": strings(),
        "urls": {
            "stations": reverse("explore:stations"),
            "places": reverse("explore:places"),
            "station": reverse("explore:station", args=["STATION"]),
            "make": reverse("explore:make", args=["STATION"]),
            "workspace": reverse("stations:find_get"),
            "index": _index_url(),
        },
    }
    return render(request, "explore/explore.html", context)


def _human() -> dict | None:
    """What the page needs to get a Turnstile token, when the site checks for people."""
    if not turnstile_enabled():
        return None
    return {
        "sitekey": settings.TURNSTILE_SITE_KEY,
        "script": f"{settings.TURNSTILE_ORIGIN}/turnstile/v0/api.js?render=explicit",
        "language": get_language() or "auto",
    }


def strings() -> dict:
    """What js/explore.js says, in the reader's language. ``%s`` is filled in by the page."""
    return {
        "years": _("%s years"),
        "elevation": _("%s m above sea level"),
        "of_weather": _("of daily weather, %s–%s"),
        "in_view": _("%s in view"),
        "km": _("%s km"),
        "close": _("Close"),
        "nothing": _("Nothing found"),
        "seen": _("Seen before"),
        "stations": _("Stations"),
        "places": _("Places"),
        "queued": _("Waiting for a turn…"),
        "getting": _("Getting %s years of daily weather from NOAA…"),
        "calculating": _("Working out how the climate has changed…"),
        "waiting_note": _(
            "The first visit to a station takes a few seconds. After that it is kept for everyone."
        ),
        "worker_missing": _("Nothing is running the calculations. Start Climpact again."),
        "failed": _("This station's record could not be shown."),
        "checking": _("Checking that you are a person…"),
        "not_checked": _(
            "We could not check that you are a person. Try again, or reload the page."
        ),
        "try_again": _("Try again"),
        "gaps": _(
            "This record has too many gaps to show how the climate here has changed. "
            "What it does hold is below."
        ),
        "heat": _("Heat"),
        "cold": _("Cold"),
        "rain": _("Rain"),
        "records": _("Records"),
        "usual_year": _("A usual year"),
        "highs_lows": _("Daily highs and lows"),
        "rain_month": _("Rain in the month"),
        "nearby": _("Nearby stations"),
        "no_value": _("no value"),
        "stripes_baseline": _("Each stripe is a year: blue was cooler and red warmer than %s."),
        "stripes_record": _(
            "Each stripe is a year: blue was cooler and red warmer than the record's average."
        ),
        "last_years": _("Last %s years"),
        "whole_record": _("Average of the record"),
        "compared": _("%s, against %s"),
        "up_from": _("up from %s"),
        "down_from": _("down from %s"),
        "same": _("about the same"),
        "chart_key": _("Thin line: each year. Thick line: the average of 11 years."),
        "chart_key_trend": _("Dashed line: the trend."),
        "chart_key_then": _("Bar: the average of %s."),
        "warmest_year": _("Warmest year"),
        "warmest_since": _("%s of the 10 warmest years are since 2000"),
        "trend": _("Trend"),
        "years_with_data": _("%s years have enough days to count."),
        "trend_fit": _("Trend: %s %s per decade (95%% interval %s to %s), %s–%s.").replace(
            "%%", "%"
        ),
        "about_index": _("About %s"),
        "source": _("Daily records: GHCN-Daily, NOAA, as downloaded on %s."),
        "noaa_record": _("NOAA's file"),
        "deeper_title": _("Go deeper"),
        "deeper_text": _("All %s indices, the quality checks and the files."),
        "deeper_gaps": _("The quality checks, which show where the gaps are, and the files."),
        "open_workspace": _("Open in a workspace"),
        "units": {"°C": _("°C"), "days": _("days"), "mm": _("mm")},
    }


def _index_url() -> str:
    """An index's page of the reference, with INDEX where its name goes; empty without."""
    from django.urls import NoReverseMatch

    try:
        return reverse("help:index", args=["INDEX"])
    except NoReverseMatch:
        return ""


@require_safe
def stations(request):
    made = service.map_stations_json()
    if made is None:
        raise Http404
    response = HttpResponse(made, content_type="application/json")
    # The same for everyone, and 1.5 MB: Cloudflare keeps it (deploy/cloudflare/
    # cache-static.txt), so the server writes it out about once an hour.
    response["Cache-Control"] = f"public, max-age={LIST_SECONDS}"
    return response


@require_safe
def places(request):
    """Towns whose name starts with what is typed, the largest first."""
    text = gazetteer.key(request.GET.get("q", ""))[:60]
    found = _places_starting(text) if len(text) >= 2 else []
    return JsonResponse({"places": found})


def _places_starting(text: str) -> list[dict]:
    lines = gazetteer._lines()
    wanted = b"|" + text.encode()
    out, seen, at = [], set(), 0
    while len(out) < MOST_PLACES and (at := lines.find(wanted, at)) >= 0:
        start, end = lines.rfind(b"\n", 0, at) + 1, lines.find(b"\n", at)
        end = len(lines) if end < 0 else end
        at = end
        place = gazetteer._place(lines[start:end])
        if place.full_name in seen:
            continue
        seen.add(place.full_name)
        # The file's first name is the place's own: a match there comes before an
        # alternative name's.
        own = lines[start:end].startswith(wanted)
        out.append({"name": place.full_name, "lat": place.lat, "lon": place.lon, "own": own})
    return sorted(out, key=lambda place: not place["own"])


def _known(station_id: str) -> None:
    if not is_station_id(station_id) or service.on_map(station_id) is None:
        raise Http404


def _answer(now: dict) -> JsonResponse:
    if now["state"] == "working" and not settings.IS_HOSTED:
        from climpact_web.jobs.worker import worker_running

        now["worker_missing"] = now["stage"] == "queued" and not worker_running()
    return JsonResponse(now)


@never_cache
@require_safe
def station(request, station_id: str):
    """A station's summary, or how far making it is."""
    _known(station_id)
    return _answer(service.state(station_id))


@never_cache
@require_POST
def make(request, station_id: str):
    """Start making a station's summary, unless it is kept or being made. On the hosted
    site the visitor is checked to be a person first, once a visit (``human``: the page
    gets a token from Turnstile and asks again with it). A refusal by the hosted limits is
    an answer the page shows (``refused``, with ``retry`` seconds when it
    is worth asking again), and is logged as the other refusals are."""
    _known(station_id)
    now = service.state(station_id)
    if now["state"] in ("none", "failed"):
        try:
            if not limits.human(request):
                return JsonResponse({"state": "human"})  # the page gets a token and asks again
            service.start(request, station_id)
        except Refused as refused:
            logger.warning(
                "Refused %s %s from %s: %s",
                request.method,
                request.path,
                client_ip(request),
                refused.reason,
            )
            answer = {"state": "refused", "message": refused.message}
            if refused.retry_after:
                answer["retry"] = refused.retry_after
            return JsonResponse(answer)
        now = service.state(station_id)
        if now["state"] == "none":  # queued this instant
            now = {"state": "working", "stage": "queued", "percent": 0}
    return _answer(now)


make.starts_work = True  # rate-limited at the edge (test_deploy_files.py)
