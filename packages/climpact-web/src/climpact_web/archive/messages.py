"""What went wrong with a download, in plain words. A job keeps the reason (a short code), so
a page can say it in its reader's language."""

from __future__ import annotations

from django.utils.translation import gettext as _

UNAVAILABLE = "unavailable"  # NOAA can't be reached, or breaks off
NOT_FOUND = "not-found"
UNUSABLE = "unusable"  # the file is too large, or isn't a station's record
EMPTY = "empty"  # no rain and no temperatures


def unavailable_message() -> str:
    return _(
        "NOAA's server is not answering just now, so nothing could be downloaded. Your own "
        "data and calculations are not affected. Try again later."
    )


def list_unusable_message() -> str:
    return _("NOAA's list of stations could not be read. The list in use has not changed.")


def no_space_message() -> str:
    return _("There is not enough free disk space to download station data. Try again later.")


def failure_message(station: str, reason: str) -> str:
    """Why one station could not be fetched."""
    if reason == NOT_FOUND:
        return _("NOAA's archive has no station %(station)s.") % {"station": station}
    if reason == EMPTY:
        return _("Station %(station)s has no rain or temperature values.") % {"station": station}
    if reason == UNUSABLE:
        return _("NOAA's file for station %(station)s can't be read.") % {"station": station}
    return unavailable_message()
