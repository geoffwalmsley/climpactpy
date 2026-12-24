"""Trends that allow for autocorrelation (#410): the port of zyp 0.11-1's
``zyp.trend.vector`` (``climpact.trends``) against zyp itself, on the annual index series
of three reference stations and synthetic ones (``data/r_prewhitening.R``), and the file
it adds to a run (``products.trends.prewhitened_trend_file``). Climpact for R has no such
file, and its trend file does not change.
"""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from climpact.api import Results
from climpact.batch import BatchStation, run_batch, run_station
from climpact.cli import main
from climpact.config import TREND_METHODS, IndexParams, Season, StationMetadata
from climpact.io.climpact_csv import read_climpact_csv
from climpact.modules import run_pipeline
from climpact.plots import index_plots
from climpact.products.trends import COLUMNS, PREWHITENED_COLUMNS, _value_column
from climpact.station import load_station
from climpact.trends import (
    PREWHITENING_METHODS,
    lag1_autocorrelation,
    min_trend_data,
    prewhitened_trend,
    sen_trend,
    zyp_yuepilon,
    zyp_zhang,
)
from tests.parity.catalogue import RUNS
from tests.test_batch import write_station

DATA = Path(__file__).parent / "data"
SYDNEY = RUNS["sydney"]


def _parse(field: str) -> float:
    return math.nan if field == "NA" else float.fromhex(field)


def r_output() -> tuple[dict[str, np.ndarray], dict[tuple[str, str], list[float]]]:
    """The series R used and zyp's results: ``{name: y}`` and ``{(name, method): [lbound,
    trend, ubound, sig, autocor, nruns, tau, values used]}``."""
    series, results = {}, {}
    for line in (DATA / "r_prewhitening.txt").read_text().splitlines():
        kind, name, *fields = line.split()
        if kind == "y":
            series[name] = np.array([_parse(f) for f in fields])
        else:
            results[name, fields[0]] = [_parse(f) for f in fields[1:]]
    return series, results


SERIES, R = r_output()


def same(a: float, b: float) -> bool:
    return (math.isnan(a) and math.isnan(b)) or a == b


# --- zyp.trend.vector ------------------------------------------------------------------------


def test_the_reference_has_every_kind_of_series():
    assert len(SERIES) == 189 and len(R) == 2 * 189
    stations = {name.split("/")[0] for name in SERIES if "/" in name}
    assert stations == {"sydney", "dublin", "potsdam"}
    zhang = [r for (_, method), r in R.items() if method == "zhang"]
    assert sum(math.isnan(r[1]) for r in zhang) > 5  # series zyp gives no trend
    assert sum(r[5] > 1 for r in zhang) > 50  # pre-whitened, in several iterations
    assert sum(r[5] == 1 and not math.isnan(r[1]) for r in zhang) > 20  # left as they are
    assert any(np.isnan(y[0]) for y in SERIES.values())  # a series starting with a gap
    assert all(min_trend_data(y) for name, y in SERIES.items() if "/" in name)


@pytest.mark.parametrize("method", PREWHITENING_METHODS)
def test_each_series_has_zyps_result(method):
    """Bit for bit for the slope, its bounds and the autocorrelation; the iterations and
    the number of values; and the p-value to the 6 digits Kendall's single precision
    gives it."""
    function = {"zhang": zyp_zhang, "yuepilon": zyp_yuepilon}[method]
    for name, y in SERIES.items():
        lower, slope, upper, p_value, autocorrelation, runs, _, used = R[name, method]
        got = function(y)
        assert same(got.lower, lower), name
        assert same(got.slope, slope), name
        assert same(got.upper, upper), name
        if math.isnan(slope):
            assert not got.valid and math.isnan(got.p_value), name
            continue
        assert got.autocorrelation == autocorrelation, name
        assert (got.runs, got.used) == (runs, used), name
        assert got.p_value == pytest.approx(p_value, abs=1e-6), name


