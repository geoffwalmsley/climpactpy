"""The public Python API: from a station's daily data to its indices and trends (#384).

    import climpact

    oxford = climpact.calculate("oxford.txt", latitude=51.77, longitude=-1.27)
    oxford.annual["txx"]        # the hottest day of each year, a pandas Series
    oxford.trends               # Sen's slope per decade of every annual index
    oxford.write("outputs")     # the files R's Climpact writes

    winters = climpact.calculate(
        "oxford.txt", latitude=51.77, params=climpact.IndexParams(season=climpact.Season(11, 3))
    )
    winters.seasonal["txx"]     # the hottest day of each November to March, by "1961/62"

:func:`calculate` takes a station file or a pandas DataFrame, and returns
:class:`Results`. The names in ``climpact.__all__`` are the public API: they keep working
from one minor version to the next, and a change to one is announced in the changelog.
Every other module is internal, and may change in any release.
"""

from __future__ import annotations

import datetime as dt
import warnings
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from functools import cached_property
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr

from climpact.config import IndexParams, QCParams, StationMetadata
from climpact.io.station import missing_code_warnings
from climpact.modules import IndexModule, ModuleSelection, option_values, resolve, run_pipeline
from climpact.station import StationRun, load_station

_YEARLY, _MONTHLY = "_ANN", "_MON"


@dataclass(frozen=True)
class Results:
    """The indices of one station.

    ``tables`` has every table as Climpact lays it out in its files, by the name of the
    file without the station: ``"indices/txx_ANN"``, ``"qc/outliers"``, ``"trend/trend"``.
    The other attributes give the same numbers in a form that is easier to work with. An
    index is named as in its file: ``txx``, ``rx3day``, ``12month_spi``, ``TX90-HWN``.
    """

    station: StationRun = field(repr=False)
    tables: dict[str, pd.DataFrame] = field(repr=False)

    @property
    def name(self) -> str:
        return self.station.metadata.name

    def __repr__(self) -> str:
        years = self.annual.index
        span = f", {years[0]} to {years[-1]}" if len(years) else ""
        return f"<climpact.Results {self.name!r}: {self.annual.shape[1]} annual indices{span}>"

    @cached_property
    def annual(self) -> pd.DataFrame:
        """The annual indices: a row per year, a column per index. A year without enough
        data is missing (NaN)."""
        frame = self._frame(_YEARLY)
        frame.index = pd.Index(frame.index.astype(int), name="year")
        return frame

    @cached_property
    def monthly(self) -> pd.DataFrame:
        """The monthly indices, SPI and SPEI: a row per month, dated its first day."""
        frame = self._frame(_MONTHLY)
        frame.index = pd.DatetimeIndex(pd.to_datetime(frame.index), name="month")
        return frame

    @cached_property
    def seasonal(self) -> pd.DataFrame:
        """The indices over the user-defined season (``IndexParams(season=Season(11, 3))``):
        a row per season, a column per index. A season is named by the year it starts in,
        with both years when it crosses the new year (``"2000/01"``). Empty without a
        season; Climpact for R has none."""
        season = self.station.params.season
        if season is None:
            return pd.DataFrame()
        return self._frame(f"_{season.code}").rename_axis("season")

    def _frame(self, suffix: str) -> pd.DataFrame:
        columns = {}
        for key, table in self.tables.items():
            folder, _, name = key.partition("/")
            if folder == "indices" and name.endswith(suffix):
                columns[name.removesuffix(suffix)] = _series(table)
        return pd.DataFrame(columns)

    @cached_property
    def trends(self) -> pd.DataFrame:
        """The trend of every annual index with enough years: a row per index.

        ``slope`` is Sen's slope **per decade**, ``lower`` and ``upper`` its 95% interval,
        and ``significant`` says whether the interval excludes zero, as in the web app.
        ``p_value`` is the Mann-Kendall test's, ``mean`` the mean of the years with a
        value, and ``years`` their number. The slopes are those of R's trend file, which
        gives them per year; with ``IndexParams.trend_method`` the slope, interval and p-value
        are those of the series without its autocorrelation. An index has no row with fewer
        than 10 years, or when more than 30% of its years are missing.
        """
        from climpact.trends import plot_trend

        rows = {}
        method = self.station.params.trend_method
        for index, values in self.annual.items():
            trend = plot_trend(values.to_numpy(), method)
            if not trend.valid:
                continue
            rows[index] = {
                "units": self._descriptions.get(index, ("", ""))[1],
                "slope": 10 * trend.slope,
                "lower": 10 * trend.lower,
                "upper": 10 * trend.upper,
                "p_value": trend.p_value,
                "significant": trend.lower > 0 or trend.upper < 0,
                "mean": float(values.mean()),
                "years": int(values.notna().sum()),
            }
        columns = ["units", "slope", "lower", "upper", "p_value", "significant", "mean", "years"]
        return pd.DataFrame.from_dict(rows, orient="index", columns=columns).rename_axis("index")

    @cached_property
    def _descriptions(self) -> dict[str, tuple[str, str]]:
        """Each index's definition and units."""
        from climpact.plots import index_plots

        out: dict[str, tuple[str, str]] = {}
        for _stage, plots in index_plots(self.tables, self.station.params):
            for plot in plots:
                name = plot.name.removesuffix(_YEARLY).removesuffix(_MONTHLY)
                out.setdefault(name, (plot.description, plot.units))
        return out

    def to_xarray(self, frequency: str = "annual") -> xr.Dataset:
        """The ``"annual"`` or ``"monthly"`` indices as a dataset: a variable per index, with
        its definition and units, by station and time. The station dimension has one station;
        join several with ``xarray.concat([...], dim="station")``."""
        if frequency not in ("annual", "monthly"):
            raise ValueError(f"frequency must be 'annual' or 'monthly', not {frequency!r}")
        data = (self.annual if frequency == "annual" else self.monthly).to_xarray()
        for name, (description, units) in self._descriptions.items():
            if name in data:
                data[name].attrs.update(long_name=description, units=units)
        metadata = self.station.metadata
        # A dimension from the start: how concat joins scalar coordinates is changing in
        # xarray, and could give every station the first one's latitude.
        return (
            data.expand_dims(station=[metadata.name])
            .assign_coords(
                latitude=("station", [metadata.latitude], {"units": "degrees_north"}),
                longitude=("station", [metadata.longitude], {"units": "degrees_east"}),
            )
            .assign_attrs(base_period=f"{metadata.base_start}-{metadata.base_end}")
        )

    def write(self, out_dir: str | Path, date: dt.date | None = None) -> dict[str, Path]:
        """Write the CSV files R's Climpact writes to ``<out_dir>/<name>/``, as ``climpact
        run`` does. Returns the path of each table written: an index without any value has
        no file."""
        from climpact.io.output_files import write_outputs

        metadata, params = self.station.metadata, self.station.params
        return write_outputs(self.tables, metadata, params, out_dir, date)


