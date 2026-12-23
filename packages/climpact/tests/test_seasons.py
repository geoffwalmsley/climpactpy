"""Indices over a user-defined season (``climpact.products.seasons``, #405, #406).

Climpact for R has no season files. The checks are: the whole year as a "season" gives the
annual files; December to February, March to May, June to August and September to November
give climdex.pcic 1.2-0's seasonal values for the eleven indices it has (``data/r_seasons.R``);
November to March gives xclim's values for the 22 indices the two have; and a run without a
season writes what it wrote before.
"""

import math
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import climpact
from climpact.batch import BatchStation, run_batch, run_station
from climpact.calendars import CalendarDays
from climpact.cli import main
from climpact.config import IndexParams, Season, StationMetadata
from climpact.io.climpact_csv import read_climpact_csv
from climpact.missing import valid_periods
from climpact.modules import run_pipeline
from climpact.periods import in_season, periods, season_days
from climpact.products.seasons import (
    season_index_names,
    season_spell_values,
    season_tables,
)
from climpact.products.trends import _value_column
from climpact.station import load_station
from climpact.trends import sen_trend
from tests.parity.catalogue import RUNS
from tests.test_batch import write_station

DATA = Path(__file__).parent / "data"
DUBLIN = RUNS["dublin"]
NDJFM = Season(11, 3)
JJA = Season(6, 8)


def whole_year() -> Season:
    """January to December: not a season a user can ask for, but the annual index."""
    season = object.__new__(Season)
    object.__setattr__(season, "first", 1)
    object.__setattr__(season, "last", 12)
    return season


# --- the season -------------------------------------------------------------------


def test_a_season_is_whole_months_in_a_row():
    assert NDJFM.months == (11, 12, 1, 2, 3)
    assert NDJFM.crosses_year
    assert (NDJFM.code, NDJFM.label, NDJFM.description) == (
        "NDJFM",
        "Nov–Mar",
        "November to March",
    )
    assert JJA.months == (6, 7, 8)
    assert not JJA.crosses_year
    assert (JJA.code, JJA.label, JJA.description) == ("JJA", "Jun–Aug", "June to August")


def test_a_season_is_named_by_the_year_it_starts_in():
    assert NDJFM.year_label(2000) == "2000/01"
    assert NDJFM.year_label(1999) == "1999/00"
    assert JJA.year_label(2000) == "2000"


@pytest.mark.parametrize(
    "first, last, message",
    [
        (1, 12, "2 to 11 months, got 12"),
        (4, 3, "2 to 11 months, got 12"),
        (5, 5, "2 to 11 months, got 1"),
        (0, 3, "numbers from 1 to 12"),
        (11, 13, "numbers from 1 to 12"),
        (1.0, 3, "numbers from 1 to 12"),
    ],
)
def test_a_season_has_2_to_11_months(first, last, message):
    with pytest.raises(ValueError, match=message):
        Season(first, last)


def test_months_are_numbers_or_names():
    assert Season.parse("nov", "March") == NDJFM
    assert Season.parse("11", 3) == NDJFM
    assert Season.parse(" JUNE ", "aug") == JJA
    for bad in ("ma", "ju", "foo", "13th", ""):  # "ma" is March or May
        with pytest.raises(ValueError, match="month"):
            Season.parse(bad, "dec")


def all_seasons() -> list[Season]:
    out = []
    for first in range(1, 13):
        for last in range(1, 13):
            if 2 <= (last - first) % 12 + 1 <= 11:
                out.append(Season(first, last))
    return out


def test_no_two_seasons_share_a_code_and_none_is_a_frequency():
    codes = [s.code for s in all_seasons()]
    assert len(codes) == 120
    assert len(set(codes)) == 120
    assert not {"ANN", "MON", "DAY", "NA"} & set(codes)


def test_missing_days_allowed_are_the_annual_15_in_proportion():
    allowed = {len(s.months): s.max_missing_days for s in all_seasons()}
    assert allowed == {2: 3, 3: 4, 4: 5, 5: 6, 6: 8, 7: 9, 8: 10, 9: 11, 10: 13, 11: 14}
    assert whole_year().max_missing_days == 15


