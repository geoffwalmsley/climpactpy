"""The hosted site's limits on Explore (#469).

A visitor who explores opens many stations, so the job that makes a station's summary is
left out of the limits on other jobs (:mod:`climpact_web.core.limits`): it takes none of
the day's quota of calculations, and nobody's workspace waits behind it (the worker takes
it only when no other download waits). What it costs is a request to NOAA and a few
seconds of the worker, once for each station in ``KEEP_DAYS``, whoever asks. These limits
bound that, for one visitor and for everyone:

- ``EXPLORE_MAX_ACTIVE_PER_IP``: summaries being made for one client at once. More wait in
  the page, which asks again by itself.
- ``EXPLORE_MAX_HOURLY_PER_IP``: stations nobody had opened that one client opens in an
  hour. A station whose summary is kept costs nothing and is never refused.
- ``EXPLORE_MAX_QUEUED``: summaries waiting, for everyone. The page asks again.
- ``EXPLORE_MAX_DAILY``: summaries made in 24 hours, for everyone, so that no number of
  clients makes this site a burden on NOAA or fills its own disk.

Before any of them, a visitor is checked to be a person (:func:`human`), once a visit:
Cloudflare Turnstile, as on the forms that start other work, when the site has its keys.

Off in local mode, like the other limits, and each is off at 0. They count the jobs
themselves, which belong to no session, so a visitor cannot delete them. As in
:mod:`climpact_web.core.limits`, they are a brake, not a lock.
"""

from __future__ import annotations

import datetime as dt

from django.conf import settings
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from climpact_web.core.limits import (
    TOKEN_FIELD,
    Refused,
    check_disk,
    client_key,
    turnstile_enabled,
    verify_turnstile,
)

ASK_AGAIN = 5  # seconds before the page asks again by itself
HUMAN_KEY = "explore_human"  # in the session: [client, until]
HUMAN_HOURS = 12


def human(request) -> bool:
    """Whether this visitor has been checked to be a person (always, without Turnstile).

    A token sent with the request (the page gets one from Turnstile's widget when it is
    told ``human``) is checked with Cloudflare, which may raise :class:`Refused`; a good
    one is remembered in the session for ``HUMAN_HOURS``, so the visitor is asked once and
    not for every station. It is remembered for the address it was given to: a session
    passed to other machines has to be checked again."""
    if not turnstile_enabled():
        return True
    now = timezone.now().timestamp()
    key = client_key(request)
    kept = request.session.get(HUMAN_KEY)
    if isinstance(kept, list) and len(kept) == 2 and kept[0] == key and kept[1] > now:
        return True
    if not request.POST.get(TOKEN_FIELD):
        return False
    try:
        verify_turnstile(request)
    except Refused as refused:
        if refused.status == 400:  # the forms' words are about a form: say it for this page
            refused.message = _("We could not confirm that you are a person. Try again.")
        raise
    request.session[HUMAN_KEY] = [key, now + HUMAN_HOURS * 3600]
    return True


def check(request, kind: str) -> None:
    """Refuse a new summary when this client or the site has had its share (hosted mode).
    A refusal with ``retry_after`` is one the page waits out by itself."""
    if not settings.IS_HOSTED:
        return
    from climpact_web.jobs.models import Job, Status

    check_disk()
    now = timezone.now()
    jobs = Job.objects.filter(kind=kind)
    unfinished = jobs.filter(status__in=(Status.QUEUED, Status.RUNNING), cancel_requested=False)
    key = client_key(request)

    limit = settings.EXPLORE_MAX_ACTIVE_PER_IP
    if limit > 0:
        active = unfinished.filter(client=key).count()
        if active >= limit:
            raise Refused(
                f"explore-active:{active}",
                _(
                    "Climpact is still getting the last stations you opened. Try this one "
                    "again in a moment."
                ),
                retry_after=ASK_AGAIN,
            )
    limit = settings.EXPLORE_MAX_HOURLY_PER_IP
    if limit > 0:
        hour = jobs.filter(client=key, created_at__gte=now - dt.timedelta(hours=1)).count()
        if hour >= limit:
            raise Refused(
                f"explore-hourly:{hour}",
                ngettext(
                    "You have opened %(count)d new station in the last hour, the most this "
                    "site gets for one visitor. Stations that someone has opened before "
                    "still open at once. Try this one again later.",
                    "You have opened %(count)d new stations in the last hour, the most this "
                    "site gets for one visitor. Stations that someone has opened before "
                    "still open at once. Try this one again later.",
                    hour,
                )
                % {"count": hour},
            )
    limit = settings.EXPLORE_MAX_QUEUED
    if limit > 0:
        queued = unfinished.filter(status=Status.QUEUED).count()
        if queued >= limit:
            raise Refused(
                f"explore-queue:{queued}",
                _("Many people are exploring just now. Try this station again in a moment."),
                status=503,
                retry_after=ASK_AGAIN * 2,
            )
    limit = settings.EXPLORE_MAX_DAILY
    if limit > 0:
        day = jobs.filter(created_at__gte=now - dt.timedelta(days=1)).count()
        if day >= limit:
            raise Refused(
                f"explore-daily:{day}",
                _(
                    "Climpact has got as many new stations as it can for today. Stations "
                    "that someone has opened before still open at once. Try this one again "
                    "tomorrow."
                ),
                status=503,
            )
