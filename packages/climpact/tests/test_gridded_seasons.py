"""Indices over a user-defined season for gridded data (#409): a cell's values are the
station's (``climpact.products.seasons``, #406) for the same data, in every calendar; the
files, their time steps and their trends; and nothing else changes. R has no seasons, so
there is no parity reference."""

from __future__ import annotations

import tracemalloc
from dataclasses import replace

import netCDF4
import numpy as np
import pandas as pd
import pytest

from climpact.calendars import CalendarDays
from climpact.cli import main
from climpact.config import Season
from climpact.gridded import open_grid, write_grid_indices, write_grid_thresholds
from climpact.gridded.indices import (
    SEASON_FREQUENCY,
    WRAPPER_PARAMS,
    cell_indices,
    index_files,
)
from climpact.gridded.trends import TRENDS_FILE, season_series, write_grid_trends
from climpact.periods import in_season, season_years
from climpact.products.seasons import season_labels, season_tables
from climpact.products.trends import _value_column
from climpact.station import load_station
from climpact.trends import sen_trend
from tests.parity.catalogue import RUNS

from .test_gridded import write_grid
from .test_gridded_indices import _cells, _same

NDJFM = Season(11, 3)
JJA = Season(6, 8)
SEASONS = pytest.mark.parametrize("season", [NDJFM, JJA], ids=lambda s: s.code)


def with_season(season: Season):
    return replace(WRAPPER_PARAMS, season=season)


# --- which files -----------------------------------------------------------------------------


def test_a_season_adds_a_file_for_each_annual_index_but_gsl_and_the_heatwaves():
    without = index_files()
    files = index_files(with_season(NDJFM))
    assert files[: len(without)] == without  # R's files, in R's order, first
    added = files[len(without) :]
    assert len(added) == 49
    assert {f.freq for f in added} == {"NDJFM"} and all(f.season == NDJFM for f in added)
    annual = [f for f in without if f.freq == "ANN" and f.index not in ("gsl", "hw", "hwEHF")]
    assert [f.name for f in added] == [f.name for f in annual]
    assert not {"gsl", "hw", "hwEHF", "spi", "spei", "tx95t"} & {f.index for f in added}
    txx = next(f for f in added if f.name == "txx")
    assert txx.key == "txx_NDJFM" and txx.dated
    assert txx.definition == "Seasonal warmest daily TX (November to March)"
    assert txx.filename("x_day_m_e_r_1971-1980.nc") == "txx_NDJFM_m_e_r_1971-1980.nc"
    # A season file needs the variables its annual file needs.
    rain = index_files(with_season(NDJFM), ["pr"])
    assert {f.name for f in rain if f.season} == {
        f.name for f in index_files(variables=["pr"]) if f.freq == "ANN"
    }


# --- a cell is a station ---------------------------------------------------------------------


@SEASONS
def test_a_cell_has_the_stations_values(season):
    """Every index of the season, value for value in double precision, and the day of
    the year of the extremes: the acceptance check of #409."""
    dublin = RUNS["dublin"]
    params = with_season(season)
    run = load_station(dublin.input_path, dublin.metadata, params)
    tables = season_tables(run, season)
    time = pd.DatetimeIndex(run.data.time.values)
    cell = cell_indices(
        *(run.data[var].values[None] for var in ("tasmax", "tasmin", "pr")),
        time,
        np.array([dublin.metadata.latitude]),
        run.thresholds.base_start,
        run.thresholds.base_end,
        params,
        separate=(),
    )
    names = [key.removesuffix(f"_{season.code}") for key in cell if key.endswith(season.code)]
    assert set(names) == set(tables) and len(names) == 49
    for name in names:
        result = cell[f"{name}_{season.code}"]
        assert result.nan is None
        assert _same(result.values[0], _value_column(tables[name])), name
        assert np.isfinite(result.values).sum() > 30, name
        if "ymd" in tables[name]:  # the extremes: the day of the year they fell on
            day = pd.to_datetime(tables[name]["ymd"]).dt.day_of_year
            assert _same(result.day[0], day.to_numpy(dtype=float, na_value=np.nan)), name
        else:
            assert result.day is None
    # The other outputs are those of a run without a season.
    plain = cell_indices(
        *(run.data[var].values[None] for var in ("tasmax", "tasmin", "pr")),
        time,
        np.array([dublin.metadata.latitude]),
        run.thresholds.base_start,
        run.thresholds.base_end,
        separate=(),
    )
    assert set(cell) - set(plain) == {f"{name}_{season.code}" for name in names}
    for key, result in plain.items():
        assert _same(result.values, cell[key].values), key


