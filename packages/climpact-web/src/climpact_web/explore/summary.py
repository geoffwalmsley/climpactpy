"""A station at a glance, for Explore (#469): a few of its indices in plain words.

:func:`summarise` takes the results of :func:`climpact.calculate` and gives a dictionary
that ``js/explore.js`` draws as it is: the year's mean temperature (the stripes and the
headline), a card for each index that says something at this station, the records, and
the months of a usual year. Every number is the core's: an index's series is its annual
file's, and a trend is Sen's slope with its 95% interval, as on a station's own pages.

What differs from those pages is the reading. A trend is fitted from the first year with a
value to the last, so a record that starts late still has one, and "now" is compared with
"then": the last ten years against a 30-year baseline (1961-1990 where the station has it).
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
from django.utils.translation import gettext as _

from climpact_web.core import numbers

VERSION = 1  # of the dictionary: a kept summary of another version is made again

BASELINE = (1961, 1990)
BASELINE_YEARS = 30
MIN_BASELINE_VALUES = 20  # years with a value, of the baseline's 30
RECENT = (10, 15)  # years: the last ten, or the last fifteen where those have gaps
LATELY = 2  # years: "the last ten years" ended no longer ago than this, or are named
MIN_RECENT_SHARE = 0.7  # of them with a value
MIN_TREND_YEARS = 20  # with a value
MIN_TREND_SPAN = 30  # years from the first of them to the last
MIN_MONTH_DAYS = 150  # of a usual year's 30: each month's days with a high and a low
MIN_MONTH_YEARS = 10  # of those 30: each month's totals of rain

DEGREES, DAYS, MM = "°C", "days", "mm"


@dataclass(frozen=True)
class Card:
    index: str  # as in climpact.Results.annual
    code: str
    group: str  # heat, cold or rain
    title: str
    about: str
    unit: str
    least: float = 0.0  # shown when the index's mean over the record is at least this
    decimals: int = 1


def cards() -> list[Card]:
    """The indices a station can show, in order. Those of ``_HOT_DAYS`` and
    ``_HEAVY_RAIN`` are alternatives: a station shows the first that says something."""
    return [
        Card(
            "txx",
            "TXx",
            "heat",
            _("Hottest day of the year"),
            _("The highest temperature reached on any day of the year."),
            DEGREES,
        ),
        *_HOT_DAYS(),
        Card(
            "tr",
            "TR",
            "heat",
            _("Warm nights"),
            _("Nights that stay above 20 °C: the kind that make it hard to sleep."),
            DAYS,
            least=2,
            decimals=0,
        ),
        Card(
            "tnn",
            "TNn",
            "cold",
            _("Coldest night of the year"),
            _("The lowest temperature reached on any night of the year."),
            DEGREES,
        ),
        Card(
            "fd",
            "FD",
            "cold",
            _("Frost nights"),
            _("Nights when the temperature falls below 0 °C."),
            DAYS,
            least=2,
            decimals=0,
        ),
        Card(
            "id",
            "ID",
            "cold",
            _("Days below freezing"),
            _("Days when the temperature never rises above 0 °C."),
            DAYS,
            least=5,
            decimals=0,
        ),
        Card(
            "prcptot",
            "PRCPTOT",
            "rain",
            _("Rain in a year"),
            _("All the rain and melted snow of the year's wet days."),
            MM,
            decimals=0,
        ),
        Card(
            "rx1day",
            "Rx1day",
            "rain",
            _("Wettest day of the year"),
            _("The most rain to fall in a single day of the year."),
            MM,
            decimals=0,
        ),
        *_HEAVY_RAIN(),
        Card(
            "cdd",
            "CDD",
            "rain",
            _("Longest dry spell"),
            _("The longest run of days in the year with less than 1 mm of rain."),
            DAYS,
            decimals=0,
        ),
    ]


def _HOT_DAYS() -> list[Card]:  # noqa: N802  (a table, read as one)
    about = _("Days when the temperature reaches %(degrees)s °C or more.")
    return [
        Card(
            "txge35",
            "TXge35",
            "hot-days",
            _("Days of 35 °C or more"),
            about % {"degrees": 35},
            DAYS,
            least=10,
            decimals=0,
        ),
        Card(
            "txge30",
            "TXge30",
            "hot-days",
            _("Days of 30 °C or more"),
            about % {"degrees": 30},
            DAYS,
            least=10,
            decimals=0,
        ),
        Card(
            "su",
            "SU",
            "hot-days",
            _("Summer days"),
            _("Days when the temperature rises above 25 °C."),
            DAYS,
            least=1,
            decimals=0,
        ),
    ]


def _HEAVY_RAIN() -> list[Card]:  # noqa: N802
    return [
        Card(
            "r20mm",
            "R20mm",
            "heavy-rain",
            _("Days of heavy rain"),
            _("Days with 20 mm of rain or more."),
            DAYS,
            least=3,
            decimals=0,
        ),
        Card(
            "r10mm",
            "R10mm",
            "heavy-rain",
            _("Days of steady rain"),
            _("Days with 10 mm of rain or more."),
            DAYS,
            least=1,
            decimals=0,
        ),
    ]


_GROUPS = {"hot-days": "heat", "heavy-rain": "rain"}


# ---- numbers -----------------------------------------------------------------------------


def _number(value, decimals: int = 2) -> float | None:
    """A value for JSON, which has no NaN."""
    if value is None or not math.isfinite(float(value)):
        return None
    return round(float(value), decimals)


def _trimmed(series: pd.Series) -> pd.Series:
    """From the first year with a value to the last."""
    valid = series.dropna()
    if valid.empty:
        return valid
    return series.loc[valid.index[0] : valid.index[-1]]


def _trend(series: pd.Series) -> dict | None:
    """Sen's slope per decade over the years of ``series`` with a value, and its 95%
    interval, from the core's own estimator (:mod:`climpact.trends`).

    A station's own pages fit no trend when more than 30% of the years are missing, as
    Climpact for R does. Many public records have such gaps and still show the change over
    a century, so here the years with a value are fitted wherever they fall, when there
    are ``MIN_TREND_YEARS`` of them over ``MIN_TREND_SPAN`` years or more."""
    from climpact.trends import confint_zyp, r_median, sen_slope

    valid = series.dropna()
    if len(valid) < MIN_TREND_YEARS or valid.index[-1] - valid.index[0] + 1 < MIN_TREND_SPAN:
        return None
    first = int(valid.index[0])
    x = (valid.index.to_numpy() - first).astype(float)
    y = valid.to_numpy(dtype=float)
    slope, slopes = sen_slope(x, y)
    try:
        lower, upper = confint_zyp(x, y, slopes)
    except ValueError:
        return None
    if not all(math.isfinite(v) for v in (slope, lower, upper)):
        return None
    significant = lower > 0 or upper < 0
    return {
        "slope": _number(10 * slope, 3),
        "lower": _number(10 * lower, 3),
        "upper": _number(10 * upper, 3),
        "intercept": _number(r_median(y - slope * x), 3),  # at the first year fitted
        "from": first,
        "to": int(valid.index[-1]),
        "years": int(len(valid)),
        "significant": bool(significant),
        "direction": ("up" if slope > 0 else "down") if significant else "flat",
    }


def _recent(temperature: pd.Series) -> int | None:
    """How many of the last years stand for "now": the first of ``RECENT`` that has enough
    years with a value."""
    last = int(temperature.index[-1])
    for years in RECENT:
        if temperature.loc[last - years + 1 : last].notna().sum() >= MIN_RECENT_SHARE * years:
            return years
    return None


def _baseline(temperature: pd.Series) -> tuple[int, int] | None:
    """The 30 years "now" is compared with: 1961-1990 where the station has them, or else
    its own first 30 years, when the record is long enough to tell them from the last ten."""
    start, end = BASELINE
    if temperature.loc[start:end].notna().sum() >= MIN_BASELINE_VALUES:
        return BASELINE
    valid = temperature.dropna()
    if valid.empty:
        return None
    start = int(valid.index[0])
    end = start + BASELINE_YEARS - 1
    recent_start = int(valid.index[-1]) - RECENT[-1] + 1
    if end >= recent_start or temperature.loc[start:end].notna().sum() < MIN_BASELINE_VALUES:
        return None
    return start, end


def _then_and_now(series: pd.Series, baseline, recent, last_year: int):
    """The baseline's mean and the last years' mean; None for one without enough years."""
    now = None
    if recent is not None:
        values = series.loc[last_year - recent + 1 : last_year].dropna()
        now = float(values.mean()) if len(values) >= MIN_RECENT_SHARE * recent else None
    then = None
    if baseline is not None:
        base = series.loc[baseline[0] : baseline[1]].dropna()
        then = float(base.mean()) if len(base) >= MIN_BASELINE_VALUES else None
    return then, now


def _series(series: pd.Series, decimals: int) -> dict:
    return {
        "first": int(series.index[0]),
        "values": [_number(v, decimals) for v in series.to_numpy()],
        "years": int(series.notna().sum()),  # with a value
    }


# ---- words -------------------------------------------------------------------------------


def _signed(value: float, decimals: int) -> str:
    text = f"{abs(value):.{decimals}f}"
    return ("+" if value >= 0 else "−") + text


def _trend_words(trend: dict | None, unit: str, decimals: int) -> str:
    if trend is None:
        return _("Too few years for a trend")
    if not trend["significant"]:
        return _("No clear trend")
    units = {DEGREES: _("°C"), DAYS: _("days"), MM: _("mm")}[unit]
    # A slope is small beside the values: one more decimal than they have.
    # The no-break space before a unit is joined here, never part of a message (#205).
    return numbers.in_text(
        _("%(change)s %(units)s per decade")
        % {"change": _signed(trend["slope"], decimals + 1), "units": units}
    )


def _headline(then, now, baseline, recent, span, trend) -> str:
    """How the temperature has changed, in a sentence."""
    return numbers.in_text(_headline_words(then, now, baseline, recent, span, trend))


def _headline_words(then, now, baseline, recent, span, trend) -> str:
    if then is not None and now is not None:
        change = now - then
        period = f"{baseline[0]}–{baseline[1]}"
        if span is not None:  # the years of "now" ended long ago: they are named
            said = {"years": f"{span[0]}–{span[1]}", "period": period}
            if abs(change) < 0.1:
                return _("%(years)s was about as warm as %(period)s.") % said
            words = (
                _("%(years)s was %(change)s °C warmer than %(period)s.")
                if change > 0
                else _("%(years)s was %(change)s °C cooler than %(period)s.")
            )
            return words % {**said, "change": f"{abs(change):.1f}"}
        said = {"years": recent, "period": period}
        if abs(change) < 0.1:
            return _("The last %(years)d years were about as warm as %(period)s.") % said
        words = (
            _("The last %(years)d years were %(change)s °C warmer than %(period)s.")
            if change > 0
            else _("The last %(years)d years were %(change)s °C cooler than %(period)s.")
        )
        return words % {**said, "change": f"{abs(change):.1f}"}
    if trend is not None and trend["significant"]:
        words = (
            _("It has warmed by %(change)s °C a decade since %(year)d.")
            if trend["slope"] > 0
            else _("It has cooled by %(change)s °C a decade since %(year)d.")
        )
        return words % {"change": f"{abs(trend['slope']):.2f}", "year": trend["from"]}
    return _("The record is too short or too broken to say how the temperature has changed.")


# ---- the parts ---------------------------------------------------------------------------


def _temperature(annual: pd.DataFrame, this_year: int) -> dict | None:
    """The year's mean temperature. ``this_year`` is the year the record was downloaded:
    a station's years of "now" are its last ones with a value, and many records stopped,
    or grew gaps, long ago. "The last 10 years" would then be read as today's, so
    ``recent_span`` gives the years to name instead; it is None where they are recent."""
    if "tmm" not in annual:
        return None
    series = _trimmed(annual["tmm"])
    if series.empty:
        return None
    baseline, recent = _baseline(series), _recent(series)
    last_year = int(series.index[-1])
    then, now = _then_and_now(series, baseline, recent, last_year)
    span = None
    if now is not None and last_year < this_year - LATELY:
        span = [last_year - recent + 1, last_year]
    trend = _trend(series)
    valid = series.dropna()
    # What the stripes are coloured against: the baseline's mean, or the record's.
    reference = then if then is not None else float(valid.mean())
    warmest = valid.sort_values(ascending=False).head(10)
    return {
        **_series(series, 2),
        "reference": _number(reference),
        "baseline": list(baseline) if baseline and then is not None else None,
        "recent": recent if now is not None else None,
        "recent_span": span,
        "last_year": last_year,
        "then": _number(then),
        "now": _number(now),
        "change": _number(now - then) if then is not None and now is not None else None,
        "trend": trend,
        "trend_words": _trend_words(trend, DEGREES, 1),
        "headline": _headline(then, now, baseline, recent, span, trend),
        "warmest_year": int(warmest.index[0]),
        "warmest_value": _number(warmest.iloc[0]),
        "warmest_since_2000": int((warmest.index >= 2000).sum()) if len(warmest) == 10 else None,
    }


def _card(card: Card, annual: pd.DataFrame, baseline, recent, last_year: int) -> dict | None:
    if card.index not in annual:
        return None
    series = _trimmed(annual[card.index])
    if series.notna().sum() < 10 or (card.least and float(series.mean()) < card.least):
        return None
    then, now = _then_and_now(series, baseline, recent, last_year)
    trend = _trend(series)
    return {
        "index": card.index,
        "code": card.code,
        "group": _GROUPS.get(card.group, card.group),
        "title": card.title,
        "about": card.about,
        "unit": card.unit,
        "decimals": card.decimals,
        **_series(series, 2),
        "mean": _number(series.mean()),
        "then": _number(then),
        "now": _number(now),
        "trend": trend,
        "trend_words": _trend_words(trend, card.unit, card.decimals),
    }


def _cards(annual: pd.DataFrame, baseline, recent, last_year: int) -> list[dict]:
    out, taken = [], set()
    for card in cards():
        if card.group in taken:  # an alternative of one already shown
            continue
        made = _card(card, annual, baseline, recent, last_year)
        if made is not None:
            out.append(made)
            if card.group in _GROUPS:
                taken.add(card.group)
    return out


def _records(data) -> list[dict]:
    """The highest and lowest values of the daily record. NOAA's own quality flags have
    already taken out the values it does not trust."""
    out = []
    for key, variable, highest, title, unit in (
        ("hottest", "tasmax", True, _("Hottest day"), DEGREES),
        ("coldest", "tasmin", False, _("Coldest night"), DEGREES),
        ("wettest", "pr", True, _("Wettest day"), MM),
    ):
        values = data[variable].to_series().dropna()
        if values.empty:
            continue
        day = values.idxmax() if highest else values.idxmin()
        out.append(
            {
                "key": key,
                "title": title,
                "value": _number(values.loc[day], 1),
                "unit": unit,
                "date": pd.Timestamp(day).date().isoformat(),
            }
        )
    return out


def _months(data, monthly: pd.DataFrame) -> dict | None:
    """A usual year: each month's mean daily high and low, and its rain, over the 30 years
    to the last one with a temperature.

    The temperatures are the means of the days there are, where each month of the year
    has ``MIN_MONTH_DAYS`` of both: a gap says little about how warm the missing day was.
    It says a lot about its rain. A record that reports rain mostly on the days it rained
    would show a dry season wetter than the wet one, so the rain is the mean of the
    core's monthly ``prcptot``, which a month has only with no more than three days
    missing, and each month of the year needs ``MIN_MONTH_YEARS`` of them. Without the
    temperatures there is no usual year; without the rain, ``rain`` is None."""
    days = data[["tasmax", "tasmin"]].to_dataframe().dropna(how="all")
    if days.empty:
        return None
    last = int(days.index.year.max())
    days = days[days.index.year > last - 30]
    by_month = days.groupby(days.index.month)
    if by_month.ngroups < 12 or by_month.count().min().min() < MIN_MONTH_DAYS:
        return None
    high, low = by_month["tasmax"].mean(), by_month["tasmin"].mean()

    rain = None
    if "prcptot" in monthly:
        totals = monthly["prcptot"].dropna()
        totals = totals[(totals.index.year > last - 30) & (totals.index.year <= last)]
        by_month = totals.groupby(totals.index.month)
        if by_month.ngroups == 12 and by_month.count().min() >= MIN_MONTH_YEARS:
            rain = by_month.mean()
    months = range(1, 13)
    return {
        "from": int(days.index.year.min()),
        "to": last,
        "high": [_number(high[m], 1) for m in months],
        "low": [_number(low[m], 1) for m in months],
        "rain": None if rain is None else [_number(rain[m], 0) for m in months],
    }


def summarise(results, station: dict) -> dict:
    """The summary of ``results`` (:class:`climpact.Results`); ``station`` says what it is:
    its ``id``, ``name``, ``country``, ``lat``, ``lon``, ``elevation`` and ``source``."""
    annual = results.annual
    downloaded = station.get("downloaded")
    this_year = int(downloaded[:4]) if downloaded else dt.date.today().year
    temperature = _temperature(annual, this_year)
    baseline = tuple(temperature["baseline"]) if temperature and temperature["baseline"] else None
    recent = temperature["recent"] if temperature else None
    data = results.station.data
    days = data[["tasmax", "tasmin", "pr"]].to_dataframe().dropna(how="all")
    # The last year that says something. A record can have days and no year with enough
    # of them for any index (NOAA's list gives a record's first and last year, not how
    # full it is): then it is the last year with a day, and the summary has no cards.
    valid_years = annual.dropna(how="all").index
    if temperature:
        last_year = temperature["last_year"]
    elif len(valid_years):
        last_year = int(valid_years[-1])
    else:
        last_year = int(days.index.year.max()) if len(days) else None
    return {
        "version": VERSION,
        **station,
        "first_year": int(days.index.year.min()) if len(days) else None,
        "last_year": int(days.index.year.max()) if len(days) else None,
        "days": int(len(days)),
        "temperature": temperature,
        "cards": _cards(annual, baseline, recent, last_year) if last_year else [],
        "records": _records(data),
        "months": _months(data, results.monthly),
        "index_count": int(np.sum(annual.notna().any())),
    }