def test_lag_1_autocorrelation_by_hand():
    # Mean 3; the products of neighbours (-2)(-1), (-1)(0), (0)(1), (1)(2) sum to 4,
    # divided by 4 pairs + 1; the variance is 10 / 5.
    assert lag1_autocorrelation([1, 2, 3, 4, 5]) == pytest.approx((4 / 5) / 2)
    # A gap: mean of 1, 2, 4, 5 is 3; one pair on each side, (-2)(-1) + (1)(2) = 4 over
    # 2 pairs + 1; the variance is 10 / 4.
    assert lag1_autocorrelation([1, 2, math.nan, 4, 5]) == pytest.approx((4 / 3) / 2.5)
    assert math.isnan(lag1_autocorrelation([2, 2, 2, 2]))  # constant
    assert math.isnan(lag1_autocorrelation([1, math.nan, 2, math.nan, 3]))  # no neighbours
    assert math.isnan(lag1_autocorrelation([math.nan, math.nan]))


def test_a_series_without_autocorrelation_keeps_the_trend_files_trend():
    """Below 0.05, ``zhang`` leaves the series as it is: Sen's slope and its bounds."""
    y = SERIES["noise"]
    assert lag1_autocorrelation(y) < 0.05
    result = zyp_zhang(y)
    assert (result.lower, result.slope, result.upper) == sen_trend(y)
    assert result.runs == 1 and result.used == len(y)


def test_prewhitening_loses_the_first_value_and_the_value_after_each_gap():
    whole, gaps = SERIES["ar1"], SERIES["ar1gaps"]
    assert zyp_zhang(whole).used == len(whole) - 1 == 79
    # 9 values missing, in 6 gaps: 71 values, less the first and the one after each gap.
    assert int(np.isnan(gaps).sum()) == 9
    assert zyp_zhang(gaps).used == zyp_yuepilon(gaps).used == 71 - 1 - 6
    assert zyp_zhang(whole).autocorrelation > 0.3
    # Allowing for the autocorrelation widens the interval.
    lower, _, upper = sen_trend(whole)
    assert zyp_zhang(whole).upper - zyp_zhang(whole).lower > upper - lower


def test_no_trend_where_climpact_or_zyp_gives_none():
    assert not zyp_zhang(SERIES["flat"]).valid  # constant: no autocorrelation
    assert not zyp_zhang(SERIES["zeros"]).valid  # fewer than 3 values that are not zero
    assert not zyp_yuepilon(SERIES["zeros"]).valid
    short = np.r_[SERIES["ar1"][:9], [math.nan] * 3]  # 9 values: min_trend_data fails
    assert zyp_zhang(short).valid and not prewhitened_trend(short, "zhang").valid
    assert prewhitened_trend(SERIES["ar1"], "zhang") == zyp_zhang(SERIES["ar1"])
    assert prewhitened_trend(SERIES["ar1"], "yuepilon") == zyp_yuepilon(SERIES["ar1"])
    with pytest.raises(ValueError, match="unknown method"):
        prewhitened_trend(SERIES["ar1"], "hamed")


def test_one_method_is_offered():
    assert TREND_METHODS == ("zhang",)
    assert IndexParams().trend_method is None
    assert IndexParams(trend_method="zhang").trend_method == "zhang"
    with pytest.raises(ValueError, match="unknown trend method"):
        IndexParams(trend_method="yuepilon")


# --- the file --------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def sydney():
    return load_station(SYDNEY.input_path, SYDNEY.metadata, IndexParams())


@pytest.fixture(scope="module")
def tables(sydney):
    plain = run_pipeline(sydney).tables
    params = replace(sydney.params, trend_method="zhang")
    return plain, run_pipeline(replace(sydney, params=params)).tables


def test_the_method_adds_a_file_and_changes_none(tables):
    plain, with_method = tables
    assert set(with_method) - set(plain) == {"trend/trend_prewhitened"}
    for key, table in plain.items():
        pd.testing.assert_frame_equal(table, with_method[key], check_exact=True, obj=key)


def test_the_rows_are_the_trend_files_yearly_ones(tables):
    _, with_method = tables
    trend, table = with_method["trend/trend"], with_method["trend/trend_prewhitened"]
    assert (
        tuple(table.columns)
        == PREWHITENED_COLUMNS
        == (
            *COLUMNS,
            "P-value",
            "Pre-whitened",
            "Autocorrelation",
            "Values used",
            "Method",
        )
    )
    yearly = trend[~trend["Frequency"].isin(["monthly", "NA"])]
    assert len(yearly) < len(trend)
    labels = ["Index", "Frequency", "StartYear", "EndYear"]
    pd.testing.assert_frame_equal(
        table[labels].reset_index(drop=True), yearly[labels].reset_index(drop=True)
    )
    assert set(table["Method"]) == {"zhang"}
    assert table["Frequency"].value_counts()["annual"] == 51
    assert {"DJF", "MAM", "JJA", "SON", "FEB", "DEC"} <= set(table["Frequency"])


