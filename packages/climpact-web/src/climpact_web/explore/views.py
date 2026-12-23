"""Explore (#469): a map of the world's stations, and a station at a glance.

The page is one map (``js/explore.js``) that asks for three things: the stations to draw
(:func:`stations`), a place someone types (:func:`places`) and a station's summary
(:func:`station`, which the page asks again and again while one is made). Only
:func:`make` starts work: it queues the job that gets the record from NOAA and calculates
its indices, unless the summary is kept already. It has a URL of its own because the
edge's rate limit counts by path (``deploy/cloudflare/rate-limit.txt``).

The landing page (#475) sends its visitors here by :func:`go`, which chooses the station
for what they typed or picked and opens the map on it, and lists what they type with
:func:`suggest`. Neither starts work.
"""

from __future__ import annotations

import logging
from urllib.parse import urlencode

from django.conf import settings
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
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


# ---- from the landing page (#475) ----------------------------------------------------------

MOST_TEXT = 100  # characters of what is typed
MOST_STATIONS = 4  # stations suggested for it


def _open(station_id: str) -> str:
    return f"{reverse('explore:page')}?station={station_id}"


def _to_place(lat: float, lon: float) -> str:
    return f"{reverse('explore:go')}?lat={lat:.3f}&lon={lon:.3f}"


def _number(text: str | None, most: float) -> float | None:
    try:
        value = float(text or "")
    except ValueError:
        return None
    return value if abs(value) <= most else None


def _place_at(text: str) -> tuple[float, float] | None:
    """Where the place of a name is: the largest of that name, or the first that starts
    with what was typed."""
    found = gazetteer.find(text)
    if found:
        return found[0].lat, found[0].lon
    key = gazetteer.key(text)[:60]
    starting = _places_starting(key) if len(key) >= 2 else []
    return (starting[0]["lat"], starting[0]["lon"]) if starting else None


def _station_for(text: str) -> str | None:
    """The station for what someone typed: a station's id, a place (the station near it
    that says most) or a station's name."""
    if is_station_id(text.upper()) and service.on_map(text.upper()):
        return text.upper()
    place = _place_at(text)
    if place is not None:
        return service.near(*place)
    stations = service.named(text, most=1)
    return stations[0]["id"] if stations else None


@never_cache
@require_safe
def go(request):
    """Open the map on a station: the one for what was typed (``q``), the one near a place
    (``lat`` and ``lon``), or one at random (``any``). What nothing is found for goes to
    the map's own search, with the words in it. It works without JavaScript: the landing
    page's search is a form that comes here."""
    page_url = reverse("explore:page")
    if service.map_stations() is None:
        return redirect(page_url)  # the page says where the list is
    text = " ".join(request.GET.get("q", "").split())[:MOST_TEXT]
    lat, lon = _number(request.GET.get("lat"), 90), _number(request.GET.get("lon"), 180)
    if lat is not None and lon is not None:
        found = service.near(lat, lon)
    elif text:
        found = _station_for(text)
    elif "any" in request.GET:
        found = service.surprise()
    else:
        return redirect(page_url)
    if found is None:
        return redirect(f"{page_url}?{urlencode({'q': text})}" if text else page_url)
    return redirect(_open(found))


def _zone_place(zone: str):
    """The town a time zone is named after: ``Australia/Sydney`` -> Sydney."""
    if "/" not in zone or len(zone) > 64 or zone.startswith("Etc/"):
        return None
    found = gazetteer.find(zone.rsplit("/", 1)[1].replace("_", " "))
    return found[0] if found else None


@require_safe
def suggest(request):
    """What the landing page's search lists as someone types (``q``): towns, and stations
    of that name, each with where it goes. With ``zone``, the browser's time zone, the
    town it is named after: the page offers it as a place near the visitor, without
    asking where they are."""
    if service.map_stations() is None:
        return JsonResponse({"places": [], "stations": []})
    zone = request.GET.get("zone", "")
    if zone:
        place = _zone_place(zone)
        near = {"name": place.name, "url": _to_place(place.lat, place.lon)} if place else None
        return JsonResponse({"near": near})
    text = " ".join(request.GET.get("q", "").split())[:MOST_TEXT]
    key = gazetteer.key(text)[:60]
    places = _places_starting(key) if len(key) >= 2 else []
    return JsonResponse(
        {
            "places": [
                {"name": place["name"], "url": _to_place(place["lat"], place["lon"])}
                for place in places
            ],
            "stations": [
                {
                    "name": station["name"],
                    "country": station["country"],
                    "years": station["years"],
                    "url": _open(station["id"]),
                }
                for station in service.named(text, most=MOST_STATIONS)
            ],
        }
    )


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
