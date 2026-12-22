"""RClimDex 2.0's results against ours, on 14 stations (#381; reference/run_rclimdex.sh).

RClimDex is not Climpact, so this is not part of the parity suite. It fixes what the guide
"Coming from RClimDex or Climpact for R" says: which indices are the same, to the decimals
RClimDex writes, and how the others differ.
"""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import climpact

REFERENCE = Path(__file__).parents[3] / "reference"
OUTPUT = REFERENCE / "rclimdex" / "output"
STATIONS = pd.read_csv(REFERENCE / "stations.csv").set_index("run")
RUNS = sorted(p.name for p in OUTPUT.iterdir() if p.is_dir())

# RClimDex's file -> our index, and the decimals RClimDex rounds to.
SAME = {
    "FD": "fd", "SU": "su", "ID": "id", "TR": "tr", "GSL": "gsl",
    "TXX": "txx", "TXN": "txn", "TNX": "tnx", "TNN": "tnn", "DTR": "dtr",
    "WSDI": "wsdi", "CSDI": "csdi", "RX1DAY": "rx1day", "SDII": "sdii",
    "R10MM": "r10mm", "R20MM": "r20mm", "R30MM": "r30mm", "CDD": "cdd", "CWD": "cwd",
    "R95P": "r95p", "R99P": "r99p", "PRCPTOT": "prcptot", "TMAXMEAN": "txm", "TMINMEAN": "tnm",
    "FD2": "tnlt2",
}  # fmt: skip
DAYS = {"TX10P": "tasmax", "TX90P": "tasmax", "TN10P": "tasmin", "TN90P": "tasmin"}
DECIMALS = {"DTR": 2, "TMAXMEAN": 2, "TMINMEAN": 2, "SDII": 1, "R95P": 1, "R99P": 1, "PRCPTOT": 1}


@pytest.fixture(
    scope="module",
    params=[pytest.param(r, marks=pytest.mark.xdist_group(f"rclimdex-{r}")) for r in RUNS],
)
def run(request):
    name = request.param
    station = STATIONS.loc[name]
    # RClimDex leaves out years at the ends of the base period without any data; Nairobi has
    # none from 1998 to 2000. Climpact uses the period as given.
    base = (1971, 1997) if name == "nairobi" else (1971, 2000)
    results = climpact.calculate(
        REFERENCE / "input" / f"{station['name']}_{station.start}-{station.end}.txt",
        latitude=station.lat,
        longitude=station.lon,
        base_period=base,
        params=climpact.IndexParams(custom=climpact.CustomIndex("TX", ">", 30)),
    )
    return name, results


def theirs(run: str, index: str) -> pd.DataFrame:
    return pd.read_csv(OUTPUT / run / f"{run}_{index}.csv", index_col="year")


def assert_same(a, b, decimals: int, what: str) -> None:
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    np.testing.assert_array_equal(np.isnan(a), np.isnan(b), err_msg=what)
    np.testing.assert_allclose(a, b, rtol=0, atol=0.5 * 10**-decimals + 1e-9, err_msg=what)


def test_there_are_fourteen_stations():
    assert len(RUNS) == 14


def test_most_indices_are_the_same(run):
    name, results = run
    for index, ours in SAME.items():
        table = theirs(name, index)
        assert (table.index == results.annual.index).all()
        decimals = DECIMALS.get(index, 6)
        assert_same(table.iloc[:, -1], results.annual[ours], decimals, index)
        if table.shape[1] == 13:
            months = table.iloc[:, :12].to_numpy().ravel()
            assert_same(months, results.monthly[ours], decimals, f"{index}, monthly")


def test_su30_is_the_custom_index_above_30_not_txge30(run):
    name, results = run
    assert_same(theirs(name, "SU30")["su30"], results.annual["TXgt30"], 6, "SU30")


def test_percentile_days_are_days_not_percent(run):
    """RClimDex 2.0 writes TX10p, TX90p, TN10p and TN90p as days, though its manual says
    percent: the same numbers once divided by the days with data."""
    name, results = run
    for index, variable in DAYS.items():
        table = theirs(name, index)
        recorded = results.station.data[variable].to_series().notna()
        year, month = recorded.index.year, recorded.index.month
        days = recorded.groupby(year).sum()
        ours = results.annual[index.lower()] * days / 100
        assert_same(table["annual"], ours, 2, index)
        months = table.iloc[:, :12].to_numpy().ravel()
        days = recorded.groupby([year, month]).sum().to_numpy()
        assert_same(months, results.monthly[index.lower()] * days / 100, 2, f"{index}, monthly")


def test_rx5day_is_dated_by_its_last_day(run):
    """RClimDex counts five days of rain in the month and year of the last day; Climpact, in
    those of the middle one."""
    name, results = run
    table = theirs(name, "RX5DAY")
    ours = results.monthly["rx5day"]
    rain = results.station.data["pr"].to_series().fillna(0)
    total = rain.rolling(5, min_periods=1).sum()
    by_last_day = total.groupby([total.index.year, total.index.month]).max().to_numpy()
    by_last_day = np.where(ours.isna(), np.nan, by_last_day)
    assert_same(table.iloc[:, :12].to_numpy().ravel(), by_last_day, 4, "RX5day")


def test_rx5day_seldom_differs_for_the_year():
    """The guide's numbers: 10 annual values in 860, and 1 monthly value in 6."""
    annual = monthly = years = months = 0
    for name in RUNS:
        station = STATIONS.loc[name]
        folder = f"{station['name']}_{station.start}-{station.end}"
        ours = [
            pd.read_csv(
                REFERENCE / "output" / name / folder / "indices" / f"{folder}_rx5day_{kind}.csv",
                skiprows=7,
                skipinitialspace=True,
                na_values=-99.9,
            )
            .iloc[:, 1]
            .to_numpy()
            for kind in ("ANN", "MON")
        ]
        table = theirs(name, "RX5DAY").to_numpy()
        annual += int((np.abs(table[:, 12] - ours[0]) > 1e-3).sum())
        monthly += int((np.abs(table[:, :12].ravel() - ours[1]) > 1e-3).sum())
        years += len(ours[0])
        months += int(np.isfinite(ours[1]).sum())
    assert (annual, years) == (10, 860)
    assert (monthly, months) == (1649, 9466)


def test_its_checked_file_reads_as_a_station_file(tmp_path):
    """RClimDex's ``.indcal.csv``: a header, commas, and NA for a missing value."""
    station = REFERENCE / "input" / "oxford_1961-2020.txt"
    rows = [line.split() for line in station.read_text().splitlines()]
    text = "year,month,day,prcp,tmax,tmin\n"
    text += "\n".join(",".join("NA" if v == "-99.9" else v for v in row) for row in rows)
    path = tmp_path / "oxford.indcal.csv"
    path.write_text(text + "\n")
    a, b = (climpact.calculate(p, latitude=51.77, name="oxford") for p in (path, station))
    pd.testing.assert_frame_equal(a.annual, b.annual)