def test_each_row_is_the_trend_of_its_series(tables):
    _, with_method = tables
    table = with_method["trend/trend_prewhitened"].set_index(["Index", "Frequency"])
    for index, column in (("txx", "val"), ("su", "su"), ("prcptot", "prcptot")):
        values = with_method[f"indices/{index}_ANN"][column].to_numpy(dtype=float)
        expected = zyp_zhang(values)
        row = table.loc[index, "annual"]
        assert (row["Lower bound"], row["Slope"], row["Upper bound"]) == (
            expected.lower,
            expected.slope,
            expected.upper,
        )
        assert row["P-value"] == expected.p_value
        assert row["Autocorrelation"] == expected.autocorrelation
        assert row["Values used"] == expected.used
        present = int((~np.isnan(values)).sum())
        assert row["Pre-whitened"] == ("yes" if expected.used < present else "no")
    # Frost days are zero in every year at Sydney: R's trend file has a slope of 0, zyp
    # gives none for a series with fewer than 3 values that are not zero.
    missing = ["Slope", "P-value", "Pre-whitened", "Values used"]
    assert table.loc["fd", "annual"][missing].isna().all()


def test_a_series_left_as_it_is_has_the_trend_files_trend(tables):
    _, with_method = tables
    labels = ["Index", "Frequency"]
    both = with_method["trend/trend"].merge(
        with_method["trend/trend_prewhitened"], on=labels, suffixes=("", " pre-whitened")
    )
    whitened = both["Autocorrelation"].notna()
    assert 50 < whitened.sum() < len(both)
    kept = 0
    for _, row in both[whitened].iterrows():
        index, frequency = row["Index"], row["Frequency"]
        if frequency != "annual":
            continue
        table = with_method[f"indices/{index}_ANN"]
        column = next((c for c in ("val", "duration", "sl") if c in table), table.columns[1])
        present = int(table[column].notna().sum())
        if row["Values used"] == present:  # no value lost: not pre-whitened
            kept += 1
            assert row["Pre-whitened"] == "no" and row["Autocorrelation"] < 0.05
            for bound in ("Lower bound", "Slope", "Upper bound"):
                assert row[bound] == row[f"{bound} pre-whitened"], (index, bound)
        else:
            assert row["Values used"] < present and row["Pre-whitened"] == "yes"
    assert kept > 5


def test_the_plots_and_the_results_use_the_methods_trends(sydney, tables):
    """The yearly plots' trends are those of the file, and the monthly ones stay R's."""
    plain, with_method = tables
    params = replace(sydney.params, trend_method="zhang")
    before = {p.name: p for _, g in index_plots(plain, sydney.params) for p in g}
    after = {p.name: p for _, g in index_plots(with_method, params) for p in g}
    assert list(after) == list(before)
    file = with_method["trend/trend_prewhitened"].set_index(["Index", "Frequency"])
    whitened = 0
    for name, plot in after.items():
        trend, old = plot.trend, before[name].trend
        if trend is None or plot.step != "year":
            assert trend == old, name  # monthly series, tx95t and the days of occurrence
            continue
        if not trend.valid:
            assert not old.valid
            continue
        assert trend.method == "zhang"
        assert old.method is None
        index = name.removesuffix("_ANN")
        if (index, "annual") not in file.index:
            assert "-" in index, name  # the heatwaves, which the trend file leaves out
        elif np.isnan(file.loc[(index, "annual"), "Slope"]):
            # zyp gives a constant series no trend: it keeps its own, which is never significant.
            assert (trend.slope, trend.lower) == (0, 0) and trend.used == trend.values
        else:
            row = file.loc[(index, "annual")]
            assert (trend.lower, trend.slope, trend.upper, trend.p_value, trend.used) == tuple(
                row[["Lower bound", "Slope", "Upper bound", "P-value", "Values used"]]
            )
            assert trend.prewhitened == (row["Pre-whitened"] == "yes")
        if trend.prewhitened:
            whitened += 1
            middle = np.nanmedian(plot.values - trend.slope * np.arange(len(plot.values)))
            assert trend.intercept == pytest.approx(middle)
    assert whitened > 20
    results = Results(replace(sydney, params=params), with_method).trends
    assert results.loc["txx", "slope"] == 10 * after["txx_ANN"].trend.slope