@SEASONS
def test_cells_together_match_cells_alone(season):
    time, tx, tn, pr = _cells()
    tx[1, 400:420] = np.nan  # a cell with a gap, and one with no data at all
    tx[2], tn[2], pr[2] = np.nan, np.nan, np.nan
    lat = np.array([-10.0, 0.0, 45.0])
    together = cell_indices(tx, tn, pr, time, lat, 1972, 1975, with_season(season))
    keys = [key for key in together if key.endswith(f"_{season.code}")]
    assert len(keys) == 49
    for i in range(3):
        one = slice(i, i + 1)
        alone = cell_indices(
            tx[one], tn[one], pr[one], time, lat[one], 1972, 1975, with_season(season)
        )
        for key in keys:
            assert _same(together[key].values[one], alone[key].values), key
            day = together[key].day
            assert _same(None if day is None else day[one], alone[key].day), key
    assert all(np.isnan(together[key].values[2]).all() for key in keys)  # no data, no index


# --- calendars without leap years ------------------------------------------------------------


def _longest(flags: np.ndarray) -> int:
    best = run = 0
    for flag in flags:
        run = run + 1 if flag else 0
        best = max(best, run)
    return best


@pytest.mark.parametrize("calendar, days", [("noleap", 151), ("360_day", 150)])
def test_a_season_in_a_calendar_without_leap_years(calendar, days):
    """November to March of a ``noleap`` or ``360_day`` calendar, against each season's
    days taken one season at a time."""
    time = CalendarDays.whole_years(calendar, 1971, 1976)
    rng = np.random.default_rng(3)
    tx = (22 + rng.normal(0, 4, (2, time.size))).round(1)
    tn = (tx - 8 - np.abs(rng.normal(0, 2, tx.shape))).round(1)
    pr = np.maximum(rng.gamma(0.5, 8, tx.shape) - 1, 0).round(1)
    cell = cell_indices(
        tx, tn, pr, time, np.array([10.0, -10.0]), 1972, 1975, with_season(NDJFM), separate=()
    )
    inside = in_season(time, NDJFM)
    starts = season_years(time, NDJFM)
    years = list(range(1970, 1977))
    assert cell["txx_NDJFM"].values.shape == (2, len(years))
    for k, year in enumerate(years):
        of_season = inside & (starts == year)
        whole = of_season.sum() == days  # 1970/71 and 1976/77 are cut short by the data
        assert whole == (year not in (1970, 1976))
        for c in range(2):
            expected = {
                "txx": tx[c, of_season].max(),
                "tnn": tn[c, of_season].min(),
                "su": (tx[c, of_season] > 25).sum(),
                "r10mm": (pr[c, of_season] >= 10).sum(),
                "cdd": _longest(pr[c, of_season] < 1),
                "cwd": _longest(pr[c, of_season] >= 1),
            }
            for name, value in expected.items():
                got = cell[f"{name}_NDJFM"].values[c, k]
                assert (got == value) if whole else np.isnan(got), (name, year)
    # The day of the year of the extreme, in the calendar's own years.
    day = cell["txx_NDJFM"].day[0, 1]
    position = np.flatnonzero(inside & (starts == 1971))
    first = position[np.argmax(tx[0, position])]
    if calendar == "noleap":
        assert day == time.day_of_year[first]


# --- the files -------------------------------------------------------------------------------