# --- the seasons of a time axis ---------------------------------------------------


def test_seasons_of_a_time_axis():
    time = pd.date_range("2000-01-01", "2003-12-31")
    inside = in_season(time, NDJFM)
    assert inside.sum() == 4 * 151 + 1  # 29 February 2000
    p = periods(time[inside], NDJFM)
    # January to March 2000 belong to the season that started in 1999.
    assert list(p.labels.strftime("%Y-%m-%d")) == [
        "1999-11-01",
        "2000-11-01",
        "2001-11-01",
        "2002-11-01",
        "2003-11-01",
    ]
    assert list(p.days()) == [91, 151, 151, 151, 61]
    assert list(season_days(time, NDJFM, p.labels.year.to_numpy())) == [152, 151, 151, 151, 152]

    p = periods(time[in_season(time, JJA)], JJA)
    assert list(p.labels.year) == [2000, 2001, 2002, 2003]
    assert list(p.days()) == [92] * 4


def test_a_season_needs_its_own_days_only():
    time = pd.date_range("2000-01-01", "2000-12-31")
    with pytest.raises(ValueError, match="outside June to August"):
        periods(time, JJA)


@pytest.mark.parametrize("calendar, days", [("noleap", 151), ("360_day", 150)])
def test_seasons_in_calendars_without_leap_years(calendar, days):
    time = CalendarDays.whole_years(calendar, 2000, 2002)
    inside = in_season(time, NDJFM)
    p = periods(time[inside], NDJFM)
    assert list(p.labels.year) == [1999, 2000, 2001, 2002]
    assert list(season_days(time, NDJFM, p.labels.year.to_numpy())) == [days] * 4
    present = np.ones(int(inside.sum()), dtype=bool)
    assert list(valid_periods(present, time[inside], NDJFM)) == [False, True, True, False]


# --- missing data -----------------------------------------------------------------


def season_days_of(time, season):
    return time[in_season(time, season)]


def missing(days: pd.DatetimeIndex, *dates: str) -> np.ndarray:
    present = np.ones(days.size, dtype=bool)
    present[days.isin(pd.to_datetime(list(dates)))] = False
    return present


def test_a_season_cut_short_by_the_record_is_missing():
    days = season_days_of(pd.date_range("2000-01-01", "2003-12-31"), NDJFM)
    valid = valid_periods(np.ones(days.size, dtype=bool), days, NDJFM)
    # 1999/00 has no November or December, 2003/04 no January to March.
    assert list(valid) == [False, True, True, True, False]


def test_a_month_may_miss_3_days_and_the_season_15_in_proportion():
    days = season_days_of(pd.date_range("2000-01-01", "2003-12-31"), NDJFM)  # 6 allowed

    def valid(*dates):
        return bool(valid_periods(missing(days, *dates), days, NDJFM)[2])  # 2001/02

    nov = ["2001-11-10", "2001-11-11", "2001-11-12"]
    jan = ["2002-01-01", "2002-01-02", "2002-01-31"]
    assert valid(*nov, *jan)  # 6 days, 3 in each of two months
    assert not valid(*nov, *jan, "2002-03-31")  # 7 days
    assert not valid(*nov, "2001-11-30")  # 4 days in one month
    assert valid(*nov)

    days = season_days_of(pd.date_range("2000-01-01", "2003-12-31"), JJA)  # 4 allowed
    june, july = ["2001-06-01", "2001-06-02", "2001-06-03"], ["2001-07-01", "2001-07-02"]
    assert valid_periods(missing(days, *june, july[0]), days, JJA)[1]
    assert not valid_periods(missing(days, *june, *july), days, JJA)[1]


# --- the indices ------------------------------------------------------------------


@pytest.fixture(scope="module")
def dublin():
    return load_station(DUBLIN.input_path, DUBLIN.metadata, IndexParams())


@pytest.fixture(scope="module")
def dublin_tables(dublin):
    return run_pipeline(dublin).tables