def _series(table: pd.DataFrame) -> pd.Series:
    """An index's values by year, by month ("1961-01") or by season ("1961/62")."""
    from climpact.products.trends import _value_column

    return pd.Series(np.asarray(_value_column(table)), index=pd.Index(table.iloc[:, 0]))


def calculate(
    data: str | Path | pd.DataFrame,
    *,
    latitude: float,
    longitude: float = 0.0,
    name: str | None = None,
    base_period: tuple[int, int] = (1971, 2000),
    params: IndexParams | None = None,
    qc: QCParams | None = None,
    modules: ModuleSelection | None = None,
    indices: Sequence[IndexModule] = (),
) -> Results:
    """Check a station's daily data and calculate its indices.

    ``data`` is the path of a station file, or a DataFrame with a row per day: the date as
    the index, as a ``date`` column or as ``year``, ``month`` and ``day`` columns, and any of
    precipitation in mm (``prcp``, ``pr``), maximum temperature in °C (``tmax``, ``tx``,
    ``tasmax``) and minimum temperature (``tmin``, ``tn``, ``tasmin``). Missing values are NaN
    or -99.9; a number other programs write for them, such as -999, is used as it is, with a
    warning. A variable without a column is one the station does not measure.

    ``latitude`` decides which months are summer and winter, and SPEI's evaporation; south
    is negative. ``name`` is by default the file's name, or ``"station"``. ``params`` changes
    the index settings and ``qc`` the quality checks' limits. ``modules`` chooses installed
    plugins, and ``indices`` adds index modules of your own (:class:`IndexModule`) without
    installing them.
    """
    if name is None:
        name = "station" if isinstance(data, pd.DataFrame) else Path(data).stem
    start, end = base_period
    if start > end:
        raise ValueError(f"the base period starts ({start}) after it ends ({end})")
    metadata = StationMetadata(name, latitude, longitude, start, end)
    run = load_station(data, metadata, params, qc)
    for warning in missing_code_warnings(run.qc_rows):
        warnings.warn(f"{name}: {warning}", stacklevel=2)
    chosen = resolve(modules)
    if indices:
        own = {("indices", m.name): option_values("indices", m, None) for m in indices}
        chosen = replace(
            chosen,
            indices=(*chosen.indices, *indices),
            options={**chosen.options, **{k: v for k, v in own.items() if v}},
        )
    return Results(run, run_pipeline(run, chosen).tables)