INDICES = ("txx", "fd", "cdd", "tx90p", "rx5day", "gsl")


def _dates(nc, values):
    t = nc["time"]
    return netCDF4.num2date(values, t.units, getattr(t, "calendar", "standard"))


@pytest.mark.parametrize(
    "calendar, last_day",
    [("standard", 31), ("noleap", 31), ("360_day", 30)],
)
def test_season_files(tmp_path, calendar, last_day):
    path = write_grid(tmp_path / "g.nc", ny=2, nx=2, end="1976-12-31", calendar=calendar)
    inp = open_grid([path])
    plain = write_grid_indices(inp, tmp_path / "plain", 1972, 1975, indices=INDICES)
    paths = write_grid_indices(
        inp, tmp_path / "out", 1972, 1975, params=with_season(NDJFM), indices=INDICES
    )
    # The files of a run without a season, then the season's: none for gsl.
    assert [p.name for p in paths[: len(plain)]] == [p.name for p in plain]
    added = [p.name for p in paths[len(plain) :]]
    assert added == [
        f"{name}_NDJFM_climpact_historical_NA_1971-1976.nc"
        for name in ("txx", "tx90p", "fd", "rx5day", "cdd")
    ]
    for a, b in zip(plain, paths, strict=False):
        with netCDF4.Dataset(a) as one, netCDF4.Dataset(b) as two:
            for name in one.variables:
                assert np.ma.allequal(one[name][:], two[name][:]), (a.name, name)

    with inp.block_reader(None, 1) as reader:
        data = reader.load(next(iter(inp.blocks())))
    cells = cell_indices(
        *(data[var].reshape(4, -1) for var in ("tasmax", "tasmin", "pr")),
        inp.time,
        inp.cell_latitude().values.reshape(4),
        1972,
        1975,
        with_season(NDJFM),
        separate=(),
    )
    with netCDF4.Dataset(tmp_path / "out" / added[0]) as nc:
        assert nc.index_calculation_frequency == SEASON_FREQUENCY
        assert nc.season == "November to March" and nc.season_code == "NDJFM"
        assert list(nc.season_months) == [11, 12, 1, 2, 3]
        assert nc["txx"].definition == "Seasonal warmest daily TX (November to March)"
        # A step per season of the data's years, the two the data cut short included.
        bounds = _dates(nc, nc["time_bnds"][:])
        assert [(d.year, d.month, d.day) for d in bounds[:, 0]] == [
            (year, 11, 1) for year in range(1970, 1977)
        ]
        assert [(d.year, d.month, d.day) for d in bounds[:, 1]] == [
            (year + 1, 3, last_day) for year in range(1970, 1977)
        ]
        assert np.array_equal(nc["time"][:], nc["time_bnds"][:].mean(axis=1))
        for name, result in (("txx", "values"), ("day_of_txx", "day")):
            written = np.ma.filled(nc[name][:].astype(float), np.nan).reshape(7, 4).T
            expected = getattr(cells["txx_NDJFM"], result).astype(np.float32)
            assert _same(written, expected), name
        assert np.ma.count(nc["txx"][:, 0, 0]) == 5  # 1971/72 to 1975/76


def test_a_season_inside_one_year_has_a_step_per_year(tmp_path):
    path = write_grid(tmp_path / "g.nc", ny=1, nx=2, end="1976-12-31")
    paths = write_grid_indices(
        open_grid([path]), tmp_path / "out", 1972, 1975, params=with_season(JJA), indices=["su"]
    )
    with netCDF4.Dataset(paths[-1]) as nc:
        assert paths[-1].name.startswith("su_JJA_")
        bounds = _dates(nc, nc["time_bnds"][:])
        assert [(d.year, d.month, d.day) for d in bounds[:, 0]] == [
            (year, 6, 1) for year in range(1971, 1977)
        ]
        assert [(d.month, d.day) for d in bounds[:, 1]] == [(8, 31)] * 6
        assert np.ma.count(nc["su"][:, 0, 0]) == 6