def test_the_whole_year_as_a_season_gives_the_annual_files(dublin, dublin_tables):
    tables = season_tables(dublin, whole_year())
    annual = {
        key.removeprefix("indices/").removesuffix("_ANN"): table
        for key, table in dublin_tables.items()
        if key.startswith("indices/") and key.endswith("_ANN")
    }
    # GSL and the heatwaves have seasons of their own.
    left_out = {name for name in annual if name == "gsl" or "-HW" in name}
    assert set(tables) == set(annual) - left_out
    assert len(tables) == 50
    for name, table in tables.items():
        if name in ("cdd", "cwd"):
            continue  # the annual spells may cross the new year; a season's are cut
        expected = annual[name]
        assert list(table.columns[1:]) == list(expected.columns[1:]), name
        assert list(table["season"].astype(float)) == list(expected["time"]), name
        for column in table.columns[1:]:
            pd.testing.assert_series_equal(
                table[column], expected[column], check_exact=True, obj=f"{name} {column}"
            )


def test_a_season_has_every_annual_index_but_gsl_in_the_order_of_r(dublin):
    names = season_index_names(dublin.params)
    assert names[:8] == ["fd", "tnlt2", "tnltm2", "tnltm20", "id", "su", "tr", "txx"]
    assert names[-1] == "TNgt0"
    assert "gsl" not in names
    assert "tx95t" not in names
    assert set(names) == set(season_tables(dublin, NDJFM))
    # Rxdday of 5 days is rx5day, which the list of indices has twice.
    again = season_index_names(replace(dublin.params, rx_days=5, custom=None))
    assert again.count("rx5day") == 1


def r_seasons() -> tuple[list[tuple[str, int]], dict[str, np.ndarray]]:
    """climdex.pcic's seasons (name, year it starts in) and each index's values."""
    lines = {}
    for line in (DATA / "r_seasons.txt").read_text().splitlines():
        name, *fields = line.split()
        lines[name] = fields
    seasons = [(s.split("_")[0], int(s.split("_")[1])) for s in lines.pop("seasons")]
    values = {
        name: np.array([math.nan if f == "NA" else float.fromhex(f) for f in fields])
        for name, fields in lines.items()
    }
    return seasons, values


# climdex.pcic's meteorological seasons.
PCIC = {
    "Winter": Season(12, 2),
    "Spring": Season(3, 5),
    "Summer": Season(6, 8),
    "Fall": Season(9, 11),
}
PCIC_INDICES = (
    "txx", "txn", "tnx", "tnn", "dtr", "rx1day", "rx5day",
    "tx10p", "tx90p", "tn10p", "tn90p",
)  # fmt: skip
PERCENTILES = ("tx10p", "tx90p", "tn10p", "tn90p")


@pytest.fixture(scope="module")
def dublin_seasons(dublin):
    """Each index's values in climdex.pcic's order of seasons: ``{index: values}``."""
    seasons, _ = r_seasons()
    tables = {name: season_tables(dublin, season) for name, season in PCIC.items()}
    out = {}
    for index in PCIC_INDICES:
        by_label = {
            name: dict(zip(t[index]["season"], _value_column(t[index]), strict=True))
            for name, t in tables.items()
        }
        out[index] = np.array(
            [by_label[name][PCIC[name].year_label(year)] for name, year in seasons]
        )
    return out


@pytest.mark.parametrize("index", PCIC_INDICES)
def test_the_four_seasons_of_climdex_pcic(dublin_seasons, index):
    """Bit for bit, missing seasons included, with climdex.pcic's limit of missing days set
    to ours (4 for three months). The percentile indices are compared with Climpact's
    ``percent.days.op.threshold``, which its monthly and annual ones use."""
    _, r = r_seasons()
    expected = r[f"climpact_{index}"] if index in PERCENTILES else r[index]
    ours = dublin_seasons[index]
    assert ours.shape == expected.shape == (241,)
    np.testing.assert_array_equal(np.isnan(ours), np.isnan(expected))
    assert np.isnan(expected).sum() < 50  # most seasons have a value
    np.testing.assert_array_equal(ours[~np.isnan(ours)], expected[~np.isnan(expected)])


