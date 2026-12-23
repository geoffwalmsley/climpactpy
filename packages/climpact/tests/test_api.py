"""The public Python API (``climpact.api``, #384)."""

import subprocess
import sys

import numpy as np
import pandas as pd
import pytest

import climpact
from climpact.io.station import read_station_file
from tests.parity.catalogue import REFERENCE_DIR

OXFORD = REFERENCE_DIR.parent / "input" / "oxford_1961-2020.txt"
WHERE = {"name": "oxford", "latitude": 51.77, "longitude": -1.27}


@pytest.fixture(scope="module")
def oxford():
    return climpact.calculate(OXFORD, **WHERE)


def same(a, b):
    assert a.keys() == b.keys()
    for key in a:
        pd.testing.assert_frame_equal(a[key], b[key], obj=key)


def test_the_public_names():
    """A name leaves this list only with a line in the changelog."""
    assert set(climpact.__all__) == {
        "CustomIndex", "FileFormat", "IndexModule", "IndexParams", "ModuleSelection",
        "QCParams", "Results", "Season", "StationRun", "__version__", "calculate",
        "mann_kendall_p", "sen_trend", "with_file_format",
    }  # fmt: skip
    for name in climpact.__all__:
        assert getattr(climpact, name) is not None
    assert set(climpact.__all__) <= set(dir(climpact))
    with pytest.raises(AttributeError, match="no attribute 'nothing'"):
        _ = climpact.nothing


def test_a_dataframe_gives_the_same_as_its_file(oxford):
    rows = pd.read_csv(OXFORD, sep=r"\s+", names=["year", "month", "day", "PR", "TX", "TN"])
    same(climpact.calculate(rows, **WHERE).tables, oxford.tables)
    days = read_station_file(OXFORD).set_index("date")
    same(climpact.calculate(days, **WHERE).tables, oxford.tables)
    named = days.rename(columns={"prcp": "pr", "tmax": "tasmax", "tmin": "tasmin"})
    named = named.rename_axis("time").reset_index().assign(station="a")
    same(climpact.calculate(named, **WHERE).tables, oxford.tables)


def test_the_files_are_those_of_the_command_line(oxford, tmp_path):
    from climpact.cli import main

    written = oxford.write(tmp_path / "api")
    args = ["run", str(OXFORD), "--out", str(tmp_path / "cli"), "--name", "oxford"]
    assert main([*args, "--lat", "51.77", "--lon", "-1.27"]) == 0
    files = {p.relative_to(tmp_path / "cli") for p in (tmp_path / "cli").rglob("*.csv")}
    assert files == {p.relative_to(tmp_path / "api") for p in written.values()}
    for file in files:
        assert (tmp_path / "api" / file).read_bytes() == (tmp_path / "cli" / file).read_bytes()


def test_annual_and_monthly(oxford):
    assert oxford.annual.index.tolist() == list(range(1961, 2021))
    assert oxford.annual.index.name == "year"
    table = oxford.tables["indices/txx_ANN"]
    np.testing.assert_array_equal(oxford.annual["txx"], table["val"])
    assert {"fd", "prcptot", "rx3day", "gsl", "TX90-HWN", "EHF-HWF", "TNgt0"} <= {*oxford.annual}
    assert oxford.monthly.index[0] == pd.Timestamp("1961-01-01") and len(oxford.monthly) == 720
    assert {"txx", "12month_spi", "24month_spei"} <= {*oxford.monthly}
    np.testing.assert_array_equal(
        oxford.monthly["12month_spi"], oxford.tables["indices/12month_spi_MON"]["spi"]
    )
    assert repr(oxford).startswith("<climpact.Results 'oxford': ")


def test_trends_are_those_of_the_trend_file(oxford):
    rows = oxford.tables["trend/trend"].query("Frequency == 'annual'").set_index("Index")
    rows = rows.dropna(subset=["Slope"])
    trends = oxford.trends.loc[rows.index]
    assert len(rows) > 30
    for column, name in (("slope", "Slope"), ("lower", "Lower bound"), ("upper", "Upper bound")):
        np.testing.assert_allclose(trends[column], 10 * rows[name].astype(float), rtol=1e-12)
    fd = oxford.trends.loc["fd"]
    assert fd["units"] == "days" and fd["years"] == oxford.annual["fd"].notna().sum() < 60
    assert fd["significant"] == (fd["upper"] < 0 or fd["lower"] > 0)
    # Every index is either in the table or has too few years.
    for index in set(oxford.annual) - set(oxford.trends.index):
        assert np.isnan(climpact.sen_trend(oxford.annual[index])[1])


def test_to_xarray(oxford):
    import xarray as xr

    ds = oxford.to_xarray()
    assert dict(ds.sizes) == {"station": 1, "year": 60} and ds.latitude.item() == 51.77
    assert ds["txx"].attrs["units"] == "degrees_C" and "TX" in ds["txx"].attrs["long_name"]
    assert ds.attrs["base_period"] == "1971-2000"
    np.testing.assert_array_equal(ds["txx"][0], oxford.annual["txx"])
    other = ds.assign_coords(station=["b"], latitude=("station", [-30.0]))
    both = xr.concat([ds, other], dim="station")
    assert both.latitude.values.tolist() == [51.77, -30]
    np.testing.assert_array_equal(both["txx"].sel(station="b"), oxford.annual["txx"])
    monthly = oxford.to_xarray("monthly")
    assert dict(monthly.sizes) == {"station": 1, "month": 720}
    with pytest.raises(ValueError, match="'annual' or 'monthly'"):
        oxford.to_xarray("daily")


