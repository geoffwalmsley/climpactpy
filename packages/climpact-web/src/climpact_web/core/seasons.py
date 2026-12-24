"""The words for a workspace's season (#408): the core's user-defined season
(:class:`climpact.config.Season`, #405) in the interface language.

The settings, a job's parameters and a saved workspace hold a season as its first and last
month, ``{"first": 11, "last": 3}`` (:func:`record`, :func:`from_record`). Its files are
named by the months' initials (``txx_NDJFM``) and a season is named by the year it starts
in: ``2000/01`` when it crosses the new year, else ``2000`` (``Season.year_label``).
"""

from __future__ import annotations

import re

from django.utils.dates import MONTHS, MONTHS_3
from django.utils.translation import gettext as _

# The suffixes of the seasons' tables: the initials of 2 to 11 months in a row (none is ANN,
# MON or DAY).
_INITIALS = "JFMAMJJASOND" * 2
CODES = frozenset(_INITIALS[i : i + n] for i in range(12) for n in range(2, 12))
_SUFFIX = re.compile(r"_([JFMASOND]{2,11})$")

_ENGLISH = {
    name: n
    for n, name in enumerate(
        ("January", "February", "March", "April", "May", "June", "July", "August", "September",
         "October", "November", "December"), 1)
}  # fmt: skip
_DESCRIBED = re.compile(r" \((\w+) to (\w+)\)$")

# The URL parameter that asks for the season's values, and its value (?period=season).
PARAM = "period"
SEASON = "season"


def from_record(value: dict | None):
    """The :class:`~climpact.config.Season` of the settings' ``{"first", "last"}``; None
    without one. ValueError for months that are no season."""
    from climpact.config import Season

    if value is None:
        return None
    return Season(value["first"], value["last"])


def record(first: int, last: int) -> dict:
    return {"first": int(first), "last": int(last)}


def length(first: int, last: int) -> int:
    """How many months there are from ``first`` to ``last``, over the new year or not."""
    return (last - first) % 12 + 1


def code_of(name: str) -> str:
    """The season's code in a table's name: ``txx_NDJFM`` -> ``NDJFM``; else empty."""
    found = _SUFFIX.search(name)
    return found[1] if found and found[1] in CODES else ""


def without_code(name: str) -> str:
    """The name without its season's code: ``txx_NDJFM`` -> ``txx``."""
    code = code_of(name)
    return name[: -len(code) - 1] if code else name


def label(season) -> str:
    """``Nov–Mar``, beside an index's name and on the switch from the annual values."""
    return f"{MONTHS_3[season.first]}–{MONTHS_3[season.last]}".title()


def _months(first: int, last: int) -> str:
    return _("%(first)s to %(last)s") % {"first": MONTHS[first], "last": MONTHS[last]}


def description(season) -> str:
    """``November to March``."""
    return _months(season.first, season.last)


def split_definition(text: str) -> tuple[str, str]:
    """A definition the core writes for a season, and the season in the interface language:
    ``Seasonal warmest daily TX (November to March)`` -> ``("Seasonal warmest daily TX",
    "November to March")``; the text and "" for any other."""
    found = _DESCRIBED.search(text)
    if not found or found[1] not in _ENGLISH or found[2] not in _ENGLISH:
        return text, ""
    return text[: found.start()], _months(_ENGLISH[found[1]], _ENGLISH[found[2]])


def year_label(year: float, crosses_year: bool) -> str:
    """The season starting in ``year``: ``2000/01`` when it crosses the new year, else
    ``2000`` (as ``Season.year_label``, for a series that carries no season)."""
    year = int(round(year))
    return f"{year}/{(year + 1) % 100:02d}" if crosses_year else str(year)


def asked(request) -> bool:
    """Whether the address asks for the season's values."""
    return request.GET.get(PARAM) == SEASON


def kept(seasonal: bool) -> dict:
    """The URL parameter that keeps a link on the season's values."""
    return {PARAM: SEASON} if seasonal else {}


def switch(label_: str, seasonal: bool, annual_href: str, season_href: str) -> list[dict]:
    """The links of the "Annual | Nov–Mar" control (``stations/_period.html``)."""
    return [
        {"key": "", "label": _("Annual"), "href": annual_href, "current": not seasonal},
        {"key": SEASON, "label": label_, "href": season_href, "current": seasonal},
    ]