@pytest.mark.parametrize("index", PERCENTILES)
def test_climdex_pcics_own_percentiles_differ_inside_the_base_period_only(dublin_seasons, index):
    """climdex.pcic's function, which Climpact replaces, gives other values in some seasons
    of the base period, as it does for months and years."""
    seasons, r = r_seasons()
    ours, own = dublin_seasons[index], r[index]
    np.testing.assert_array_equal(np.isnan(ours), np.isnan(own))
    differ = np.flatnonzero(~np.isnan(own) & (ours != own))
    assert 0 < differ.size < 40
    assert all(1971 <= seasons[i][1] <= 2000 for i in differ)
    assert np.abs(ours[differ] - own[differ]).max() < 1  # percentage points


def test_our_limit_of_missing_days_is_stricter_than_climdex_pcics(dublin_seasons):
    """climdex.pcic allows 6 missing days in three months, we allow 4."""
    _, r = r_seasons()
    ours = ~np.isnan(dublin_seasons["txx"])
    theirs = ~np.isnan(r["mask6"])
    assert not (ours & ~theirs).any()
    assert (theirs & ~ours).sum() == 1


def _celsius(value: float) -> str:
    return f"{value} degC"


# xclim's indicator of each index the two have, with its arguments. Not Rx5day, whose
# window is trailing in xclim and centred in R.
XCLIM = {
    "fd": ("frost_days", {"tasmin": "tasmin"}, {}),
    "id": ("ice_days", {"tasmax": "tasmax"}, {}),
    "su": ("tx_days_above", {"tasmax": "tasmax"}, {"thresh": _celsius(25)}),
    "tr": ("tn_days_above", {"tasmin": "tasmin"}, {"thresh": _celsius(20)}),
    "r10mm": ("wetdays", {"pr": "pr"}, {"thresh": "10 mm/d"}),
    "r20mm": ("wetdays", {"pr": "pr"}, {"thresh": "20 mm/d"}),
    "txx": ("tx_max", {"tasmax": "tasmax"}, {}),
    "txn": ("tx_min", {"tasmax": "tasmax"}, {}),
    "tnx": ("tn_max", {"tasmin": "tasmin"}, {}),
    "tnn": ("tn_min", {"tasmin": "tasmin"}, {}),
    "txm": ("tx_mean", {"tasmax": "tasmax"}, {}),
    "tnm": ("tn_mean", {"tasmin": "tasmin"}, {}),
    "tmm": ("tg_mean", {"tas": "tas"}, {}),
    "dtr": ("daily_temperature_range", {"tasmin": "tasmin", "tasmax": "tasmax"}, {}),
    "rx1day": ("max_1day_precipitation_amount", {"pr": "pr"}, {}),
    "prcptot": ("wet_precip_accumulation", {"pr": "pr"}, {"thresh": "1 mm/d"}),
    "sdii": ("daily_pr_intensity", {"pr": "pr"}, {"thresh": "1 mm/d"}),
    "cdd": (
        "maximum_consecutive_dry_days",
        {"pr": "pr"},
        {"thresh": "1 mm/d", "resample_before_rl": True},
    ),
    "cwd": (
        "maximum_consecutive_wet_days",
        {"pr": "pr"},
        {"thresh": "1 mm/d", "resample_before_rl": True},
    ),
    "hddheat18": ("heating_degree_days", {"tas": "tas"}, {"thresh": _celsius(18)}),
    "cddcold18": ("cooling_degree_days", {"tas": "tas"}, {"thresh": _celsius(18)}),
    "gddgrow10": ("growing_degree_days", {"tas": "tas"}, {"thresh": _celsius(10)}),
}
XCLIM_EXACT = ("fd", "id", "su", "tr", "r10mm", "r20mm", "rx1day", "cdd", "cwd")


@pytest.fixture(scope="module")
def dublin_ndjfm(dublin):
    return season_tables(dublin, NDJFM)