def test_blocks_batches_and_threads_do_not_change_a_seasons_files(tmp_path):
    path = write_grid(tmp_path / "g.nc", ny=3, nx=2, end="1976-12-31")
    arguments = {"params": with_season(NDJFM), "indices": INDICES}
    write_grid_indices(open_grid([path]), tmp_path / "a", 1972, 1975, **arguments)
    write_grid_indices(
        open_grid([path], max_values=1 * 3 * 2192),
        tmp_path / "b",
        1972,
        1975,
        workers=3,
        cells_per_batch=1,
        **arguments,
    )
    names = sorted(p.name for p in (tmp_path / "a").glob("*_NDJFM_*.nc"))
    assert len(names) == 5
    for name in names:
        with (
            netCDF4.Dataset(tmp_path / "a" / name) as a,
            netCDF4.Dataset(tmp_path / "b" / name) as b,
        ):
            for variable in a.variables:
                one, two = a[variable][:], b[variable][:]
                assert np.array_equal(np.ma.getmaskarray(one), np.ma.getmaskarray(two)), name
                assert np.ma.allequal(one, two), (name, variable)


def test_a_season_with_a_thresholds_file(tmp_path):
    """Data outside the base period, with the thresholds of a thresholds file: the
    percentile indices of the season use them, as the annual ones do."""
    path = write_grid(tmp_path / "g.nc", ny=2, nx=2, end="1976-12-31")
    thresholds = write_grid_thresholds(open_grid([path]), tmp_path / "t.nc", 1972, 1975)
    future = write_grid(tmp_path / "f.nc", ny=2, nx=2, start="1977-01-01", end="1980-12-31")
    written = write_grid_indices(
        open_grid([future]),
        tmp_path / "out",
        1972,
        1975,
        params=with_season(NDJFM),
        thresholds_file=thresholds,
    )
    assert len(written) == 88 + 49
    for name in ("tx90p", "r95p", "wsdi"):
        with netCDF4.Dataset(next((tmp_path / "out").glob(f"{name}_NDJFM_*.nc"))) as nc:
            values = nc[name][:]
            assert values.shape == (5, 2, 2)
            assert np.ma.count(values) == 3 * 4  # 1977/78 to 1979/80, in every cell


def _traced_peak(path, out, max_values):
    inp = open_grid([path], max_values=max_values)
    tracemalloc.start()
    try:
        write_grid_indices(
            inp,
            out,
            1972,
            1974,
            cells_per_batch=2,
            params=with_season(NDJFM),
            indices=("fd", "txx", "rx5day", "cdd", "tx90p", "wsdi", "r95p"),
        )
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


def test_memory_is_bounded_by_the_block_with_a_season(tmp_path):
    """As without a season: what a run allocates depends on the block, not on the grid."""
    ntime = 1826
    max_values = 4 * 3 * ntime  # 4 cells per block
    small = write_grid(tmp_path / "small.nc", ny=2, nx=2, end="1975-12-31")  # one block
    large = write_grid(tmp_path / "large.nc", ny=6, nx=6, end="1975-12-31", seed=1)  # 9
    peak_small = _traced_peak(small, tmp_path / "s", max_values)
    peak_large = _traced_peak(large, tmp_path / "l", max_values)
    peak_one_block = _traced_peak(large, tmp_path / "o", 36 * 3 * ntime)
    assert peak_large < 1.5 * peak_small
    assert peak_large < peak_one_block / 2


# --- trends ----------------------------------------------------------------------------------


def _read(nc, name):
    return np.ma.filled(nc[name][:].astype(float), np.nan)