def test_the_report_names_the_method(tables):
    from climpact.report import _indices, _trend_rows

    _, with_method = tables
    params = IndexParams(trend_method="zhang")
    index = next(ix for ix in _indices(with_method, params)[0] if ix.key == "txx")
    file = with_method["trend/trend_prewhitened"].set_index(["Index", "Frequency"])
    rows = {
        r.label.split(" ")[0]: r
        for r in _trend_rows(
            index, with_method["trend/trend"], with_method["trend/trend_prewhitened"]
        )
    }
    assert rows["DJF"].slope == file.loc[("txx", "DJF"), "Slope"]
    assert rows["DJF"].p_value == file.loc[("txx", "DJF"), "P-value"]


def test_a_season_has_a_file_too(sydney):
    params = replace(sydney.params, trend_method="zhang", season=Season(11, 3))
    tables = run_pipeline(replace(sydney, params=params)).tables
    plain, table = tables["trend/trend_NDJFM"], tables["trend/trend_NDJFM_prewhitened"]
    assert tuple(table.columns) == PREWHITENED_COLUMNS
    assert list(table["Index"]) == list(plain["Index"])
    assert set(table["Frequency"]) == {"NDJFM"}
    row = table.set_index("Index").loc["txx"]
    values = tables["indices/txx_NDJFM"]
    expected = zyp_zhang(_value_column(values))
    assert (row["Slope"], row["P-value"]) == (expected.slope, expected.p_value)


def test_no_method_no_file(tables):
    plain, _ = tables
    assert "trend/trend_prewhitened" not in plain


@pytest.fixture(scope="module")
def station_file(tmp_path_factory):
    path = tmp_path_factory.mktemp("prewhitening") / "sydney.txt"
    path.write_text(Path(SYDNEY.input_path).read_text())
    return path


def test_the_file_is_written_as_the_trend_file(station_file, tmp_path):
    metadata = StationMetadata("sydney", -33.86, 151.21, 1971, 2000)
    run_station(station_file, metadata, IndexParams(trend_method="zhang"), tmp_path)
    path = tmp_path / "sydney" / "trend" / "sydney_trend_prewhitened.csv"
    text = path.read_text().splitlines()
    assert text[0] == (
        '"Description: ","Linear trend statistics of pre-whitened series (zyp, method zhang)"'
    )
    assert text[7] == ",".join(PREWHITENED_COLUMNS)
    assert text[8] == "fd,annual,1936,2015,NA,NA,NA,NA,NA,NA,NA,zhang"
    table = read_climpact_csv(path).data
    row = table[(table["Index"] == "txx") & (table["Frequency"] == "annual")].iloc[0]
    assert row["Values used"] == 79 and 0 < row["P-value"] < 1
    assert (tmp_path / "sydney" / "trend" / "sydney_trend.csv").exists()


def test_the_run_command(station_file, tmp_path, capsys):
    args = ["run", str(station_file), "--out", str(tmp_path), "--name", "s", "--lat", "-33.86"]
    assert main([*args, "--trend-method", "zhang"]) == 0
    assert (tmp_path / "s" / "trend" / "s_trend_prewhitened.csv").exists()
    with pytest.raises(SystemExit):
        main([*args, "--trend-method", "yuepilon"])
    assert "--trend-method" in capsys.readouterr().err


def test_a_batch(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    write_station(data / "a.txt")
    stations = [BatchStation("a.txt", -10.0, 20.0, IndexParams(custom=None), 2)]
    years = {"base_start": 2000, "base_end": 2001, "workers": 1}
    results = run_batch(stations, data, tmp_path / "out", trend_method="zhang", **years)
    assert all(r.ok for r in results)
    assert (tmp_path / "out" / "a" / "trend" / "a_trend_prewhitened.csv").is_file()
    plain = run_batch(stations, data, tmp_path / "plain", **years)
    assert results[0].written == plain[0].written + 1
    assert not list((tmp_path / "plain").rglob("*_prewhitened.csv"))