# xclim 1.0 renames its two spell indicators; the old names still calculate the same.
@pytest.mark.filterwarnings("ignore:.*is deprecated as of `xclim`:FutureWarning")
@pytest.mark.parametrize("index", XCLIM)
def test_november_to_march_agrees_with_xclim(dublin, dublin_ndjfm, index):
    """xclim calculates an index over a season of months from a year starting in the
    season's first month (``freq="YS-NOV"``) and its months only (``month=[11, 12, 1, 2,
    3]``). Wherever we have a value it is xclim's: exactly for the counts, the 1-day
    maximum and the spells, which xclim cuts at the season's ends too
    (``resample_before_rl``), and to the last bits for the others, which xclim calculates
    in kelvin or sums in another order. xclim's own missing-data rules are not ours, so
    they are off."""
    import xclim
    from xclim.indicators import atmos

    indicator, variables, arguments = XCLIM[index]
    with xclim.set_options(
        check_missing="skip", as_dataset=False, cf_compliance="log", data_validation="log"
    ):
        result = getattr(atmos, indicator)(
            **{argument: dublin.data[var] for argument, var in variables.items()},
            **arguments,
            freq="YS-NOV",
            month=list(NDJFM.months),
        )
    expected = result.values.astype(float)
    if result.attrs["units"] == "K" and index != "dtr":  # a temperature, not a difference
        expected = expected - 273.15
    table = dublin_ndjfm[index]
    years = pd.DatetimeIndex(result.time.values).year
    assert [NDJFM.year_label(int(year)) for year in years] == list(table["season"])
    ours = _value_column(table)
    present = ~np.isnan(ours)
    assert present.sum() > 30
    if index in XCLIM_EXACT:
        np.testing.assert_array_equal(ours[present], expected[present])
    else:
        np.testing.assert_allclose(ours[present], expected[present], rtol=0, atol=1e-12)


def test_spells_are_cut_at_the_seasons_ends():
    time = pd.date_range("2000-01-01", "2002-12-31")
    days = season_days_of(time, NDJFM)
    pr = np.zeros(days.size)  # dry throughout: a spell as long as each season
    durations, ends = season_spell_values(pr, days, NDJFM, "<")
    assert np.isnan(durations[[0, 3]]).all()  # cut short by the record
    assert list(durations[1:3]) == [151, 151]
    assert list(days[ends[1:3]].strftime("%Y-%m-%d")) == ["2001-03-31", "2002-03-31"]
    assert list(ends[[0, 3]]) == [-1, -1]

    # A wet day on 10 January 2001; missing days end a spell and are no spell themselves.
    pr[days == "2001-01-10"] = 5.0
    pr[days.isin(pd.to_datetime(["2002-02-01", "2002-02-02"]))] = np.nan
    durations, ends = season_spell_values(pr, days, NDJFM, "<")
    assert list(durations[1:3]) == [80, 92]  # 11 January to 31 March; 1 November to 31 January
    assert list(days[ends[1:3]].strftime("%Y-%m-%d")) == ["2001-03-31", "2002-01-31"]
    wet, wet_ends = season_spell_values(pr, days, NDJFM, ">=")
    assert list(wet[1:3]) == [1, 0]
    assert list(wet_ends[1:3]) == [int(np.flatnonzero(days == "2001-01-10")[0]), -1]


def test_season_tables_are_laid_out_as_the_annual_ones(dublin, dublin_tables):
    tables = season_tables(dublin, NDJFM)
    for name in ("fd", "txx", "cdd"):
        annual = dublin_tables[f"indices/{name}_ANN"]
        assert list(tables[name].columns) == ["season", *annual.columns[1:]]
    seasons = list(tables["fd"]["season"])
    assert seasons[:2] == ["1960/61", "1961/62"]
    assert seasons[-1] == "2020/21"
    assert all(list(t["season"]) == seasons for t in tables.values())
    # The first and the last season are cut short by the record.
    for name, table in tables.items():
        values = _value_column(table)
        assert np.isnan(values[[0, -1]]).all(), name
    cdd = tables["cdd"].iloc[1]
    assert (cdd["start"], cdd["end"]) > ("1961-11-01", "1961-11-01")
    assert pd.Timestamp(cdd["end"]) - pd.Timestamp(cdd["start"]) == pd.Timedelta(
        days=cdd["duration"] - 1
    )
    assert pd.Timestamp(cdd["end"]) <= pd.Timestamp("1962-03-31")
    # The date of the extreme is a day of the season.
    txx = tables["txx"].dropna()
    assert set(pd.to_datetime(txx["ymd"]).dt.month) <= set(NDJFM.months)
    assert list(season_tables(dublin, JJA)["fd"]["season"][:2]) == ["1961", "1962"]