def test_xarray_results_can_be_saved(oxford, tmp_path):
    import xarray as xr

    for frequency in ("annual", "monthly"):
        ds = oxford.to_xarray(frequency)
        ds.to_netcdf(tmp_path / "a.nc")
        with xr.open_dataset(tmp_path / "a.nc") as again:
            xr.testing.assert_allclose(again.load(), ds)


def daily(years=4, **columns):
    index = pd.date_range("2000-01-01", periods=365 * years + 1, freq="D")
    wave = 10 * np.sin(np.arange(len(index)) / 58)
    data = {"prcp": np.arange(len(index)) % 5.0, "tmax": 20 + wave, "tmin": 9 + wave}
    return pd.DataFrame(data, index=index).assign(**columns)


def quick(data, **kw):
    return climpact.calculate(data, latitude=50, base_period=(2000, 2003), **kw)


def test_a_variable_without_a_column_is_not_measured():
    rain = quick(daily()[["prcp"]])
    assert rain.annual["prcptot"].notna().all() and rain.annual["txx"].isna().all()
    assert "prcptot" in rain.monthly and rain.name == "station"


def test_missing_values_and_days():
    data = daily()
    data.loc["2001-03-01":"2001-05-01", "tmax"] = -99.9
    gaps = quick(data)
    assert np.isnan(gaps.annual["txx"][2001]) and gaps.annual["txx"].notna().sum() == 3
    same(gaps.tables, quick(data.replace(-99.9, np.nan)).tables)
    short = daily().drop(pd.date_range("2002-03-01", "2002-05-01"))
    assert quick(short).annual["prcptot"].isna().tolist() == [False, False, True, False]


def test_a_code_for_missing_values_is_warned_about():
    """#444: -999 is data, as in R."""
    data = daily()
    data.iloc[5, 0] = -999
    with pytest.warns(UserWarning, match="is -999 on 1 day, and is used as data"):
        quick(data)


def test_times_of_day_and_time_zones():
    data = daily()
    noon = data.set_axis(data.index + pd.Timedelta(hours=12))
    same(quick(noon).tables, quick(data).tables)
    same(quick(data.tz_localize("Europe/London")).tables, quick(data).tables)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d[["prcp"]].rename(columns={"prcp": "x"}), "no column of precipitation"),
        (lambda d: d.assign(tx=1.0), "both 'tmax' and 'tx'"),
        (lambda d: d.reset_index(drop=True), "no dates"),
        (lambda d: d.assign(tmax=d.tmax + 273.15, tmin=d.tmin + 273.15), "kelvin"),
        (lambda d: d.resample("12h").ffill(), "one row per day"),
        (lambda d: d.assign(prcp="wet"), "not a number"),
        (lambda d: d.iloc[:0], "no valid dates"),
        (lambda d: d.reset_index().rename(columns={"index": "date"}).assign(date="1/2/2000"),
         "ISO 8601"),
    ],
)  # fmt: skip
def test_a_dataframe_that_cannot_be_right_is_refused(change, message):
    with pytest.raises(ValueError, match=message):
        quick(change(daily()))


def test_settings():
    params = climpact.IndexParams(custom=climpact.CustomIndex("PR", ">=", 4), rx_days=2)
    results = quick(daily(), params=params, name="mine")
    assert {"PRge4", "rx2day"} <= {*results.annual} and results.name == "mine"
    assert results.annual["PRge4"].sum() > 200
    with pytest.raises(ValueError, match="starts .2003. after"):
        climpact.calculate(daily(), latitude=0, base_period=(2003, 2000))
    with pytest.raises(TypeError, match="latitude"):
        climpact.calculate(daily())


def test_an_index_module_of_ones_own(tmp_path):
    class Count:
        name = "count"
        options = ()

        def build(self, station, tables):
            years = station.data["pr"].groupby("time.year").count().to_series()
            table = pd.DataFrame({"time": years.index, "count": years.to_numpy()})
            return {
                "indices/count_ANN": climpact.with_file_format(
                    table, climpact.FileFormat("Days with rain data")
                )
            }

    assert isinstance(Count(), climpact.IndexModule)
    results = quick(daily(), indices=[Count()])
    assert results.annual["count"].tolist() == [366, 365, 365, 365]
    text = results.write(tmp_path)["indices/count_ANN"].read_text()
    assert "Days with rain data" in text


def test_importing_climpact_stays_light():
    """The names load on first use, so ``climpact --version`` and the web app don't pay for them."""
    code = (
        "import sys, climpact;"
        "print('climpact.api' in sys.modules, 'climpact.modules' in sys.modules)"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.split() == ["False", "False"]
