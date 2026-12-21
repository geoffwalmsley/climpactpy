"""Read station data in the Climpact / RClimDex text format.

The format has six whitespace- or comma-separated columns::

    year  month  day  prcp  tmax  tmin

with ``-99.9`` (or ``NA``) marking missing values and an optional header row. The behaviour
follows the R code path used by Climpact v3.4.3:

- ``read_user_file``: commas are treated as separators, a header row is skipped when
  the first field is not an integer, and values equal to ``-99.9`` become missing.
  ``read.table``'s default ``na.strings = "NA"`` makes the field ``NA`` (exactly; ``na``
  is an error) missing in any column, and ``NaN`` (any case) is read as a missing number
  too. ``Inf`` is read as a number, as in R. An ``NA`` date is not a valid date.
- ``create_user_data_ts``: rows whose year/month/day is not a valid date are dropped.
- ``qualityControlCheck``: the rows are merged onto the daily dates from the date of the
  **first row** to the date of the **last row** of the file (:func:`merged_rows`). Rows
  outside that range are dropped (only possible when the file is not in date order),
  days without a row are added as missing, and a date that appears more than once keeps
  every row, in file order. The QC checks run on these rows.
- ``climdexInput.raw``: the merged series is placed on a daily axis running from 1 January
  of the first year to 31 December of the last year; days without data are missing. If a
  date appears more than once, the last row wins.
- ``tavg`` (``tas``) is ``(tmax + tmin) / 2``.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr

from climpact.config import StationMetadata

MISSING_VALUE = -99.9
COLUMNS = ["year", "month", "day", "prcp", "tmax", "tmin"]

_INTEGER = re.compile(r"^[+-]?\d+$")
NA_STRING = "NA"  # R read.table's default na.strings


def read_station_rows(path: str | Path) -> pd.DataFrame:
    """Read a station text file as R's ``read_user_file`` does: every row, in file order.

    Returns the six columns ``year``, ``month``, ``day``, ``prcp``, ``tmax``, ``tmin`` as
    floats, with ``-99.9`` in the last three as NaN, and ``NA`` in any column as NaN.
    Invalid dates are kept.
    """
    lines = [line.replace(",", "\t") for line in Path(path).read_text().splitlines()]
    lines = [line for line in lines if line.strip()]
    if lines and not _INTEGER.match(lines[0].split()[0]):
        lines = lines[1:]

    rows = [["nan" if f == NA_STRING else f for f in line.split()] for line in lines]
    for number, row in enumerate(rows, start=1):
        if len(row) != len(COLUMNS):
            raise ValueError(f"{path}: data row {number} has {len(row)} fields, expected 6")

    df = pd.DataFrame(np.array(rows, dtype=float).reshape(-1, len(COLUMNS)), columns=COLUMNS)
    for column in ("prcp", "tmax", "tmin"):
        df.loc[df[column] == MISSING_VALUE, column] = np.nan
    return df


def read_station_file(path: str | Path) -> pd.DataFrame:
    """Read a station text file into a DataFrame with a ``date`` column.

    Returns columns ``date``, ``prcp``, ``tmax``, ``tmin`` (floats, NaN for missing),
    in file order, with invalid dates removed.
    """
    df = read_station_rows(path)
    dates = pd.to_datetime(
        {"year": df["year"], "month": df["month"], "day": df["day"]}, errors="coerce"
    )
    df = df.assign(date=dates).dropna(subset=["date"])
    return df[["date", "prcp", "tmax", "tmin"]].reset_index(drop=True)


# The names of each variable's column in a DataFrame, in lower case (#384).
_NAMES = {
    "prcp": ("prcp", "pr", "prec", "precip", "precipitation", "rain"),
    "tmax": ("tmax", "tx", "tasmax"),
    "tmin": ("tmin", "tn", "tasmin"),
}
_DATES = ("date", "time")
_KELVIN = 150  # no daily mean on Earth reaches it in °C, and none in K is below it


def station_frame(data: pd.DataFrame) -> pd.DataFrame:
    """A user's DataFrame of daily data as :func:`read_station_file` returns a file: ``date``,
    ``prcp``, ``tmax``, ``tmin``, in the order given, with invalid dates removed.

    The date is the index, a ``date`` or ``time`` column, or ``year``, ``month`` and ``day``
    columns; the variables go by the names in ``_NAMES``, in any case. A variable without a
    column is missing throughout. Raises ``ValueError`` for what cannot be daily data in mm
    and °C: no variable, two columns of one, several times in a day, temperatures in kelvin.
    """
    names = {str(c).strip().lower(): c for c in reversed(data.columns)}
    dates = _frame_dates(data, names)
    out = {"date": dates}
    for variable, known in _NAMES.items():
        found = [names[n] for n in known if n in names]
        if len(found) > 1:
            raise ValueError(
                f"the data have both {found[0]!r} and {found[1]!r}: keep one column of {variable}"
            )
        if not found:
            out[variable] = np.full(len(data), np.nan)
            continue
        try:
            values = pd.to_numeric(data[found[0]]).to_numpy(dtype=float, na_value=np.nan).copy()
        except (ValueError, TypeError) as exc:
            raise ValueError(
                f"column {found[0]!r} has a value that is not a number: {exc}"
            ) from None
        values[values == MISSING_VALUE] = np.nan
        out[variable] = values
    if not any(n in names for known in _NAMES.values() for n in known):
        raise ValueError(
            "the data have no column of precipitation (prcp, pr) or temperature (tmax, tx, "
            f"tasmax, tmin, tn, tasmin); the columns are {', '.join(map(str, data.columns))}"
        )
    df = pd.DataFrame(out)
    for variable in ("tmax", "tmin"):
        if df[variable].median() > _KELVIN:
            raise ValueError(f"{variable} looks like kelvin: subtract 273.15 to give °C")
    df = df.dropna(subset=["date"])
    days = df["date"].dt.normalize()
    if (df["date"] != days).any():
        if days.duplicated().any():
            raise ValueError(
                "the data have several times in one day: give one row per day (for example "
                "data.resample('D') with the maximum, minimum or sum)"
            )
        df["date"] = days
    return df.reset_index(drop=True)


def _frame_dates(data: pd.DataFrame, names: dict) -> pd.DatetimeIndex:
    if all(n in names for n in ("year", "month", "day")):
        parts = {n: pd.to_numeric(data[names[n]]).to_numpy() for n in ("year", "month", "day")}
        return pd.DatetimeIndex(pd.to_datetime(pd.DataFrame(parts), errors="coerce"))
    column = next((names[n] for n in _DATES if n in names), None)
    dates = data.index if column is None else data[column]
    if isinstance(dates.dtype, pd.PeriodDtype):
        dates = pd.PeriodIndex(dates).to_timestamp()
    if pd.api.types.is_numeric_dtype(dates.dtype):
        raise ValueError(
            "the data have no dates: give a date index, a 'date' column, or 'year', 'month' "
            "and 'day' columns"
        )
    if not isinstance(dates.dtype, pd.DatetimeTZDtype) and dates.dtype.kind != "M":
        try:
            dates = pd.to_datetime(dates, format="ISO8601")
        except (ValueError, TypeError) as exc:
            raise ValueError(f"the dates must be ISO 8601, such as 1961-01-31: {exc}") from None
    return pd.DatetimeIndex(dates).tz_localize(None)


VARIABLES = ("prcp", "tmax", "tmin")


def recorded(df: pd.DataFrame) -> tuple[str, ...]:
    """The variables a station measures: those with a value in its file. Many stations
    measure only rain. All three when the file has no value at all."""
    return tuple(v for v in VARIABLES if df[v].notna().any()) or VARIABLES


def merged_rows(df: pd.DataFrame) -> pd.DataFrame:
    """The rows R's ``qualityControlCheck`` makes from the file (``merge(dffull,
    user_data, by = "dates", all.x = TRUE)``).

    Every date from the first row's date to the last row's date, in date order. A date
    missing from the file gets one row of missing values; a duplicated date keeps all
    its rows, in file order. Rows dated before the first row or after the last row are
    dropped. Returns the columns of :func:`read_station_file`.
    """
    if df.empty:
        raise ValueError("station file contains no valid dates")
    first, last = df["date"].iloc[0], df["date"].iloc[-1]
    if last < first:
        # R's seq(first.date, last.date, "day") fails ("wrong sign in 'by' argument").
        raise ValueError(
            f"the last row of the station file ({last.date()}) is dated before the first "
            f"({first.date()})"
        )
    rows = df[(df["date"] >= first) & (df["date"] <= last)]
    days = pd.date_range(first, last, freq="D")
    absent = days[~days.isin(rows["date"])]
    filler = pd.DataFrame({"date": absent}).reindex(columns=rows.columns)
    merged = pd.concat([rows, filler], ignore_index=True) if len(absent) else rows
    return merged.sort_values("date", kind="stable").reset_index(drop=True)


def station_dataset(df: pd.DataFrame, metadata: StationMetadata) -> xr.Dataset:
    """Place station data on a full-year daily time axis as an xarray Dataset.

    ``df`` is the file's rows (:func:`read_station_file`); they are first merged as R
    does (:func:`merged_rows`). Variables use CF-style names: ``pr`` (mm/d), ``tasmax``,
    ``tasmin`` and ``tas`` (degC), where ``tas = (tasmax + tasmin) / 2``.
    """
    df = merged_rows(df)
    first = df["date"].min().year
    last = df["date"].max().year
    time = pd.date_range(f"{first}-01-01", f"{last}-12-31", freq="D")

    deduplicated = df.drop_duplicates(subset="date", keep="last").set_index("date")
    filled = deduplicated.reindex(time)

    pr = filled["prcp"].to_numpy()
    tasmax = filled["tmax"].to_numpy()
    tasmin = filled["tmin"].to_numpy()
    tas = (tasmax + tasmin) / 2

    def var(values, units, standard_name):
        return xr.DataArray(
            values, dims="time", attrs={"units": units, "standard_name": standard_name}
        )

    return xr.Dataset(
        {
            "pr": var(pr, "mm/d", "precipitation_flux"),
            "tasmax": var(tasmax, "degC", "air_temperature"),
            "tasmin": var(tasmin, "degC", "air_temperature"),
            "tas": var(tas, "degC", "air_temperature"),
        },
        coords={"time": time},
        attrs={
            "station_name": metadata.name,
            "latitude": metadata.latitude,
            "longitude": metadata.longitude,
            "base_period": f"{metadata.base_start}-{metadata.base_end}",
            # First and last dates of the merged series (before padding to whole years); climdex
            # uses them to decide whether the base period has enough data.
            "first_date": str(df["date"].min().date()),
            "last_date": str(df["date"].max().date()),
        },
    )