def test_the_five_day_total_may_reach_outside_the_season(dublin):
    """As the monthly Rx5day reaches outside the month: the totals are those of the whole
    series, and the season has the largest of those centred on its days."""
    from climpact.products.indices import running_sums

    time = pd.DatetimeIndex(dublin.data.time.values)
    totals = pd.Series(running_sums(dublin.data.pr.values, 5), index=time) * 5
    table = season_tables(dublin, JJA)["rx5day"].set_index("season")
    summer = totals["1970-06-01":"1970-08-31"]
    assert table.loc["1970", "val"] == summer.max()
    assert table.loc["1970", "ymd"] == summer.idxmax().strftime("%Y-%m-%d")


# --- the run ----------------------------------------------------------------------


@pytest.fixture(scope="module")
def station_file(tmp_path_factory):
    return write_station(tmp_path_factory.mktemp("season") / "stn.txt")


METADATA = StationMetadata("stn", latitude=-10, longitude=20, base_start=2000, base_end=2001)
DATE = pd.Timestamp("2026-12-23").date()


@pytest.fixture(scope="module")
def runs(station_file, tmp_path_factory):
    """The files of a run without a season, and of the same run with June to August."""
    out = tmp_path_factory.mktemp("runs")
    plain, _ = run_station(station_file, METADATA, IndexParams(), out / "plain", DATE)
    params = IndexParams(season=JJA)
    season, skipped = run_station(station_file, METADATA, params, out / "season", DATE)
    return plain, season, skipped


def test_a_season_adds_files_and_changes_none(runs):
    plain, season, _ = runs
    added = sorted(set(season) - set(plain))
    assert set(plain) <= set(season)
    for key, path in plain.items():
        assert path.read_bytes() == season[key].read_bytes(), key
    assert added[-1] == "trend/trend_JJA"
    assert all(key.startswith("indices/") and key.endswith("_JJA") for key in added[:-1])
    assert {"indices/txx_JJA", "indices/TNgt0_JJA", "indices/cdd_JJA"} <= set(added)
    assert len(added) > 30


def test_a_run_without_a_season_has_no_season_tables(dublin_tables):
    assert not [key for key in dublin_tables if key.startswith("trend/trend_")]
    codes = tuple(f"_{season.code}" for season in all_seasons())
    assert not [key for key in dublin_tables if key.endswith(codes)]


def test_a_season_file_says_its_months(runs):
    _, season, _ = runs
    path = season["indices/txx_JJA"]
    assert path.name == "stn_txx_JJA.csv"
    lines = path.read_text().splitlines()
    assert lines[0] == '"Description: ","Seasonal warmest daily TX (June to August)"'
    assert lines[7] == "season, val, ymd"
    assert lines[8].startswith("2000, ")
    assert lines[9].startswith("2001, ")
    file = read_climpact_csv(season["indices/r95ptot_JJA"])
    assert file.metadata["Description"] == "100*r95p / PRCPTOT (June to August)"
    file = read_climpact_csv(season["indices/TNgt0_JJA"])
    assert file.metadata["Description"] == "TN > 0 (June to August)"
    assert list(file.data.columns) == ["season", "TNgt0", "standardised values (using all years)"]


def test_a_season_without_any_value_has_no_file(station_file, tmp_path):
    """November to March of a two-year record: one whole season, 2000/01."""
    params = IndexParams(season=NDJFM)
    written, skipped = run_station(station_file, METADATA, params, tmp_path, DATE)
    table = read_climpact_csv(written["indices/txx_NDJFM"]).data
    assert list(table["season"]) == ["1999/00", "2000/01", "2001/02"]
    assert list(table["val"].isna()) == [True, False, True]
    # A file is left out when it has no value at all, as the annual files are.
    assert all(key in written or key in skipped for key in ("indices/fd_NDJFM",))
    assert not [k for k in skipped if k.endswith("_NDJFM") and k in written]


