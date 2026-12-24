"""Return levels: how heavy the 1-in-50-year day of rain is, and how hot the hottest day.

Climpact for R has none. This module (#416) fits a generalised extreme value (GEV)
distribution to the largest value of each year, which the indices already hold: TXx, Rx1day
and Rx5day.

**Method.** Maximum likelihood, the usual start for yearly maxima (Coles 2001, chapter 3),
with the 95% *profile likelihood* interval. The simpler interval, the estimate plus and
minus two standard errors, is even on both sides, and for long return periods that is badly
wrong: the data say much more about how small the level cannot be than about how large it
could be. R's extRemes gives the same fits, and the tests compare them
(``tests/test_extremes.py``).

**What is refused.** A level without its interval is never given. Nothing is fitted to fewer
than :data:`MIN_YEARS` values; no return period is longer than :data:`REACH` times the years
with a value; and when the fitted shape is at or below -0.5 the theory of the interval does
not hold, so there is no result.

**When there is a trend.** One level for the whole record assumes a climate that did not
change. A second fit lets the GEV's location move in a straight line over the years; when it
is a better one (a likelihood-ratio test, p < 0.05) the levels are given for the climate of
the *last year of the record* as well, with intervals of their own, and the result says so.
Both are given, because which one is right depends on the use.

**Not for design.** These numbers describe one station's record. They are not a substitute
for engineering design standards, which pool many stations, check the records and add margins.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from climpact.io.climpact_csv import read_climpact_csv
from climpact.io.output_files import software_credit

INDICES = {"txx": ("TXx", "degrees_C"), "rx1day": ("Rx1day", "mm"), "rx5day": ("Rx5day", "mm")}
PERIODS = (2, 5, 10, 20, 50, 100)
MIN_YEARS = 30
REACH = 2  # the longest return period, in times the years with a value
LEVEL = 0.95
TREND_P = 0.05
_LOWEST_SHAPE = -0.5
_CHI2 = 3.841458820694124  # the 95% point of chi-squared with 1 degree of freedom
_BAD = 1e10  # the negative log-likelihood of parameters the values rule out

DISCLAIMER = (
    "Return levels describe one station's record. They are not a substitute for "
    "engineering design standards."
)


class ReturnLevelError(ValueError):
    """Why a series has no return levels, in words for the user."""


@dataclass(frozen=True)
class Fit:
    """A GEV: ``location`` is that of the last year when ``trend`` (per year) is not zero.
    Shape as in Coles: positive for a heavy upper tail."""

    location: float
    scale: float
    shape: float
    trend: float
    nll: float  # negative log-likelihood

    def level(self, period: float) -> float:
        """The value exceeded once in ``period`` years on average, in the last year's
        climate when there is a trend."""
        return self.location + _offset(self.scale, self.shape, period)


@dataclass(frozen=True)
class ReturnLevel:
    period: int
    level: float
    lower: float
    upper: float


@dataclass(frozen=True)
class ReturnLevels:
    """The return levels of one series."""

    index: str  # "Rx1day"
    units: str
    first_year: int
    last_year: int
    years: int  # with a value
    fit: Fit
    levels: list[ReturnLevel]  # one climate for the whole record
    trend_p: float  # the likelihood-ratio test of a trend in the location
    trend_fit: Fit
    last: list[ReturnLevel] = field(default_factory=list)  # the last year's; [] without a trend
    too_long: list[int] = field(default_factory=list)  # the return periods refused
    no_interval: list[int] = field(default_factory=list)  # and those whose interval has no end

    @property
    def has_trend(self) -> bool:
        return self.trend_p < TREND_P


# ---- the distribution ----------------------------------------------------------------------


def _offset(scale: float, shape: float, period: float) -> float:
    """A return level less the location."""
    gumbel = -math.log1p(-1 / period)
    if abs(shape) < 1e-9:
        return -scale * math.log(gumbel)
    return scale * math.expm1(-shape * math.log(gumbel)) / shape


def _nll(y: np.ndarray, location, scale: float, shape: float) -> float:
    if shape <= -1:  # the likelihood grows without end as the upper limit nears a value
        return _BAD
    z = (y - location) / scale
    if abs(shape) < 1e-9:
        log_t = -z
    else:
        inside = shape * z
        if not np.all(inside > -1):
            return _BAD
        log_t = -np.log1p(inside) / shape
    with np.errstate(over="ignore"):
        total = len(y) * math.log(scale) + float(np.sum(np.exp(log_t) - (shape + 1) * log_t))
    return total if math.isfinite(total) else _BAD


def _minimise(f: Callable, start: Sequence[float]) -> tuple[np.ndarray, float]:
    """Nelder and Mead's simplex, started again where it ends until it stays: slow and
    sure, on a likelihood with an edge that gradients fall off."""
    from scipy.optimize import minimize

    x, best = np.asarray(start, dtype=float), math.inf
    options = {"xatol": 1e-9, "fatol": 1e-10, "maxiter": 4000, "maxfev": 4000}
    for _ in range(6):
        found = minimize(f, x, method="Nelder-Mead", options=options)
        done = best - found.fun < 1e-9
        x, best = found.x, float(found.fun)
        if done:
            break
    return x, best


def _start(y: np.ndarray) -> tuple[float, float, float]:
    """Hosking's estimate from L-moments: location, scale and shape (Coles' sign)."""
    n, x = len(y), np.sort(y)
    i = np.arange(n)
    b0, b1 = float(x.mean()), float(np.sum(i * x)) / (n * (n - 1))
    b2 = float(np.sum(i * (i - 1) * x)) / (n * (n - 1) * (n - 2))
    l2, l3 = 2 * b1 - b0, 6 * b2 - 6 * b1 + b0
    c = 2 / (3 + l3 / l2) - math.log(2) / math.log(3)
    k = 7.8590 * c + 2.9554 * c * c
    k = min(max(k, -0.4), 0.4)
    if abs(k) < 1e-6:
        scale = l2 / math.log(2)
        return b0 - 0.5772156649 * scale, scale, 0.0
    gamma = math.gamma(1 + k)
    scale = l2 * k / ((1 - 2**-k) * gamma)
    return b0 - scale * (1 - gamma) / k, scale, -k


def fit_gev(values: Sequence[float], years: Sequence[float] | None = None) -> Fit:
    """The GEV of yearly maxima by maximum likelihood; with ``years``, its location moves in
    a straight line and is given for the last of them."""
    y = np.asarray(values, dtype=float)
    location, scale, shape = _start(y)
    if years is None:
        (location, log_scale, shape), nll = _minimise(
            lambda p: _nll(y, p[0], math.exp(p[1]), p[2]), (location, math.log(scale), shape)
        )
        return Fit(float(location), math.exp(log_scale), float(shape), 0.0, nll)
    t = np.asarray(years, dtype=float)
    t = t - t.max()
    # From the straight line of least squares and what it leaves; and from no trend.
    slope, _intercept = np.polyfit(t, y, 1)
    left = y - slope * t
    starts = [(slope, *_start(left)), (0.0, location, scale, shape)]
    found = [
        _minimise(lambda p: _nll(y, p[0] + p[3] * t, math.exp(p[1]), p[2]), (m, math.log(s), k, b))
        for b, m, s, k in starts
    ]
    (location, log_scale, shape, trend), nll = min(found, key=lambda r: r[1])
    return Fit(float(location), math.exp(log_scale), float(shape), float(trend), nll)


def _interval(
    y: np.ndarray, fit: Fit, period: float, t: np.ndarray | None = None
) -> tuple[float, float]:
    """The 95% profile likelihood interval of the ``period``-year level: the levels whose
    best fit is not significantly worse than ``fit``."""
    from scipy.optimize import brentq

    at = fit.level(period)
    gumbel = -math.log1p(-1 / period)

    def lowest_scale(level: float, shape: float, trend: float) -> float:
        """The scale below which a value is outside the distribution's limits. The search is
        for how far the scale is above it: a simplex that meets the edge stops there, and
        the interval of a heavy tail came out much too narrow."""
        moved = y if t is None else y - trend * t
        return max(0.0, float(np.max(shape * (level - moved)))) * gumbel**shape

    trend = [] if t is None else [fit.trend]
    above = fit.scale - lowest_scale(at, fit.shape, fit.trend)
    best = [math.log(max(above, 1e-6 * fit.scale)), fit.shape, *trend]

    def side(way: int) -> float:
        near = best  # the best fit at the last level tried

        def excess(level: float) -> float:
            """Above zero outside the interval."""
            nonlocal near

            def f(p):
                shape, slope = p[1], 0.0 if t is None else p[2]
                if not -1 < shape < 5:
                    return _BAD
                scale = lowest_scale(level, shape, slope) + math.exp(min(p[0], 50))
                location = level - _offset(scale, shape, period)
                return _nll(y, location if t is None else location + slope * t, scale, shape)

            near, nll = min((_minimise(f, start) for start in (near, best)), key=lambda r: r[1])
            return 2 * (nll - fit.nll) - _CHI2

        step = max(abs(at - float(np.median(y))), fit.scale) / 10
        inner = at
        for _ in range(80):
            outer = inner + way * step
            if excess(outer) > 0:
                if excess(inner) > 0:
                    return math.nan
                return brentq(excess, *sorted((inner, outer)), xtol=1e-7 * max(1, abs(at)))
            inner, step = outer, step * 1.3
        return math.nan

    return side(-1), side(1)


# ---- return levels --------------------------------------------------------------------------


def return_levels(
    years: Sequence[int],
    values: Sequence[float],
    index: str = "",
    units: str = "",
    periods: Sequence[int] = PERIODS,
) -> ReturnLevels:
    """The return levels of the yearly maxima ``values``; missing ones are left out.

    Raises :class:`ReturnLevelError` when there are too few, or no trustworthy fit.
    """
    if any(p <= 1 for p in periods):
        raise ReturnLevelError("a return period is longer than 1 year")
    y, t = np.asarray(values, dtype=float), np.asarray(years, dtype=int)
    t, y = t[~np.isnan(y)], y[~np.isnan(y)]
    n = len(y)
    if n < MIN_YEARS:
        raise ReturnLevelError(f"{n} years have a value, and return levels need {MIN_YEARS}")
    if np.ptp(y) == 0:
        raise ReturnLevelError("every year has the same value")
    asked = sorted(set(periods))
    allowed = [p for p in asked if p <= REACH * n]
    if not allowed:
        raise ReturnLevelError(
            f"{n} years of values reach return periods of {REACH * n} years at most"
        )
    fit, moving = fit_gev(y), fit_gev(y, t)
    if fit.shape <= _LOWEST_SHAPE:
        raise ReturnLevelError(
            f"the fitted distribution (shape {fit.shape:.2f}) has no reliable interval"
        )
    since = (t - t.max()).astype(float)
    p = _chi2_tail(2 * (fit.nll - moving.nll))

    def levels(of: Fit, when: np.ndarray | None) -> list[ReturnLevel]:
        out = []
        for period in allowed:
            lower, upper = _interval(y, of, period, when)
            if math.isfinite(lower) and math.isfinite(upper):  # never one without
                out.append(ReturnLevel(period, of.level(period), lower, upper))
        return out

    whole = levels(fit, None)
    if not whole:
        raise ReturnLevelError("no return level has an interval with two ends")
    return ReturnLevels(
        index=index,
        units=units,
        first_year=int(t.min()),
        last_year=int(t.max()),
        years=n,
        fit=fit,
        levels=whole,
        trend_p=p,
        trend_fit=moving,
        last=levels(moving, since) if p < TREND_P and moving.shape > _LOWEST_SHAPE else [],
        too_long=[q for q in asked if q not in allowed],
        no_interval=[q for q in allowed if q not in [v.period for v in whole]],
    )


def _chi2_tail(x: float) -> float:
    """The probability of a chi-squared with 1 degree of freedom above ``x``."""
    return math.erfc(math.sqrt(max(x, 0.0) / 2))


# ---- a station already run --------------------------------------------------------------------


def station_return_levels(
    out_dir: str | Path, station: str, index: str, periods: Sequence[int] = PERIODS
) -> ReturnLevels:
    """The return levels of ``index`` (TXx, Rx1day or Rx5day, in any case) of a station
    already run, from ``<out_dir>/<station>/indices/``."""
    key = index.lower()
    if key not in INDICES:
        names = ", ".join(name for name, _units in INDICES.values())
        raise ReturnLevelError(f"no return levels for {index!r}: they are for {names}")
    path = Path(out_dir) / station / "indices" / f"{station}_{key}_ANN.csv"
    name, units = INDICES[key]
    if not path.is_file():
        raise ReturnLevelError(f"{station} has no {name}: {path} is not there")
    table = read_climpact_csv(path).data
    return return_levels(table["time"], table["val"], name, units, periods)


COLUMNS = (
    "index", "units", "climate", "return_period", "level", "lower_95", "upper_95", "first_year",
    "last_year", "years", "location", "scale", "shape", "location_trend", "trend_p",
)  # fmt: skip


def rows(result: ReturnLevels) -> list[tuple]:
    """The file's rows: the whole record's levels, then the last year's when there is a
    trend."""
    out = []
    for climate, fit, levels in (
        ("whole record", result.fit, result.levels),
        (str(result.last_year), result.trend_fit, result.last),
    ):
        for v in levels:
            out.append(
                (result.index, "°C" if result.units == "degrees_C" else result.units, climate,
                 v.period, *(f"{x:.2f}" for x in (v.level, v.lower, v.upper)), result.first_year,
                 result.last_year, result.years,
                 *(f"{x:.4f}" for x in (fit.location, fit.scale, fit.shape, fit.trend)),
                 f"{result.trend_p:.4f}")
            )  # fmt: skip
    return out


def summary(station: str, result: ReturnLevels) -> str:
    """The levels in words and a small table, for the command line."""
    units = "°C" if result.units == "degrees_C" else result.units
    lines = [
        f"{station}, {result.index} ({units}): {result.years} years with a value, "
        f"{result.first_year}-{result.last_year}"
    ]

    def table(levels: list[ReturnLevel]) -> None:
        for v in levels:
            within = f"95% interval {v.lower:.1f} to {v.upper:.1f}"
            lines.append(f"  1 in {v.period:>3} years  {v.level:7.1f}   {within}")

    table(result.levels)
    if result.has_trend:
        p = "p < 0.001" if result.trend_p < 0.0005 else f"p = {result.trend_p:.3f}"
        lines.append(
            f"  The yearly values have a trend ({p}), so one level for the "
            f"whole record\n  can mislead. "
            + (
                f"In the climate of {result.last_year}:"
                if result.last
                else f"The climate of {result.last_year} has no reliable interval."
            )
        )
        table(result.last)
    if result.too_long:
        periods = ", ".join(map(str, result.too_long))
        lines.append(
            f"  Not given: {periods} years. {result.years} years of values reach "
            f"{REACH * result.years} at most."
        )
    if result.no_interval:
        periods = ", ".join(map(str, result.no_interval))
        lines.append(f"  Not given: {periods} years, whose interval has no end.")
    return "\n".join(lines)


def output_file(out_dir: str | Path, station: str) -> Path:
    return Path(out_dir) / station / "extremes" / f"{station}_return_levels.csv"


def write_return_levels(out_dir: str | Path, station: str, results: Sequence[ReturnLevels]) -> Path:
    """Write ``<out_dir>/<station>/extremes/<station>_return_levels.csv``: two lines that
    say what it is, then a row for each level."""
    import csv

    path = output_file(out_dir, station)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        f.write(f"# {software_credit()}. GEV by maximum likelihood, 95% profile intervals.\n")
        f.write(f"# {DISCLAIMER}\n")
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(COLUMNS)
        for result in results:
            writer.writerows(rows(result))
    return path


__all__ = [
    "Fit",
    "ReturnLevel",
    "ReturnLevelError",
    "ReturnLevels",
    "fit_gev",
    "return_levels",
    "station_return_levels",
    "summary",
    "write_return_levels",
]