@pytest.mark.parametrize("season, steps", [(NDJFM, 15), (JJA, 14)], ids=["NDJFM", "JJA"])
def test_a_seasons_trends_are_the_station_trend_of_each_cell(tmp_path, season, steps):
    path = write_grid(tmp_path / "g.nc", ny=2, nx=2, end="1984-12-31")
    inp = open_grid([path])
    indices = ("txx", "fd", "cdd")
    paths = write_grid_indices(
        inp, tmp_path / "out", 1972, 1980, params=with_season(season), indices=indices
    )
    series = season_series(paths)
    assert [s.key for s in series] == [f"{name}_{season.code}" for name in ("txx", "fd", "cdd")]
    assert series[0].long_name.endswith(f"({season.description})")
    trends = write_grid_trends(paths, tmp_path / "out" / TRENDS_FILE, 1972, 1980)
    plain = write_grid_indices(inp, tmp_path / "plain", 1972, 1980, indices=indices)
    plain_trends = write_grid_trends(plain, tmp_path / "plain" / TRENDS_FILE, 1972, 1980)
    labels = season_labels(pd.date_range("1971-01-01", "1984-12-31"), season)
    assert len(labels) == steps
    with netCDF4.Dataset(trends) as nc, netCDF4.Dataset(plain_trends) as before:
        # The annual and monthly variables are those of a run without a season.
        for name in before.variables:
            assert np.ma.allequal(before[name][:], nc[name][:]), name
        assert set(nc.variables) - set(before.variables) == {
            "season",
            "season_bnds",
            "season_year",
            *(f"{s.key}_{suffix}" for s in series for suffix in SUFFIXES),
        }
        assert nc.dimensions["season"].size == steps and nc.dimensions["time"].size == 14
        years = [int(label[:4]) for label in labels]
        assert list(nc["season_year"][:]) == years
        assert nc["season"].season_code == season.code
        for s in series:
            with netCDF4.Dataset(s.path) as src:
                assert np.array_equal(nc["season"][:], src["time"][:])
                assert np.array_equal(nc["season_bnds"][:], src["time_bnds"][:])
                values = np.ma.filled(src[s.name][:].astype(float), np.nan)  # (season, y, x)
            for y in range(2):
                for x in range(2):
                    lower, slope, upper = (10 * v for v in sen_trend(values[:, y, x]))
                    for suffix, expected in (("lower", lower), ("slope", slope), ("upper", upper)):
                        assert _same(_read(nc, f"{s.key}_{suffix}")[y, x], expected), s.key
                    base = values[[1972 <= year <= 1980 for year in years], y, x]
                    assert _read(nc, f"{s.key}_base_mean")[y, x] == pytest.approx(np.nanmean(base))
            assert nc[f"{s.key}_grid_mean"].dimensions == ("season",)
            assert nc[f"{s.key}_slope"].index_file == s.path.name
        assert np.isfinite(_read(nc, f"txx_{season.code}_slope")).all()
        assert "user-defined season" in nc.trend_method
        assert "user-defined season" not in before.trend_method


SUFFIXES = ("slope", "lower", "upper", "base_mean", "grid_mean")


# --- the command line ------------------------------------------------------------------------


def test_command_line(tmp_path, capsys):
    path = write_grid(tmp_path / "g.nc", ny=1, nx=2, end="1984-12-31")
    out = tmp_path / "out"
    args = ["gridded-indices", str(path), "--out", str(out), "--base-start", "1972"]
    args += ["--base-end", "1980", "--indices", "txx", "gsl", "--trends"]
    assert main([*args, "--season", "nov", "mar"]) == 0
    assert "season November to March" in capsys.readouterr().out
    names = sorted(p.name for p in out.glob("*.nc"))
    assert names == [
        "gsl_ANN_climpact_historical_NA_1971-1984.nc",
        "trends.nc",
        "txx_ANN_climpact_historical_NA_1971-1984.nc",
        "txx_MON_climpact_historical_NA_1971-1984.nc",
        "txx_NDJFM_climpact_historical_NA_1971-1984.nc",
    ]
    with netCDF4.Dataset(out / TRENDS_FILE) as nc:
        assert "txx_NDJFM_slope" in nc.variables and "gsl_NDJFM_slope" not in nc.variables
    for season in (["jan", "dec"], ["foo", "3"]):
        with pytest.raises(SystemExit):
            main([*args, "--season", *season])
    assert "--season" in capsys.readouterr().err