def test_the_seasons_trend_file(dublin):
    run = replace(dublin, params=replace(dublin.params, season=NDJFM))
    tables = run_pipeline(run).tables
    trend = tables["trend/trend_NDJFM"]
    assert list(trend.columns) == list(tables["trend/trend"].columns)
    assert set(trend["Frequency"]) == {"NDJFM"}
    assert (trend["StartYear"] == 1961).all() and (trend["EndYear"] == 2020).all()
    with_values = [
        name
        for name in season_index_names(run.params)
        if not np.isnan(_value_column(tables[f"indices/{name}_NDJFM"])).all()
    ]
    assert list(trend["Index"]) == with_values
    row = trend.set_index("Index").loc["txx"]
    lower, slope, upper = sen_trend(tables["indices/txx_NDJFM"]["val"].to_numpy())
    assert (row["Lower bound"], row["Slope"], row["Upper bound"]) == (lower, slope, upper)
    assert lower < slope < upper


def test_the_seasons_trend_file_is_written_as_the_trend_file(runs):
    _, season, _ = runs
    lines = season["trend/trend_JJA"].read_text().splitlines()
    assert season["trend/trend_JJA"].name == "stn_trend_JJA.csv"
    assert lines[0] == '"Description: ","Linear trend statistics, June to August"'
    assert lines[7] == "Index,Frequency,StartYear,EndYear,Lower bound,Slope,Upper bound"
    # Two years are too few for a trend: its bounds are NA, as in the trend file.
    assert lines[8] == "fd,JJA,2000,2001,NA,NA,NA"
    assert season["trend/trend"].read_text().splitlines()[7] == lines[7]


# --- the command line, batches and the Python API ----------------------------------


def test_the_run_command_takes_a_season(station_file, tmp_path, capsys):
    args = ["run", str(station_file), "--out", str(tmp_path), "--lat", "-10"]
    args += ["--base-start", "2000", "--base-end", "2001"]
    assert main([*args, "--season", "jun", "aug"]) == 0
    assert (tmp_path / "stn" / "indices" / "stn_txx_JJA.csv").is_file()
    assert (tmp_path / "stn" / "trend" / "stn_trend_JJA.csv").is_file()
    assert main([*args, "--season", "6", "8", "--out", str(tmp_path / "numbers")]) == 0
    assert (tmp_path / "numbers" / "stn" / "indices" / "stn_txx_JJA.csv").is_file()
    capsys.readouterr()
    for season, message in (
        (["jan", "dec"], "a season has 2 to 11 months"),
        (["winter", "3"], "'winter' is not a month"),
    ):
        with pytest.raises(SystemExit) as error:
            main([*args, "--season", *season])
        assert error.value.code == 2
        assert f"--season: {message}" in capsys.readouterr().err


