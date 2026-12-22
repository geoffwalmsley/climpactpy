"""The teaching pack (docs/teaching, #391): its data files are the ones its script makes, and
the trainer's notes give the numbers that Climpact calculates from them."""

import importlib.util
import re
from pathlib import Path

import pandas as pd
import pytest

import climpact
from climpact.modules import ModuleSelection

PACK = Path(__file__).resolve().parents[3] / "docs" / "teaching"
NOTES = (PACK / "trainer-notes.md").read_text(encoding="utf-8")
LATITUDE = {"station_a": 33.43, "station_b": 44.88}
DECIMALS = {"Rx1day": 1, "PRCPTOT": 1}  # the web app's; the others have 2


def section(title: str) -> str:
    """The notes from a title or a bold question number to the next step."""
    return NOTES.split(title, 1)[1].split("\n## ", 1)[0]


def table(text: str) -> dict[str, list[str]]:
    """The first table of a text: the cells of each row by its first cell."""
    rows = re.search(r"(?:^\|.*\n)+", text, re.M).group().splitlines()[2:]
    cells = [[c.strip() for c in row.strip("|").split("|")] for row in rows]
    return {first: rest for first, *rest in cells}


def shown(value: float, index: str, sign: bool = True) -> str:
    """A number as the notes write it."""
    text = f"{value:+.{DECIMALS.get(index, 2)}f}"
    if float(text) == 0:
        text = text[1:]
    return (text if sign else text.removeprefix("+")).replace("-", "−")


@pytest.fixture(scope="module")
def results():
    cache = {}

    def get(name: str, base_period=(1971, 2000), modules=None):
        key = (name, base_period, modules is None)
        if key not in cache:
            data = pd.read_csv(PACK / "data" / f"{name}.csv", na_values=["-999"])
            data.columns = ["date", "prcp", "tmax", "tmin"]
            data["date"] = pd.to_datetime(data["date"], format="%d/%m/%Y")
            cache[key] = climpact.calculate(
                data, latitude=LATITUDE[name[:9]], base_period=base_period, modules=modules
            )
        return cache[key]

    return get


def test_the_script_makes_the_data_files(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("make_files", PACK / "make_files.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    monkeypatch.setattr(script, "DATA", tmp_path)
    script.station_a()
    script.station_b()
    made = {p.name: p.read_text() for p in tmp_path.iterdir()}
    assert made == {p.name: p.read_text() for p in (PACK / "data").iterdir()}


def test_the_checks_find_the_planted_errors(results):
    tables = results("station_a").tables
    assert list(tables["qc/tmaxmin"]["Date"]) == ["1985-7-9", "2003-11-20"]
    assert list(tables["qc/toolarge"]["Date"]) == ["2005-1-3"]
    assert list(tables["qc/duplicates"].iloc[:, 0]) == ["2009-3-8"]
    assert list(tables["qc/tx_flatline"]["Date"]) == ["2011-12-11"]
    assert {"1990-8-14", "2014-9-8"} <= set(tables["qc/outliers"]["Date"])
    corrected = results("station_a_corrected").tables
    for check in ("tmaxmin", "toolarge", "duplicates", "tx_jumps", "tx_flatline"):
        assert corrected[f"qc/{check}"].empty
    # Station B's checks show the storm, and nothing that gives the move away.
    storm = results("station_b").tables
    assert list(storm["qc/toolarge"]["Date"]) == ["1987-7-23"]
    assert storm["qc/tmaxmin"].empty


def test_step_3_the_errors_change_values_but_hardly_trends(results):
    rows = table(section("## Step 3"))
    for column, name in enumerate(("station_a", "station_a_corrected")):
        annual, trends = results(name).annual, results(name).trends
        cells = {label: row[column] for label, row in rows.items()}
        assert cells["Rx1day in 2005 (mm)"] == f"{annual['rx1day'][2005]:g}"
        assert cells["PRCPTOT in 2005 (mm)"] == f"{annual['prcptot'][2005]:.1f}"
        wettest = cells["The year with the wettest day on record"]
        assert wettest.startswith(str(annual["rx1day"].idxmax()))
        assert cells["TXx in 1996 (°C)"] == "none" and pd.isna(annual["txx"][1996])
        for index, label in (("Rx1day", "Rx1day"), ("TN90p", "TN90p, warm nights")):
            trend = trends.loc[index.lower()]
            word = "significant" if trend["significant"] else "not significant"
            assert (
                cells[f"Trend of {label}, per decade"] == f"{shown(trend['slope'], index)}, {word}"
            )
        rank = int(annual["prcptot"].rank(ascending=False)[2005])
        assert rank == (3, 32)[column]


def test_step_4_the_trends_and_the_base_period(results):
    text = section("## Step 4")
    trends = results("station_a_corrected").trends
    for index, (_what, slope, interval, significant) in table(text).items():
        trend = trends.loc[index.lower()]
        assert slope == shown(trend["slope"], index)
        ends = [shown(trend[end], index, sign=False) for end in ("lower", "upper")]
        assert interval.replace("0.00", "0") == " to ".join(ends).replace("0.00", "0")
        assert significant == ("yes" if trend["significant"] else "no")
    for base_period, said in (((1991, 2020), "+2.28"), ((1961, 1990), "+4.90")):
        other = results("station_a_corrected", base_period).trends
        assert said in text and shown(other.loc["tn90p", "slope"], "TN90p") == said
        for index in ("txx", "tr", "fd", "rx1day"):
            assert other.loc[index, "slope"] == trends.loc[index, "slope"]


def test_step_5_the_move_hides_trends(results):
    for index, row in table(section("**5.6**")).items():
        for cell, name in zip(row, ("station_b", "station_b_before_the_change"), strict=True):
            trend = results(name).trends.loc[index.lower()]
            word = "significant" if trend["significant"] else "not significant"
            assert cell == f"{shown(trend['slope'], index)}, {word}"


def test_step_5_the_tests_date_the_move(results):
    history = str(PACK / "data" / "station_b_history.csv")
    options = {"homogeneity": {"detect": {"station_history": history}}}
    modules = ModuleSelection(homogeneity="detect", options=options)
    breaks = results("station_b", modules=modules).tables["homogeneity/breaks"]
    monthly = breaks[(breaks["variable"] == "TN") & (breaks["series"] == "monthly")]
    move = monthly[monthly["first_after"] == "1992-06"].set_index("method")
    assert set(move.index) == {"pettitt", "pmf"}
    assert move["shift"].round(1).to_dict() == {"pettitt": -2.2, "pmf": -2.6}
    assert move["station_history"].str.contains("Station moved").all()
