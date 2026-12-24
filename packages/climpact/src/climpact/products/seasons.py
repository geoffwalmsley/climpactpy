"""Indices over a user-defined season, such as November to March (#405, #406).

Climpact for R calculates each index by month and by year only; its users asked for
seasons of their own (ARCCSS-extremes/climpact#13). With ``IndexParams.season`` set, a
run also writes one file per index, ``indices/<name>_<code>`` (``txx_NDJFM``), and their
trends, ``trend/trend_<code>``. Every other file stays as it is, and a run without a
season writes none of these.

The rules (#405):

- **A season** is 2 to 11 whole months in a row (:class:`~climpact.config.Season`). It
  is named by the year it starts in, with both years when it crosses the new year:
  ``2000/01`` for November 2000 to March 2001, ``2000`` for June to August 2000.
- **Which indices**: the counts, the means and totals, the degree days, the extremes,
  the precipitation and temperature percentile indices, the spells and the custom
  index. Not GSL or the heatwaves, which have seasons of their own, nor SPI and SPEI,
  which have time scales, nor ``tx95t``, which is a threshold.
- **Values** are calculated from the season's days as the annual value is from the
  year's, by the same functions (:mod:`climpact.products.indices`). Percentile
  thresholds are those of the whole year: a day's threshold depends on its date, not on
  the season, and ``r95p`` uses the annual index's wet-day percentile. Rx{n}day's
  window may reach outside the season, as the monthly one reaches outside the month.
- **Spells** are cut at the season's ends, for every spell index. ``cdd`` and ``cwd``
  therefore differ from the annual ones, whose spells may cross the new year.
- **Missing data** (:func:`climpact.missing.valid_seasons`): no month with more than 3
  missing days, and in all no more than 15 × months ÷ 12, rounded. A season cut short
  by the start or the end of the record is missing.

The tables are laid out as the annual ones, with ``season`` in place of ``time`` as the
first column. climdex.pcic 1.2-0 has December to February, March to May, June to August
and September to November for eleven of these indices; ``tests/test_seasons.py``
compares them.
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np
import pandas as pd

from climpact.config import Season
from climpact.io.output_files import FileFormat, index_files, with_file_format
from climpact.outputs import derived, product
from climpact.periods import in_season, periods
from climpact.products.indices import (
    COUNTS,
    EXTREMES,
    OPERATORS,
    TEMPERATURE_PERCENTILES,
    _dates,
    count_values,
    custom_hits,
    days_op_threshold,
    degree_day_values,
    extreme_values,
    means_and_totals_values,
    percent_days_values,
    precipitation_percentile_values,
    running_sums,
    rx_days,
    rxnday_values,
    spell_duration_values,
    valid_values,
)
from climpact.products.tables import STANDARDISED, format_number, standardise
from climpact.products.trends import (
    COLUMNS,
    _value_column,
    prewhitened_fields,
    prewhitened_table,
)
from climpact.station import StationRun
from climpact.thresholds import InsufficientBaseData
from climpact.trends import sen_trend

SEASON = "season"  # the first column of a season's tables


def season_table(name: str, labels: list[str], values: np.ndarray) -> pd.DataFrame:
    """Index table of a season: ``season``, ``<name>``, standardised anomaly."""
    v = np.asarray(values, dtype=float)
    return pd.DataFrame(
        {SEASON: pd.Series(labels, dtype=object), name: v, STANDARDISED: standardise(v)}
    )


def season_dated_table(labels: list[str], values: np.ndarray, dates: np.ndarray) -> pd.DataFrame:
    """Index table of a season with the date of occurrence: ``season``, ``val``, ``ymd``."""
    v = np.asarray(values, dtype=float)
    ymd = pd.Series(pd.DatetimeIndex(dates).strftime("%Y-%m-%d"), dtype=object)
    ymd[np.isnan(v)] = None
    return pd.DataFrame({SEASON: pd.Series(labels, dtype=object), "val": v, "ymd": ymd})


def season_spell_values(
    pr: np.ndarray, time, season: Season, condition: str
) -> tuple[np.ndarray, np.ndarray]:
    """The longest spell of each season (cdd for ``"<"``, cwd for ``">="``), cut at the
    season's ends, along the last axis: ``(durations, ends)``, each ``(..., seasons)``,
    ``ends`` the position in ``time`` of the last day of the first longest spell (-1
    where there is none). ``time`` holds the season's days. A missing day is neither dry
    nor wet, so it ends a spell, as in the annual index."""
    flags = OPERATORS[condition](np.asarray(pr, dtype=float), 1.0)  # NaN compares False
    p = periods(time, season)
    day = np.arange(flags.shape[-1])
    # The length of the spell up to each day: the days since the last day outside it,
    # which is the last day without the condition or the day before the season started.
    last_without = np.maximum.accumulate(np.where(flags, -1, day), axis=-1)
    first_of_season = np.r_[True, p.codes[1:] != p.codes[:-1]]
    before_season = np.maximum.accumulate(np.where(first_of_season, day, 0)) - 1
    length = np.where(flags, day - np.maximum(last_without, before_season), 0).astype(float)
    durations = p.reduce(length, "max")
    # A spell reaches its length on its last day, so the first day with the season's
    # largest length ends the first longest spell.
    ends = np.where(durations > 0, p.first_extreme(length, "max"), -1)
    valid = valid_values(time, season, pr)
    return np.where(valid, durations, np.nan), np.where(valid, ends, -1)


def season_spell_table(
    labels: list[str], time: pd.DatetimeIndex, durations: np.ndarray, ends: np.ndarray
) -> pd.DataFrame:
    """``season``, ``start``, ``duration``, ``end``: the longest spell with its first
    and last days (none for a season with no spell)."""
    rows = []
    for label, duration, end in zip(labels, durations, ends, strict=True):
        start_date = end_date = None
        if end >= 0:
            end_date = time[end].strftime("%Y-%m-%d")
            start_date = time[end - int(duration) + 1].strftime("%Y-%m-%d")
        rows.append((label, start_date, duration, end_date))
    df = pd.DataFrame(rows, columns=[SEASON, "start", "duration", "end"])
    for column in (SEASON, "start", "end"):
        df[column] = df[column].astype(object)
    return df


def season_values(
    data: Mapping[str, np.ndarray],
    time,
    season: Season,
    params,
    shares: Mapping[str, np.ndarray] | None = None,
    precipitation: Mapping[float, np.ndarray] | None = None,
    out_of_base: Mapping[tuple[str, float], np.ndarray] | None = None,
    runsums: Mapping[int, np.ndarray] | None = None,
) -> dict[str, tuple[np.ndarray, np.ndarray | None]]:
    """Every index of ``season`` for one series or many (the cells of a grid block):
    ``{index name: (values, position)}``, both ``(..., seasons)``.

    ``data`` holds ``tasmax``, ``tasmin``, ``tas`` and ``pr``, ``(..., time)`` on the whole
    daily axis ``time``. What does not depend on the season is given for that axis too:
    ``shares``, the daily exceedances of the temperature percentiles
    (:func:`~climpact.products.indices.days_op_threshold_values`, by index name);
    ``precipitation``, the wet-day percentiles of the base period; ``out_of_base``, the
    daily temperature thresholds of the spell durations, by ``(variable, quantile)``; and
    ``runsums``, the running totals of Rx{n}day by number of days (calculated if not
    given). An index whose thresholds are not given is left out.

    ``position`` is the place in ``time`` of the day the value occurred on, for the
    extremes, and of the last day of the longest spell, for cdd and cwd (-1 where there
    is none); None for the other indices.
    """
    inside = in_season(time, season)
    days = time[inside]
    where = np.flatnonzero(inside)
    of_season = {var: np.asarray(x)[..., inside] for var, x in data.items()}
    out: dict[str, tuple[np.ndarray, np.ndarray | None]] = {}

    def on_axis(position: np.ndarray) -> np.ndarray:
        return np.where(position >= 0, where[np.maximum(position, 0)], -1)

    counts = dict(COUNTS)
    counts[f"r{format_number(params.rnnmm)}mm"] = ("pr", float(params.rnnmm), ">=")
    for name, (var, threshold, condition) in counts.items():
        out[name] = (count_values(of_season[var], threshold, condition, days, season), None)

    means = means_and_totals_values(
        of_season["tasmax"], of_season["tasmin"], of_season["tas"], of_season["pr"], days, season
    )
    for name, values in means.items():
        out[name] = (values, None)
    for name, values in degree_day_values(of_season["tas"], days, params, season).items():
        out[name] = (values, None)

    for name, (var, stat) in EXTREMES.items():
        values, position = extreme_values(of_season[var], days, season, stat)
        out[name] = (values, on_axis(position))
    for ndays in rx_days(params):
        # The running totals are those of the whole series, as for the monthly index.
        runsum = (runsums or {}).get(ndays)
        if runsum is None:
            runsum = running_sums(data["pr"], ndays)
        values, position = rxnday_values(of_season["pr"], days, ndays, season, runsum[..., inside])
        out[f"rx{ndays}day"] = (values, on_axis(position))

    for name, condition in (("cdd", "<"), ("cwd", ">=")):
        durations, ends = season_spell_values(of_season["pr"], days, season, condition)
        out[name] = (durations, on_axis(ends))

    if precipitation is not None:
        for name, values in precipitation_percentile_values(
            of_season["pr"], days, precipitation, season
        ).items():
            out[name] = (values, None)
    if shares is not None:
        for name, (var, _, _) in TEMPERATURE_PERCENTILES.items():
            valid = valid_values(days, season, of_season[var])
            daily = np.asarray(shares[name])[..., inside]
            out[name] = (percent_days_values(daily, days, season, valid), None)
    if out_of_base is not None:
        for name, values in spell_duration_values(
            of_season["tasmax"], of_season["tasmin"], days, out_of_base, params, season
        ).items():
            out[name] = (values, None)
    return out


def season_labels(time, season: Season) -> list[str]:
    """The names of the seasons of the daily axis ``time``: ``2000/01``, or ``2000``."""
    days = time[in_season(time, season)]
    return [season.year_label(int(year)) for year in periods(days, season).labels.year]


def season_tables(run: StationRun, season: Season) -> dict[str, pd.DataFrame]:
    """Every index of ``season`` for a station, ``{index name: table}`` (see the
    module)."""
    ds, params = run.data, run.params
    time = pd.DatetimeIndex(ds.time.values)
    inside = in_season(time, season)
    if not inside.any():
        return {}
    data = {var: ds[var].values for var in ("tasmax", "tasmin", "tas", "pr")}
    shares = precipitation = out_of_base = None
    try:
        thresholds = run.thresholds
    except InsufficientBaseData:
        pass
    else:
        shares = {
            name: days_op_threshold(run, var, q, condition).values
            for name, (var, q, condition) in TEMPERATURE_PERCENTILES.items()
        }
        precipitation = thresholds.precipitation
        out_of_base = {
            (v, q): thresholds.outbase(v, q)
            for v in ("tasmax", "tasmin")
            for q in (0.05, 0.1, 0.9, 0.95)
        }
    labels = season_labels(time, season)
    out: dict[str, pd.DataFrame] = {}
    results = season_values(data, time, season, params, shares, precipitation, out_of_base)
    for name, (values, position) in results.items():
        if position is None:
            out[name] = season_table(name, labels, values)
        elif name in ("cdd", "cwd"):
            out[name] = season_spell_table(labels, time, values, position)
        else:
            out[name] = season_dated_table(labels, values, _dates(time, position))

    if (spec := params.custom) is not None:
        days = time[inside]
        hits, mask_vars = custom_hits(ds, spec)
        counted = periods(days, season).count(hits.values[inside]).astype(float)
        valid = valid_values(days, season, *(m.values[inside] for m in mask_vars))
        out[spec.name] = season_table(spec.name, labels, np.where(valid, counted, np.nan))
    return out


def season_index_names(params) -> list[str]:
    """The indices a season can have, in the order of ``climate.indices.csv``: those
    with an annual file, apart from GSL, then the custom index."""
    names = [
        name
        for short, name, _, frequency, _ in index_files(params)
        if frequency == "annual" and short != "gsl"
    ]
    if params.custom is not None:
        names.append(params.custom.name)
    return list(dict.fromkeys(names))  # rx5day is listed twice when Rxdday's d is 5


@product
def season_indices(run: StationRun) -> dict[str, pd.DataFrame]:
    """``indices/<name>_<code>`` for every index of the run's season; nothing without
    one."""
    season = run.params.season
    if season is None:
        return {}
    tables = season_tables(run, season)
    return {
        f"indices/{name}_{season.code}": tables[name]
        for name in season_index_names(run.params)
        if name in tables
    }


@derived
def season_trends(run: StationRun, tables: Mapping[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """``trend/trend_<code>``: Sen's slope and its 95% bounds of each of the season's
    indices, laid out as the trend file, with the season's code as the frequency.

    As there, an index has a row when it has a value, and its bounds are ``NA`` with
    fewer than 10 values or less than 70% of the series. The trend is per year, a
    season having one value a year. With ``IndexParams.trend_method``,
    ``trend/trend_<code>_prewhitened`` has the same rows with the autocorrelation removed,
    laid out as ``trend/trend_prewhitened`` (:mod:`climpact.products.trends`).
    """
    season = run.params.season
    if season is None:
        return {}
    years = pd.DatetimeIndex(run.data.time.values).year
    method = run.params.trend_method
    rows, prewhitened = [], []
    for name in season_index_names(run.params):
        table = tables.get(f"indices/{name}_{season.code}")
        if table is None:
            continue
        values = _value_column(table)
        if np.isnan(values).all():
            continue
        labels = (name, season.code, int(years[0]), int(years[-1]))
        rows.append((*labels, *sen_trend(values)))
        if method is not None:
            prewhitened.append((*labels, *prewhitened_fields(values, method)))
    table = pd.DataFrame(rows, columns=list(COLUMNS))
    description = f"Linear trend statistics, {season.description}"
    file_format = FileFormat(description, sep=",", na="NA")
    out = {f"trend/trend_{season.code}": with_file_format(table, file_format)}
    if method is not None:
        out[f"trend/trend_{season.code}_prewhitened"] = prewhitened_table(
            prewhitened,
            f"Linear trend statistics of pre-whitened series (zyp, method {method}), "
            f"{season.description}",
        )
    return out