def test_a_batch_takes_a_season_for_every_station(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    stations = []
    for i, name in enumerate(("a", "b")):
        write_station(data / f"{name}.txt", seed=i)
        stations.append(BatchStation(f"{name}.txt", -10.0, 20.0, IndexParams(custom=None), i + 2))
    out = tmp_path / "out"
    results = run_batch(
        stations, data, out, base_start=2000, base_end=2001, workers=1, season=JJA, date=DATE
    )
    assert all(r.ok for r in results)
    for name in ("a", "b"):
        assert (out / name / "indices" / f"{name}_txx_JJA.csv").is_file()
        assert (out / name / "trend" / f"{name}_trend_JJA.csv").is_file()
    assert not (tmp_path / "plain").exists()
    plain = run_batch(stations, data, tmp_path / "plain", base_start=2000, base_end=2001, workers=1)
    assert results[0].written > plain[0].written
    assert not list((tmp_path / "plain").rglob("*_JJA.csv"))


def test_the_batch_command_takes_a_season(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    write_station(data / "a.txt")
    metadata = tmp_path / "metadata.txt"
    header = (
        "station_file latitude longitude wsdin csdin Tb_HDD Tb_CDD Tb_GDD rxnday rnnmm txtn SPEI"
    )
    metadata.write_text(f"{header}\na.txt -10 20 3 3 18 18 10 3 30 2 24\n")
    args = ["batch", str(metadata), str(data), "--out", str(tmp_path / "out")]
    args += ["--base-start", "2000", "--base-end", "2001", "--workers", "1"]
    assert main([*args, "--season", "nov", "mar"]) == 0
    assert (tmp_path / "out" / "a" / "indices" / "a_txx_NDJFM.csv").is_file()


def test_the_python_api(station_file):
    where = {"latitude": -10, "base_period": (2000, 2001)}
    plain = climpact.calculate(station_file, **where)
    assert plain.seasonal.empty
    params = climpact.IndexParams(season=climpact.Season(6, 8))
    results = climpact.calculate(station_file, params=params, **where)
    seasonal = results.seasonal
    assert seasonal.index.name == "season"
    assert list(seasonal.index) == ["2000", "2001"]
    assert {"txx", "fd", "cdd", "prcptot"} <= set(seasonal.columns)
    assert seasonal["txx"].notna().all()
    # The annual and monthly results are those of a run without a season.
    pd.testing.assert_frame_equal(results.annual, plain.annual)
    pd.testing.assert_frame_equal(results.monthly, plain.monthly)
    pd.testing.assert_frame_equal(results.trends, plain.trends)


# --- plots and the report ---------------------------------------------------------


def test_a_season_is_plotted_with_its_index(dublin):
    pytest.importorskip("matplotlib")
    from climpact.plots import index_plots, plot_steps
    from climpact.report import _indices, _trend_rows, index_key

    params = replace(dublin.params, season=NDJFM, rx_days=5)
    run = replace(dublin, params=params)
    tables = run_pipeline(run).tables
    stages = list(index_plots(tables, params))
    # The stages are those of a run without a season: its plots come with the annual ones.
    assert [stage for stage, _ in stages] == plot_steps(replace(params, season=None))
    plots = {plot.name: plot for _, group in stages for plot in group}
    names = [plot.name for _, group in stages for plot in group]
    assert names.count("rx5day_NDJFM") == 1
    assert names.index("txx_NDJFM") == names.index("day_of_txx_ANN") + 1
    assert "gsl_NDJFM" not in plots and "tx95t_NDJFM" not in plots
    plot = plots["txx_NDJFM"]
    assert plot.description == "txx: Seasonal warmest daily TX (November to March)"
    assert (plot.period, plot.step, plot.units) == ("Nov–Mar", "year", "degrees_C")
    assert plot.x_label == "Year the season starts in"
    assert plot.x[1] == 1961  # 1961/62
    assert plot.trend is not None and plot.trend.valid
    assert plots["TNgt0_NDJFM"].description == "Number of days where TN > 0 (November to March)"
    assert plots["txx_ANN"].period == "" and plots["txx_ANN"].x_label == ""

    assert index_key("txx_NDJFM") == "txx"
    assert index_key("day_of_txx_MON") == "txx"
    assert index_key("TX90-HWN_ANN") == "TX90-HWN"
    indices, _ = _indices(tables, params)
    txx = next(index for index in indices if index.key == "txx")
    labels = [row.label for row in _trend_rows(txx, tables["trend/trend"])]
    assert labels[:3] == ["Yearly (txx_ANN)", "Nov–Mar (txx_NDJFM)", "Monthly (txx_MON)"]
    assert labels[3].startswith("DJF")

    summer = replace(params, season=JJA)
    tables = run_pipeline(replace(dublin, params=summer)).tables
    plots = {p.name: p for _, group in index_plots(tables, summer) for p in group}
    assert plots["txx_JJA"].x_label == ""  # a season within one year needs no explaining


def test_plots_and_the_report_of_a_run_with_a_season(station_file, tmp_path):
    pytest.importorskip("matplotlib")
    params = IndexParams(season=JJA)
    written, _ = run_station(
        station_file, METADATA, params, tmp_path, DATE, plots=True, report=True
    )
    assert written["plots/txx_JJA"].name == "stn_txx_JJA.png"
    assert written["plots/txx_JJA"].stat().st_size > 1000
    pdf = written["report"].read_bytes()
    assert pdf.startswith(b"%PDF")
    from climpact.report import _params_rows

    assert _params_rows(params)[-1] == ("Season", "June to August (JJA)")
    assert "Season" not in dict(_params_rows(IndexParams()))
