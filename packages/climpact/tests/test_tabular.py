"""Spreadsheets and CSV exports (#395): each layout reads as the same Climpact file."""

import datetime as dt
import json
import zipfile

import numpy as np
import pandas as pd
import pytest

from climpact.cli import main
from climpact.io.station import read_station_file
from climpact.tabular import (
    CombineError,
    ConversionError,
    Mapping,
    MappingError,
    TableError,
    attempt,
    combine,
    convert,
    guess,
    open_table,
    preview,
    write_station_file,
)
from climpact.tabular import cells as cell_module
from climpact.tabular.convert import to_celsius, to_mm
from climpact.tabular.guess import column_role, column_unit
from climpact.tabular.mapping import PRCP_UNITS, TEMP_UNITS

NAN = float("nan")


def made(start="1961-01-01", end="1962-12-31", seed=1) -> pd.DataFrame:
    """Two years of a wet, cool station, with missing values."""
    rng = np.random.default_rng(seed)
    days = pd.date_range(start, end)
    season = np.sin(2 * np.pi * (days.day_of_year.to_numpy() - 110) / 365.25)
    tmax = np.round(14 + 9 * season + rng.normal(0, 3, len(days)), 1)
    tmin = np.round(tmax - 4 - rng.gamma(4, 1.2, len(days)), 1)
    prcp = np.where(rng.random(len(days)) < 0.4, np.round(rng.gamma(0.8, 8, len(days)), 1), 0.0)
    df = pd.DataFrame({"date": days, "prcp": prcp, "tmax": tmax, "tmin": tmin})
    for column in ("prcp", "tmax", "tmin"):
        df.loc[rng.choice(len(df), 9, replace=False), column] = NAN
    return df


DATA = made()


def text_file(path, df, columns, sep=",", decimal=".", missing="", date="%Y-%m-%d", above=()):
    """Write ``df`` as an export: ``columns`` is [(header, column of df)]."""

    def cell(row, column):
        if column == "date":
            return row.date.strftime(date)
        if column in ("year", "month", "day"):
            return str(getattr(row.date, column))
        if column not in ("prcp", "tmax", "tmin"):
            return column  # a constant
        x = getattr(row, column)
        return missing if np.isnan(x) else f"{x:.1f}".replace(".", decimal)

    lines = [*above, sep.join(name for name, _ in columns)]
    lines += [sep.join(cell(row, c) for _, c in columns) for row in df.itertuples()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def workbook(path, rows, title="Data", epoch=None, more=None):
    import openpyxl

    book = openpyxl.Workbook()
    if epoch:
        book.epoch = epoch
    book.active.title = title
    for row in rows:
        book.active.append(row)
    for name, sheet_rows in (more or {}).items():
        ws = book.create_sheet(name)
        for row in sheet_rows:
            ws.append(row)
    book.save(path)
    return path


def read(path, **given):
    """The one station of a file that needs no answers."""
    table = open_table(path, given.get("sheet"))
    found = guess(table, **given)
    assert found.questions == []
    conversion = convert(table, found.mapping)
    assert list(conversion.stations) == [""]
    return conversion.stations[""]


def asked(path, **given) -> list[str]:
    return [q.field for q in guess(open_table(path), **given).questions]


def same(df, expected=DATA):
    pd.testing.assert_frame_equal(df, expected, check_dtype=False)


BASIC = [("Date", "date"), ("Rain (mm)", "prcp"), ("Tmax (°C)", "tmax"), ("Tmin (°C)", "tmin")]


# ---- layouts -------------------------------------------------------------------------------


def test_the_climpact_format_itself_and_the_written_file(tmp_path):
    """What is written reads back the same through R's reader, and through this one."""
    path = tmp_path / "s.txt"
    write_station_file(DATA, path)
    assert path.read_text().splitlines()[0].split()[:3] == ["1961", "1", "1"]
    same(read_station_file(path))
    found = guess(open_table(path))
    assert [q.field for q in found.questions] == ["date", "prcp"]  # no names: not guessed
    same(read(path, year=1, month=2, day=3, prcp=4, tmax=5, tmin=6))


def test_a_csv_with_an_iso_date(tmp_path):
    same(read(text_file(tmp_path / "a.csv", DATA, BASIC)))


def test_columns_in_another_order_with_notes_above(tmp_path):
    columns = [("Station", "Alpha"), ("TMIN", "tmin"), ("Flag", ""), ("DATE", "date"),
               ("TMAX", "tmax"), ("PRCP", "prcp")]  # fmt: skip
    above = ["Climate export,,,,,", "Created 2024-02-01,,,,,", ""]
    path = text_file(tmp_path / "a.csv", DATA, columns, above=above, missing="NA")
    table = open_table(path)
    found = guess(table)
    assert (found.mapping.header_row, found.mapping.first_row) == (4, 5)
    assert found.mapping.missing == ("NA",) and not found.questions
    stations = convert(table, found.mapping).stations
    assert list(stations) == ["Alpha"]
    same(stations["Alpha"])


def test_decimal_commas_and_semicolons(tmp_path):
    """As an export of Germany's weather service: -999 for missing, 19610101 for dates."""
    columns = [("STATIONS_ID", "00044"), ("MESS_DATUM", "date"), ("QN_4", "3"), (" RSK", "prcp"),
               (" TXK", "tmax"), (" TNK", "tmin"), ("eor", "eor")]  # fmt: skip
    path = text_file(tmp_path / "a.txt", DATA, columns, sep=";", decimal=",", missing="-999",
                     date="%Y%m%d")  # fmt: skip
    table = open_table(path)
    found = guess(table)
    assert found.questions == [] and found.mapping.decimal == ","
    assert found.mapping.missing == ("-999",)
    assert any("No unit is given for rain" in n for n in found.notes)
    same(convert(table, found.mapping).stations["00044"])


def test_spaces_and_decimal_commas(tmp_path):
    columns = [("year", "year"), ("month", "month"), ("day", "day"), ("rr", "prcp"),
               ("tx", "tmax"), ("tn", "tmin")]  # fmt: skip
    path = text_file(tmp_path / "a.txt", DATA, columns, sep="  ", decimal=",", missing="-99,9")
    assert open_table(path).delimiter == "space"
    same(read(path))


def test_one_file_per_variable_combined(tmp_path):
    """As the Bureau of Meteorology's downloads: a file each, with quality columns."""
    head = [("Product code", "IDC"), ("Bureau of Meteorology station number", "066062"),
            ("Year", "year"), ("Month", "month"), ("Day", "day")]  # fmt: skip
    files = {
        "prcp": [("Rainfall amount (millimetres)", "prcp"),
                 ("Period over which rainfall was measured (days)", "1"), ("Quality", "Y")],
        "tmax": [("Maximum temperature (Degree C)", "tmax"),
                 ("Days of accumulation of maximum temperature", "1"), ("Quality", "Y")],
        "tmin": [("Minimum temperature (Degree C)", "tmin"),
                 ("Days of accumulation of minimum temperature", "1"), ("Quality", "Y")],
    }  # fmt: skip
    conversions = []
    for name, columns in files.items():
        table = open_table(text_file(tmp_path / f"{name}.csv", DATA, [*head, *columns]))
        found = guess(table)
        assert found.questions == []
        conversions.append(convert(table, found.mapping))
    assert list(conversions[0].stations) == ["066062"]  # the leading zero is kept
    same(combine(conversions)["066062"])
    with pytest.raises(ValueError, match="two files give prcp for 1961-01-01"):
        combine([conversions[0], conversions[0]])


def test_a_workbook(tmp_path):
    rows = [["Station", "Alpha"], [], ["Fecha", "Precipitación (mm)", "Temp. máx. (°C)",
                                      "Temp. mín. (°C)"]]  # fmt: skip
    rows += [[r.date.to_pydatetime(), *(None if np.isnan(x) else x for x in (r.prcp, r.tmax,
              r.tmin))] for r in DATA.itertuples()]  # fmt: skip
    same(read(workbook(tmp_path / "a.xlsx", rows)))


@pytest.mark.parametrize("year", [1900, 1904])
def test_a_workbook_with_dates_as_numbers(tmp_path, year):
    """A date column formatted as a number, in both of Excel's date systems."""
    from openpyxl.utils.datetime import CALENDAR_MAC_1904, CALENDAR_WINDOWS_1900, to_excel

    epoch = CALENDAR_MAC_1904 if year == 1904 else CALENDAR_WINDOWS_1900
    rows = [["date", "prcp", "tmax", "tmin"]]
    for r in DATA.itertuples():
        values = [None if np.isnan(x) else x for x in (r.prcp, r.tmax, r.tmin)]
        rows.append([to_excel(r.date.to_pydatetime(), epoch=epoch), *values])
    path = workbook(tmp_path / "a.xlsx", rows, epoch=epoch)
    found = guess(open_table(path))
    assert any("stored as numbers" in n for n in found.notes)
    same(read(path))


def monthly_rows(df, step=1, words=("PRCP", "TMAX", "TMIN"), flag="Y"):
    for (year, month), group in df.groupby([df["date"].dt.year, df["date"].dt.month]):
        for word, column in zip(words, ("prcp", "tmax", "tmin"), strict=True):
            values = list(group[column]) + [NAN] * (31 - len(group))
            cells = []
            for x in values:
                cells += ["" if np.isnan(x) else f"{x:.1f}", *[flag] * (step - 1)]
            yield [str(year), str(month), word, *cells]


@pytest.mark.parametrize("step", [1, 2])
def test_a_row_per_month(tmp_path, step):
    names = ["Year", "Month", "Element"]
    for d in range(1, 32):
        names += [f"Day {d}", *[f"Flag {d}"] * (step - 1)]
    lines = [",".join(names), *(",".join(r) for r in monthly_rows(DATA, step))]
    lines.append(",".join(["1961", "1", "SNOW", *["5"] * 31 * step]))  # another element
    path = tmp_path / "a.csv"
    path.write_text("\n".join(lines))
    found = guess(open_table(path))
    assert found.mapping.layout == "monthly" and found.mapping.day_step == step
    assert found.mapping.elements == {"prcp": "PRCP", "tmax": "TMAX", "tmin": "TMIN"}
    same(read(path))


def test_a_row_per_month_of_one_variable(tmp_path):
    lines = ["Month;" + ";".join(str(d) for d in range(1, 32))]
    for (year, month), group in DATA.groupby([DATA["date"].dt.year, DATA["date"].dt.month]):
        values = ["" if np.isnan(x) else f"{x}" for x in group["prcp"]]
        lines.append(f"{year}-{month:02};" + ";".join(values + [""] * (31 - len(values))))
    path = tmp_path / "rain.csv"
    path.write_text("\n".join(lines))
    assert asked(path) == ["variable"]
    df = read(path, variable="prcp")
    pd.testing.assert_series_equal(df["prcp"], DATA["prcp"])
    assert df["tmax"].isna().all()


def test_a_value_on_a_day_the_month_does_not_have(tmp_path):
    lines = ["year,month," + ",".join(str(d) for d in range(1, 32))]
    lines.append("1961,2," + ",".join(["1.0"] * 29 + ["", ""]))
    path = tmp_path / "a.csv"
    path.write_text("\n".join(lines))
    with pytest.raises(ConversionError, match=r"row 2, column '29': a value for 1961-02-29"):
        read(path, variable="prcp")


def test_several_stations(tmp_path):
    other = made(seed=2)
    a = text_file(tmp_path / "a.csv", DATA, [("station", "Alpha"), *BASIC]).read_text()
    b = text_file(tmp_path / "b.csv", other, [("station", "Beta"), *BASIC]).read_text()
    path = tmp_path / "both.csv"
    path.write_text(a + b.split("\n", 1)[1])
    table = open_table(path)
    found = guess(table)
    assert "The file has 2 stations." in found.notes
    stations = convert(table, found.mapping).stations
    same(stations["Alpha"])
    same(stations["Beta"], other)


# ---- dates ---------------------------------------------------------------------------------


@pytest.mark.parametrize(("order", "form"), [("dmy", "%d/%m/%Y"), ("mdy", "%m/%d/%Y")])
def test_the_date_order_is_found_when_a_day_is_past_12(tmp_path, order, form):
    path = text_file(tmp_path / "a.csv", DATA, BASIC, date=form)
    assert guess(open_table(path)).mapping.date_order == order
    same(read(path))


def test_ambiguous_dates_are_refused_until_the_user_chooses(tmp_path):
    few = DATA[DATA["date"].dt.day <= 12].reset_index(drop=True)
    path = text_file(tmp_path / "a.csv", few, BASIC, date="%d/%m/%Y")
    table = open_table(path)
    found = guess(table)
    assert [(q.field, q.options) for q in found.questions] == [("date_order", ("dmy", "mdy"))]
    with pytest.raises(ConversionError, match=r"row 2, column 'Date': '01/01/1961': day/month or"):
        convert(table, found.mapping)
    same(read(path, date_order="dmy"), few)


def test_mixed_date_orders_are_refused(tmp_path):
    path = tmp_path / "a.csv"
    path.write_text("date,prcp\n13/01/1961,1\n01/14/1961,2\n01/15/1961,2\n")
    (question,) = guess(open_table(path)).questions
    assert question.field == "date_order" and "mixes both" in question.message
    with pytest.raises(ConversionError, match=r"row 3, column 'date': '01/14/1961' is not a date"):
        convert(open_table(path), guess(open_table(path), date_order="dmy").mapping)


def test_two_digit_years_need_the_first_year(tmp_path):
    df = made("1998-06-01", "2001-03-31")
    path = text_file(tmp_path / "a.csv", df, BASIC, date="%d.%m.%y")
    assert asked(path) == ["first_year"]
    same(read(path, first_year=1998), df)


def test_dates_swapped_by_the_spreadsheet_are_refused(tmp_path):
    """Day/month dates opened in a month/day Excel: the ones it can read become dates with
    the day and month swapped, the rest stay text."""
    rows = [["date", "prcp", "tmax", "tmin"]]
    for r in DATA.itertuples():
        d = r.date.to_pydatetime()
        cell = dt.datetime(d.year, d.day, d.month) if d.day <= 12 else d.strftime("%d/%m/%Y")
        rows.append([cell, 0.0, 10.0, 5.0])
    table = open_table(workbook(tmp_path / "a.xlsx", rows))
    with pytest.raises(ConversionError, match="probably swapped day and month"):
        convert(table, guess(table).mapping)


def test_text_dates_before_1900_in_a_workbook_are_normal(tmp_path):
    df = made("1899-01-01", "1901-12-31")
    rows = [["date", "prcp", "tmax", "tmin"]]
    for r in df.itertuples():
        d = r.date.to_pydatetime()
        values = [None if np.isnan(x) else x for x in (r.prcp, r.tmax, r.tmin)]
        rows.append([d if d.year >= 1900 else d.strftime("%d/%m/%Y"), *values])
    same(read(workbook(tmp_path / "a.xlsx", rows)), df)


@pytest.mark.parametrize(
    ("cell", "given", "expected"),
    [
        ("1961-01-31", {}, (1961, 1, 31)),
        ("1961/1/31", {}, (1961, 1, 31)),
        ("1961-01-31T00:00:00", {}, (1961, 1, 31)),
        ("1961-01-31 09:00", {}, (1961, 1, 31)),
        ("19610131", {}, (1961, 1, 31)),
        (19610131, {}, (1961, 1, 31)),
        ("31-Jan-1961", {}, (1961, 1, 31)),
        ("31 January 1961", {}, (1961, 1, 31)),
        ("01/02/1961", {"order": "dmy"}, (1961, 2, 1)),
        ("01/02/1961", {"order": "mdy"}, (1961, 1, 2)),
        ("01/02/31", {"order": "dmy", "first_year": 1931}, (1931, 2, 1)),
        ("01/02/30", {"order": "dmy", "first_year": 1931}, (2030, 2, 1)),
        ("61-01-31", {"order": "ymd", "first_year": 1931}, (1961, 1, 31)),
    ],
)
def test_dates(cell, given, expected):
    assert cell_module.date(cell, **given) == dt.date(*expected)


@pytest.mark.parametrize("cell", ["30/02/1961", "Total", "1961", "", None, "0161-01-01", 22282])
def test_not_dates(cell):
    with pytest.raises(cell_module.CellError):
        cell_module.date(cell, order="dmy")


def test_a_line_for_every_day_number(tmp_path):
    """A form with 31 lines a month: an empty 30 February is left out, one with a value is
    an error."""
    path = tmp_path / "a.csv"
    lines = ["year,month,day,prcp", "1961,2,27,1.5", "1961,2,28,0", "1961,2,29,", "1961,2,30,-"]
    path.write_text("\n".join(lines))
    assert len(read(path)) == 2
    path.write_text("\n".join([*lines[:-1], "1961,2,30,2.0"]))
    with pytest.raises(ConversionError, match="1961-02-30 is not a date in the calendar"):
        read(path)


# ---- values --------------------------------------------------------------------------------


def test_blank_cells_are_missing_never_zero(tmp_path):
    path = tmp_path / "a.csv"
    path.write_text("date,prcp,tmax,tmin\n1961-01-01,,, \n1961-01-02,0,10,5\n1961-01-03,1,9\n")
    df = read(path)
    assert df.iloc[0, 1:].isna().all() and np.isnan(df["tmin"][2])
    assert df["prcp"][1] == 0


def test_units(tmp_path):
    path = tmp_path / "a.csv"
    path.write_text("date,rain in inches,tmax_f,tmin (°F)\n1961-01-01,1.5,77,32\n")
    df = read(path)
    assert list(df.iloc[0, 1:]) == [38.1, 25.0, 0.0]
    path.write_text("date,prcp (0.1 mm),tmax (0.1 °C)\n1961-01-01,123,-45\n")
    df = read(path)
    assert (df["prcp"][0], df["tmax"][0]) == (12.3, -4.5)
    path.write_text("date,rain,tmax,tmin\nyyyy-mm-dd,mm,K,K\n1961-01-01,3,298.15,273.15\n")
    df = read(path)
    assert (df["tmax"][0], df["tmin"][0]) == (25.0, 0.0)


def test_units_that_are_not_given_are_asked_for_when_the_values_look_odd(tmp_path):
    df = DATA.assign(tmax=DATA["tmax"] * 1.8 + 32, tmin=DATA["tmin"] * 1.8 + 32)
    names = [("date", "date"), ("rain", "prcp"), ("tmax", "tmax"), ("tmin", "tmin")]
    path = text_file(tmp_path / "f.csv", df, names)
    assert asked(path) == ["temp_unit", "prcp_unit"]  # and so perhaps the rain in inches
    path = text_file(tmp_path / "f.csv", df, [names[0], ("rain (mm)", "prcp"), *names[2:]])
    np.testing.assert_allclose(read(path, temp_unit="F")["tmax"], DATA["tmax"], atol=0.06)
    tenths = DATA.assign(prcp=DATA["prcp"] * 100, tmax=DATA["tmax"] * 10, tmin=DATA["tmin"] * 10)
    path = tmp_path / "t.csv"
    tenths.to_csv(path, index=False, float_format="%.0f")
    assert asked(path) == ["temp_unit", "prcp_unit"]


def test_a_trace_is_asked_for(tmp_path):
    path = tmp_path / "a.csv"
    path.write_text("date,rain (mm)\n1961-01-01,T\n1961-01-02,2.5\n1961-01-03,0\n")
    (question,) = guess(open_table(path)).questions
    assert question.field == "trace" and question.options == ("T",)
    assert list(read(path, trace=("T",), trace_value=0.0)["prcp"]) == [0, 2.5, 0]
    assert np.isnan(read(path, trace=("T",))["prcp"][0])
    path.write_text("date,rain (mm)\n1961-01-01,-1\n1961-01-02,2.5\n1961-01-03,0\n")
    assert asked(path) == ["trace"]
    assert asked(path, missing=("-1",)) == []


def test_a_positive_missing_code_is_asked_for(tmp_path):
    names = [("date", "date"), ("rain", "prcp"), ("tmax", "tmax"), ("tmin", "tmin")]
    path = text_file(tmp_path / "a.csv", DATA, names, missing="999.9")
    assert asked(path) == ["missing"]
    same(read(path, missing=("999.9",)))


def test_a_missing_code_that_is_also_a_value(tmp_path):
    """In tenths of a °C, -99 is -9.9 °C: found in a real file of the Dutch weather service."""
    lines = ["date,tmin (0.1 °C)"]
    days = pd.date_range("1961-01-01", periods=400)
    lines += [f"{d.date()},{-150 + i}" for i, d in enumerate(days)]
    path = tmp_path / "a.csv"
    path.write_text("\n".join(lines))
    table = open_table(path)
    found = guess(table)
    assert found.mapping.missing == () and not found.questions
    assert convert(table, found.mapping).stations[""]["tmin"].isna().sum() == 0
    # Far more often than any other value: ask.
    more = [f"{d.date()},-99" for d in pd.date_range("1963-01-01", periods=40)]
    path.write_text("\n".join(lines + more))
    assert asked(path) == ["missing"]
    # Below every value, but not far below.
    path.write_text("\n".join([lines[0], *(f"{d.date()},{-80 + i}" for i, d in enumerate(days)),
                               "1963-01-01,-99"]))  # fmt: skip
    assert asked(path) == ["missing"]


def test_the_day_a_reading_counts_for(tmp_path):
    """As the Swedish weather service's files: the start and end of each reading, then its
    day, under a page of notes."""
    lines = ["Station;Number", "Alpha;1", "", "From Date Time (UTC);To Date Time (UTC);Day it "
             "counts for;Nederbördsmängd;Quality"]  # fmt: skip
    for d in pd.date_range("1961-01-01", periods=30):
        after = d + pd.Timedelta(days=1)
        lines.append(f"{d.date()} 06:00:01;{after.date()} 06:00:00;{d.date()};0.4;G")
    path = tmp_path / "a.csv"
    path.write_text("\n".join(lines))
    assert guess(open_table(path)).mapping.date == "Day it counts for"
    assert read(path)["date"][0] == pd.Timestamp("1961-01-01")


def test_quoted_numbers_padded_with_spaces(tmp_path):
    """As NOAA's daily summaries."""
    path = tmp_path / "a.csv"
    path.write_text('"DATE","PRCP (mm)"\n"1961-01-01","   20"\n"1961-01-02","    3"\n')
    assert list(read(path)["prcp"]) == [20, 3]


def test_a_long_gap_and_an_empty_column_are_reported(tmp_path):
    path = tmp_path / "a.csv"
    path.write_text("date,rain (mm)\n1961-01-01,1\n1970-01-01,2\n")
    table = open_table(path)
    warnings = convert(table, guess(table).mapping).warnings
    assert warnings == ["no rows between 1961-01-01 and 1970-01-01"]
    path.write_text("date,rain (mm),tmax (°C)\n1961-01-01,1,NA\n1961-01-02,2,NA\n")
    table = open_table(path)
    assert convert(table, guess(table).mapping).warnings == ["no tmax values"]


def test_a_mix_of_decimal_marks_is_asked_for(tmp_path):
    path = tmp_path / "a.csv"
    path.write_text("date;rain\n1961-01-01;1,5\n1961-01-02;2.5\n")
    assert asked(path) == ["decimal"]
    path.write_text("date;rain\n1961-01-01;1,500\n1961-01-02;2\n")
    assert asked(path) == ["decimal"]
    assert read(path, decimal=",")["prcp"][0] == 1.5


def test_a_cell_that_is_not_a_number_is_an_error_with_its_place(tmp_path):
    path = tmp_path / "a.csv"
    path.write_text("notes\n\ndate,rain,tmax\n1961-01-01,0.4*,9\n1961-01-02,1,9\nMean,0.7,9\n")
    with pytest.raises(ConversionError) as caught:
        read(path, header_row=3)
    assert [str(p) for p in caught.value.problems] == [
        "row 4, column 'rain': '0.4*' is not a number",
        "row 6, column 'date': 'Mean' is not a date",
    ]


def test_implausible_values_and_swapped_columns_are_reported(tmp_path):
    path = text_file(tmp_path / "a.csv", DATA, [("date", "date"), ("tmax (°C)", "tmin"),
                                                ("tmin (°C)", "tmax")])  # fmt: skip
    table = open_table(path)
    warnings = convert(table, guess(table).mapping).warnings
    assert any("columns may be swapped" in w for w in warnings)
    path.write_text("date,tmax (°C)\n1961-01-01,451\n1961-01-01,20\n")
    table = open_table(path)
    warnings = convert(table, guess(table).mapping).warnings
    assert any("1 tmax values are not plausible, such as 451 °C" in w for w in warnings)
    assert any("1 dates are given more than once" in w for w in warnings)


# ---- columns -------------------------------------------------------------------------------


def test_two_columns_that_could_be_the_rain(tmp_path):
    path = tmp_path / "a.csv"
    path.write_text("date,rain gauge A,rain gauge B\n1961-01-01,1,2\n1961-01-02,1,2\n")
    (question,) = guess(open_table(path)).questions
    assert question.field == "prcp" and question.options == ("rain gauge A", "rain gauge B")
    assert list(read(path, prcp="rain gauge B")["prcp"]) == [2, 2]


def test_no_variable_is_found(tmp_path):
    path = tmp_path / "a.csv"
    path.write_text("date,one,two\n1961-01-01,1,2\n1961-01-02,1,2\n")
    assert asked(path) == ["prcp"]


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"prcp": "rain"}, "give the date column"),
        ({"date": "date"}, "give at least one of the prcp"),
        ({"date": "date", "prcp": "date"}, "used twice"),
        ({"date": "date", "prcp": "rain", "prcp_unit": "feet"}, "prcp_unit is 'feet'"),
        ({"layout": "monthly", "year": 1, "month": 2}, "give the column of day 1"),
        ({"layout": "monthly", "year": 1, "month": 2, "day_1": 3}, "say what the rows hold"),
    ],
)
def test_a_mapping_that_is_not_complete(settings, message):
    with pytest.raises(MappingError, match=message):
        Mapping(**settings).check()


def test_a_saved_mapping_finds_the_header_where_it_is(tmp_path):
    """Files of one layout, with more or fewer notes above the names."""
    first = text_file(tmp_path / "a.csv", DATA, BASIC, above=["note"], date="%d/%m/%Y")
    mapping = guess(open_table(first)).mapping
    mapping.save(tmp_path / "m.json")
    loaded = Mapping.load(tmp_path / "m.json")
    assert loaded == mapping
    other = made(seed=3)
    second = text_file(tmp_path / "b.csv", other, BASIC, above=["n", "n", "n"], date="%d/%m/%Y")
    conversion = convert(open_table(second), loaded)
    same(conversion.stations[""], other)
    assert conversion.mapping.header_row == 4
    third = text_file(tmp_path / "c.csv", other, [("When", "date"), *BASIC[1:]])
    with pytest.raises(MappingError, match="no column named 'Date'"):
        convert(open_table(third), loaded)


@pytest.mark.parametrize(
    "text", ["{", "[]", '{"nope": 1}', '{"header_row": "2"}', '{"missing": "NA"}']
)
def test_a_damaged_mapping_file(tmp_path, text):
    (tmp_path / "m.json").write_text(text)
    with pytest.raises(MappingError, match="m.json"):
        Mapping.load(tmp_path / "m.json")


# ---- files ---------------------------------------------------------------------------------


def test_files_that_are_not_tables(tmp_path):
    path = tmp_path / "a.xls"
    path.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(100))
    with pytest.raises(TableError, match="old Excel file"):
        open_table(path)
    path.write_bytes(b"\x89PNG\x00\x00")
    with pytest.raises(TableError, match="not a text file"):
        open_table(path)
    path.write_text("\n<!DOCTYPE html><html></html>")
    with pytest.raises(TableError, match="a web page"):
        open_table(path)
    path.write_text("\n \n")
    with pytest.raises(TableError, match="is empty"):
        open_table(path)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("a.txt", "x")
    with pytest.raises(TableError, match="a zip file, not an .xlsx"):
        open_table(path)


def test_a_workbook_that_unpacks_to_too_much(tmp_path):
    path = workbook(tmp_path / "a.xlsx", [["date", "prcp"], ["1961-01-01", 1.0]])
    with zipfile.ZipFile(path, "a", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/bomb.xml", bytes(2 * 1024 * 1024))
    with pytest.raises(TableError, match="larger than 1 MB when unpacked"):
        open_table(path, max_bytes=1024 * 1024)
    text = tmp_path / "a.csv"
    text.write_bytes(b"1" * (2 * 1024 * 1024))
    with pytest.raises(TableError, match="larger than 1 MB"):
        open_table(text, max_bytes=1024 * 1024)


def test_encodings(tmp_path):
    path = tmp_path / "a.csv"
    for encoding in ("utf-8-sig", "cp1252", "utf-16"):
        path.write_text("date,tmax (°C)\n1961-01-01,20\n", encoding=encoding)
        table = open_table(path)
        assert table.rows[0][1] == "tmax (°C)"


def test_the_sheet_is_asked_for(tmp_path):
    rows = [["date", "prcp"], [dt.datetime(1961, 1, 1), 1.0]]
    path = workbook(tmp_path / "a.xlsx", rows, "1961", more={"1962": rows, "Empty": []})
    (question,) = [q for q in guess(open_table(path)).questions if q.field == "sheet"]
    assert question.options == ("1961", "1962")
    assert len(read(path, sheet="1962")) == 1
    with pytest.raises(TableError, match="no sheet 'x'"):
        open_table(path, "x")


# ---- files that were once read wrongly without a word ----------------------------------------


def lines(path, *rows):
    path.write_text("\n".join(rows) + "\n")
    return path


SERIES = pd.date_range("1961-01-01", periods=400)


def test_a_blank_value_between_spaces_is_refused(tmp_path):
    """The values after it would move one column to the left."""
    path = lines(tmp_path / "a.txt", "Year Mon Day Rain Tmax Tmin", "1961 1 1 0.2 27.0 18.0",
                 "1961 1 2      27.8 18.8", "1961 1 3 0.0 26.0 17.0")  # fmt: skip
    with pytest.raises(ConversionError, match="row 3, the whole row: 5 values, where the others"):
        read(path)


def test_names_with_spaces_between_spaces_are_not_used(tmp_path):
    path = lines(tmp_path / "a.txt", "Year Month Day Rain (mm) Tmax (C) Tmin (C)",
                 "1961 1 1 0.2 27.0 18.0", "1961 1 2 0.0 26.0 17.0")  # fmt: skip
    found = guess(open_table(path))
    assert {q.field for q in found.questions} == {"date", "prcp"}
    assert any("The names in row 1 were not used" in n for n in found.notes)
    df = read(path, year=1, month=2, day=3, prcp=4, tmax=5, tmin=6)
    assert list(df["tmin"]) == [18, 17]


def test_decimal_commas_that_split_the_values_are_refused(tmp_path):
    path = lines(tmp_path / "a.csv", "Date,Rain (mm),Tmax (C),Tmin (C)",
                 "1961-01-01,0,0,21,8,12,8", "1961-01-02,1,5,20,1,11,0")  # fmt: skip
    with pytest.raises(ConversionError, match="row 2, the whole row: 7 values for 4 columns"):
        read(path)


@pytest.mark.parametrize("given", [{}, {"header_row": 1}])
@pytest.mark.parametrize("absent", ["", "NA"])
def test_compact_dates_before_the_temperatures_start(tmp_path, given, absent):
    rows = [f"{d:%Y%m%d},1.0," + (f"{absent},{absent}" if i < 100 else "20.0,10.0")
            for i, d in enumerate(SERIES)]  # fmt: skip
    path = lines(tmp_path / "a.csv", "Date,Rain (mm),Tmax (C),Tmin (C)", *rows)
    df = read(path, **given)
    assert len(df) == 400 and df["tmax"].isna().sum() == 100


@pytest.mark.parametrize(
    ("name", "unit"),
    [
        ("Rain in 24h", None), ("Niederschlag in l/m²", "mm"), ("Rain (in)", "in"),
        ("Rain, in", "in"), ("Precipitación (pulgadas)", "in"), ("Rain (mm x 10)", "0.1mm"),
        ("Rain (mm/10)", "0.1mm"), ("Rain (0.1mm)", "0.1mm"), ("Rain (tenths of mm)", "0.1mm"),
        ("Rain (0.01 in)", "0.01in"), ("Rain (hundredths of inches)", "0.01in"),
        ("Rain (0.01 mm)", "?"), ("PRCP_mm", "mm"), ("Rain (mm)", "mm"), ("Rain", None),
    ],
)  # fmt: skip
def test_rain_units_in_names(name, unit):
    from climpact.tabular.guess import _unit
    from climpact.tabular.rows import plain

    assert _unit(plain(name), "prcp") == unit


@pytest.mark.parametrize(
    ("name", "unit"),
    [
        ("Tmax (0.1 degrees Celsius)", "0.1C"), ("Tmax (0.1 degrees C)", "0.1C"),
        ("Tmax (1/10 degree C)", "0.1C"), ("Tmax (°C x 10)", "0.1C"), ("Tmax (°C/10)", "0.1C"),
        ("Tmax (°C)", "C"), ("Maximum temperature (Degree C)", "C"), ("tmax_f", "F"),
        ("Tmax (0.1 °F)", "?"), ("Tmax [K]", "K"), ("Tmax", None), ("Tmax 2m (°C)", "C"),
    ],
)  # fmt: skip
def test_temperature_units_in_names(name, unit):
    from climpact.tabular.guess import _unit
    from climpact.tabular.rows import plain

    assert _unit(plain(name), "tmax") == unit


def test_an_unknown_unit_is_asked_for(tmp_path):
    path = lines(tmp_path / "a.csv", "date,rain (0.01 mm)", "1961-01-01,120", "1961-01-02,0")
    assert asked(path) == ["prcp_unit"]


@pytest.mark.parametrize("code", ["99.9", "999.9", "99"])
def test_a_rain_code_below_the_wettest_day_is_asked_for(tmp_path, code):
    rng = np.random.default_rng(4)
    rows = [f"{d.date()},{code if i % 10 == 0 else round(rng.gamma(0.8, 9), 1)}"
            for i, d in enumerate(SERIES)]  # fmt: skip
    path = lines(tmp_path / "a.csv", "date,rain (mm)", *rows, "1962-03-01,130.2")
    assert asked(path) == ["missing"]


def test_a_code_in_one_variable_and_a_value_in_another(tmp_path):
    rows = [f"{d.date()},{-99 if i % 25 == 0 else 1},{-150 + i}" for i, d in enumerate(SERIES)]
    path = lines(tmp_path / "a.csv", "date,rain (mm),tmin (0.1 °C)", *rows)
    found = guess(open_table(path))
    assert found.mapping.missing == ("prcp=-99",) and not found.questions
    df = read(path)
    assert df["prcp"].isna().sum() == 16 and df["tmin"].isna().sum() == 0


def test_two_digit_years_first_or_last(tmp_path):
    days = pd.date_range("2001-01-01", "2001-01-12")
    path = lines(tmp_path / "a.csv", "date,rain (mm)", *(f"{d:%y/%m/%d},1" for d in days))
    questions = {q.field: q.options for q in guess(open_table(path)).questions}
    assert questions["date_order"] == ("dmy", "mdy", "ymd") and "first_year" in questions
    assert list(read(path, date_order="ymd", first_year=2001)["date"]) == list(days)
    path = lines(tmp_path / "b.csv", "date,rain (mm)", *(f"{d:%y/%m/%d},1" for d in SERIES))
    assert list(read(path, first_year=1961)["date"]) == list(SERIES)
    path = lines(tmp_path / "c.csv", "year,month,day,rain (mm)", "61,Jan,1,2", "61,Feb,1,0")
    assert asked(path) == ["first_year"]
    assert list(read(path, first_year=1931)["date"].dt.month) == [1, 2]


def test_a_station_number_is_not_an_element(tmp_path):
    names = "Station,Year,Month," + ",".join(str(d) for d in range(1, 32))
    rows = [f"{s},1961,1," + ",".join(["20.0"] * 31) for s in range(1, 9) for _ in range(1)]
    path = lines(tmp_path / "a.csv", names, *rows)
    assert asked(path) == ["variable"]
    table = open_table(path)
    stations = convert(table, guess(table, variable="tmax").mapping).stations
    assert list(stations) == [str(s) for s in range(1, 9)]


def test_a_saved_mapping_never_skips_data(tmp_path):
    """The first file has a row of units under the names, the second doesn't."""
    first = lines(tmp_path / "a.csv", "date,rain", "yyyy-mm-dd,mm", "1961-01-01,1", "1961-01-02,2")
    second = lines(tmp_path / "b.csv", "date,rain", "1961-01-01,1", "1961-01-02,2")
    mapping = guess(open_table(first)).mapping
    assert mapping.first_row == 3
    assert len(convert(open_table(second), mapping).stations[""]) == 2
    mapping = Mapping(first_row=3, date=1, prcp=2)
    with pytest.raises(MappingError, match="row 2 holds data, but the mapping starts at row 3"):
        convert(open_table(second), mapping)


def test_two_columns_when_one_has_the_exact_name(tmp_path):
    path = lines(tmp_path / "a.csv", "date,Rain (mm),Snow (cm),Total Precipitation (mm)",
                 "1961-01-01,1,2,3")  # fmt: skip
    assert asked(path) == ["prcp"]
    path = lines(tmp_path / "a.csv", "date,Max (C),Min (C),Grass min temp (C)", "1961-01-01,9,2,1")
    found = guess(open_table(path)).mapping
    assert (found.tmax, found.tmin) == ("Max (C)", "Min (C)")


def test_a_time_of_day_is_reported(tmp_path):
    path = lines(tmp_path / "a.csv", "date,rain (mm)", "1960-12-31T23:00:00Z,1",
                 "1961-01-01T23:00:00Z,2")  # fmt: skip
    table = open_table(path)
    (warning,) = convert(table, guess(table).mapping).warnings
    assert "'1960-12-31T23:00:00Z' in row 2 is read as 1960-12-31" in warning
    assert table_day(tmp_path, dt.datetime(1961, 1, 1, 23, 59, 59, 999000)) == "1961-01-02"


def table_day(tmp_path, cell) -> str:
    return str(open_table(workbook(tmp_path / "d.xlsx", [["date"], [cell]])).rows[1][0].date())


def test_a_quotation_mark_left_open_is_refused(tmp_path):
    rows = [f"{d.date()},1.0,{chr(34) if i in (5, 100) else ''}" for i, d in enumerate(SERIES)]
    path = lines(tmp_path / "a.csv", "date,rain (mm),notes", *rows)
    with pytest.raises(TableError, match="a quotation mark in line 7 is not closed until line 102"):
        open_table(path)


def test_nil_rain_is_asked_for(tmp_path):
    path = lines(tmp_path / "a.csv", "date,rain (mm)", "1961-01-01,Nil", "1961-01-02,2")
    assert asked(path) == ["trace"]


def test_tenths_in_the_notes(tmp_path):
    """As ECA&D's files: the unit is only in the notes at the top."""
    path = lines(tmp_path / "a.txt", "RR : precipitation amount in 0.1 mm", "", "DATE, RR",
                 "19610101, 12", "19610102, 0")  # fmt: skip
    assert asked(path) == ["prcp_unit"]


def test_temperatures_that_start_late_are_found(tmp_path):
    days = pd.date_range("1961-01-01", periods=2500)
    rows = [f"{d.date()},1.0,{'' if i < 2300 else '20.0'}" for i, d in enumerate(days)]
    path = lines(tmp_path / "a.csv", "date,rain (mm),tmax (C)", *rows)
    assert read(path)["tmax"].count() == 200


# ---- good files that were once refused -------------------------------------------------------


def test_spaces_decimal_commas_and_one_date_column(tmp_path):
    path = lines(tmp_path / "a.txt", "1961-01-01 0,0 21,8 12,8", "1961-01-02 1,5 20,1 11,0")
    df = read(path, date=1, prcp=2, tmax=3, tmin=4)
    assert list(df["tmin"]) == [12.8, 11.0]


def test_notes_under_the_data(tmp_path):
    path = lines(tmp_path / "a.csv", "date,rain (mm)", "1961-01-01,1", "1961-01-02,2", "",
                 "Source: the weather service,")  # fmt: skip
    table = open_table(path)
    conversion = convert(table, guess(table).mapping)
    assert len(conversion.stations[""]) == 2
    assert conversion.warnings == [
        "notes under the data were left out, from row 5: 'Source: the weather service'"
    ]


def test_the_station_only_on_its_first_row(tmp_path):
    rows = [["Station", "date", "rain (mm)"], ["Alpha", dt.datetime(1961, 1, 1), 1.0],
            [None, dt.datetime(1961, 1, 2), 2.0]]  # fmt: skip
    table = open_table(workbook(tmp_path / "a.xlsx", rows))
    assert len(convert(table, guess(table).mapping).stations["Alpha"]) == 2


def test_days_that_do_not_exist_with_a_missing_code(tmp_path):
    path = lines(tmp_path / "a.csv", "date,rain (mm)", "19610228,1", "19610229,-99.9",
                 "19610230,-99.9", "19610301,2")  # fmt: skip
    assert len(read(path)) == 2


def test_old_line_ends(tmp_path):
    path = tmp_path / "a.csv"
    path.write_bytes(b"date,rain (mm)\r1961-01-01,1\r1961-01-02,2\r")
    assert len(read(path)) == 2
    path.write_bytes(b"date,rain (mm)\r\n1961-01-01,1\r\n1961-01-02,2\r\n\x1a")
    assert len(read(path)) == 2


def test_damaged_files_give_a_message(tmp_path):
    path = lines(tmp_path / "a.csv", "date,rain (mm)", "1961-01-01,1")
    with pytest.raises(MappingError, match="no row 99"):
        guess(open_table(path), header_row=99)
    book = workbook(tmp_path / "a.xlsx", [["date", "prcp"], *([i, 1.0] for i in range(3000))])
    with zipfile.ZipFile(book) as z:
        info = z.getinfo("xl/worksheets/sheet1.xml")
    data = bytearray(book.read_bytes())
    start = info.header_offset + 200
    data[start : start + 400] = bytes(400)
    book.write_bytes(bytes(data))
    with pytest.raises(TableError, match="can't be read"):
        open_table(book)


# ---- the command ---------------------------------------------------------------------------


def test_convert_command(tmp_path, capsys):
    path = text_file(tmp_path / "sydney.csv", DATA, BASIC, date="%d/%m/%Y")
    assert main(["convert", str(path)]) == 0
    assert "Nothing written" in capsys.readouterr().out
    out, mapping = tmp_path / "out", tmp_path / "m.json"
    assert main(["convert", str(path), "--out", str(out), "--save-mapping", str(mapping)]) == 0
    assert "date: 'Date', dmy" in capsys.readouterr().out
    same(read_station_file(out / "sydney.txt"))
    record = json.loads((out / "sydney.conversion.json").read_text())
    (source,) = record["sources"]
    assert source["file"] == "sydney.csv" and len(source["sha256"]) == 64
    assert source["mapping"]["date_order"] == "dmy"
    assert Mapping.from_dict(source["mapping"]) == Mapping.load(mapping)

    # The saved mapping on many files.
    others = {name: made(seed=i) for i, name in enumerate(("perth", "hobart"), start=5)}
    files = [str(text_file(tmp_path / f"{n}.csv", df, BASIC, date="%d/%m/%Y"))
             for n, df in others.items()]  # fmt: skip
    assert main(["convert", *files, "--mapping", str(mapping), "--out", str(out)]) == 0
    for name, df in others.items():
        same(read_station_file(out / f"{name}.txt"), df)


def test_convert_command_asks(tmp_path, capsys):
    path = tmp_path / "a.csv"
    path.write_text("date,rain (mm)\n01/02/1961,T\n02/02/1961,1\n")
    out = tmp_path / "out"
    assert main(["convert", str(path), "--out", str(out)]) == 1
    err = capsys.readouterr().err
    assert "--date-order with one of: dmy, mdy" in err and "--trace CODE --trace-value 0" in err
    assert not out.exists()
    answers = ["--date-order", "dmy", "--trace", "T", "--trace-value", "0"]
    assert main(["convert", str(path), "--out", str(out), *answers]) == 0
    assert (out / "a.txt").read_text() == "1961 2 1 0.0 -99.9 -99.9\n1961 2 2 1.0 -99.9 -99.9\n"


def test_convert_command_keeps_stations_and_sheets_apart(tmp_path, capsys):
    out = tmp_path / "out"
    path = lines(tmp_path / "a.csv", "station,date,rain (mm)", *(
        f"{s},{d.date()},1" for s in ("Perth", "PERTH") for d in SERIES[:9]))  # fmt: skip
    assert main(["convert", str(path), "--out", str(out)]) == 1
    assert "would share the file" in capsys.readouterr().err and not out.exists()
    assert main(["convert", str(path), "--out", str(out), "--name", "x"]) == 1
    assert "--name is for one station" in capsys.readouterr().err

    rows = [["date", "rain (mm)"], [dt.datetime(1961, 1, 1), 1.0], [dt.datetime(1961, 1, 2), 1.0]]
    one, mapping = workbook(tmp_path / "one.xlsx", rows, "A"), tmp_path / "m.json"
    assert main(["convert", str(one), "--save-mapping", str(mapping)]) == 0
    two = workbook(tmp_path / "two.xlsx", rows, "A", more={"B": rows})
    assert main(["convert", str(two), "--mapping", str(mapping)]) == 1
    assert "several sheets (A, B): give --sheet" in capsys.readouterr().err
    assert main(["convert", str(two), "--mapping", str(mapping), "--sheet", "B"]) == 0


def test_combine_when_one_file_names_the_station(tmp_path):
    a = lines(tmp_path / "a.csv", "station,date,rain (mm)", "Perth,1961-01-01,1")
    b = lines(tmp_path / "b.csv", "date,tmax (C)", "1961-01-01,30")
    out = tmp_path / "out"
    assert main(["convert", str(a), str(b), "--combine", "--out", str(out)]) == 0
    assert (out / "Perth.txt").read_text() == "1961 1 1 1.0 30.0 -99.9\n"
    assert len(json.loads((out / "Perth.conversion.json").read_text())["sources"]) == 2


def test_missing_codes_with_a_comma_on_the_command_line(tmp_path):
    path = lines(tmp_path / "a.csv", "date;rain (mm)", "1961-01-01;-99,9", "1961-01-02;9,0")
    out = tmp_path / "out"
    assert main(["convert", str(path), "--out", str(out), "--missing=-99,9"]) == 0
    assert (out / "a.txt").read_text().splitlines()[1] == "1961 1 2 9.0 -99.9 -99.9"


def test_convert_command_combines_and_refuses(tmp_path, capsys):
    parts = []
    for name, columns in {"rain": BASIC[:2], "temp": [BASIC[0], *BASIC[2:]]}.items():
        parts.append(str(text_file(tmp_path / f"{name}.csv", DATA, columns)))
    out = tmp_path / "out"
    assert main(["convert", *parts, "--out", str(out), "--name", "x"]) == 1
    assert "--combine" in capsys.readouterr().err
    assert main(["convert", *parts, "--out", str(out), "--name", "x", "--combine"]) == 0
    same(read_station_file(out / "x.txt"))
    # Never over the file it read.
    write_station_file(DATA, tmp_path / "x.txt")
    columns = ["--year=1", "--month=2", "--day=3", "--prcp=4", "--tmax=5", "--tmin=6"]
    assert main(["convert", str(tmp_path / "x.txt"), "--out", str(tmp_path), *columns]) == 1
    assert "is an input file" in capsys.readouterr().err


def test_every_unit_is_converted():
    ten_mm = {"mm": 10, "0.1mm": 100, "cm": 1, "in": 10 / 25.4, "0.01in": 1000 / 25.4}
    assert set(ten_mm) == set(PRCP_UNITS)
    assert {unit: to_mm(value, unit) for unit, value in ten_mm.items()} == dict.fromkeys(ten_mm, 10)
    warm = {"C": 25, "0.1C": 250, "F": 77, "K": 298.15}
    assert set(warm) == set(TEMP_UNITS)
    assert {unit: to_celsius(value, unit) for unit, value in warm.items()} == dict.fromkeys(
        warm, 25
    )


# ---- for a program that shows how a file is read (#396) -----------------------------------


def test_spaces_with_quoted_cells(tmp_path):
    """As R's write.table writes them."""
    path = text_file(
        tmp_path / "a.txt",
        DATA,
        [('"Date"', "date"), ('"Rain mm"', "prcp"), ('"Max temp"', "tmax"), ('"Min temp"', "tmin")],
        sep=" ",
        missing="NA",
        date='"%Y-%m-%d"',
    )
    same(read(path))


def test_spaces_and_mixed_decimal_marks_are_asked_about(tmp_path):
    path = lines(tmp_path / "a.txt", "Date Rain Tmax", *(
        f"{d:02}/01/1961 {'1,2' if d % 2 else '1.2'} 25,1" for d in range(1, 29)
    ))  # fmt: skip
    assert asked(path) == ["decimal"]


def facts(path, **given):
    found = guess(open_table(path), **given)
    return found, {q.field: q.facts for q in found.questions}


def test_questions_and_reasons_say_what_they_are_about(tmp_path):
    path = lines(
        tmp_path / "a.csv",
        "Taree Airport",
        "Date;Rain (mm);Max temp;Min temp",
        *(f"{d:02}/01/1961;{'T' if d == 9 else '1,5'};25,1;{-999 if d == 4 else 9}"
          for d in range(1, 21)),
    )  # fmt: skip
    found, asked_about = facts(path)
    assert asked_about == {"trace": {"codes": {"T": 1}, "rows": {"T": 11}}}
    why = {name: (r.kind, r.facts) for name, r in found.reasons.items()}
    assert why["date"] == ("name", {"form": "order"})
    assert why["date_order"] == ("cell", {"text": "13/01/1961", "row": 15})
    assert why["decimal"] == ("cell", {"text": "1,5", "row": 3})
    assert why["prcp_unit"] == ("name", {})
    assert why["temp_unit"] == ("assumed", {"typical": 25.1, "variable": "tmax"})
    assert why["missing"] == ("assumed", {"codes": {"-999": 1}})
    # Until it is answered, the code counts as missing.
    assert found.tentative().missing == ("-999", "T")
    assert guess(open_table(path), temp_unit="F").reasons["temp_unit"].kind == "given"


def test_facts_of_the_other_questions(tmp_path):
    ambiguous = lines(tmp_path / "a.csv", "date,rain", *(f"03/0{m}/2011,1" for m in range(3, 9)))
    found, asked_about = facts(ambiguous)
    assert asked_about["date_order"] == {
        "example": "03/04/2011", "row": 3, "parts": (3, 4, 2011),
    }  # fmt: skip
    assert found.tentative() is None
    doubtful = lines(tmp_path / "b.csv", "date,rain (mm)", *(
        f"1961-01-{d:02},{99.9 if d > 25 else d}" for d in range(1, 32)
    ))  # fmt: skip
    found, asked_about = facts(doubtful)
    assert asked_about["missing"] == {"codes": {"99.9": 6}, "known": (), "rows": {"99.9": 27}}


def test_columns_taken_away_are_asked_for(tmp_path):
    path = lines(tmp_path / "a.csv", "date,rain", "1961-01-01,1", "1961-01-02,1")
    assert asked(path, date=None) == ["date"]
    assert asked(path, prcp=None) == ["prcp"]
    # Without names, notes above are still not data.
    noted = lines(tmp_path / "b.csv", "a note,", "date,rain", "1961-01-01,1", "1961-01-02,1")
    assert guess(open_table(noted), header_row=None, date=1, prcp=2).mapping.first_row == 3


def test_problems_have_their_parts(tmp_path):
    good = [f"1960-01-{d:02},1" for d in range(1, 5)]
    path = lines(tmp_path / "a.csv", "date,rain (mm)", *good, "1961-01-01,see note", ",2",
                 "1961-02-30,3", "1961-01-04,4")  # fmt: skip
    table = open_table(path)
    found = attempt(table, guess(table).mapping)
    parts = [(p.row, p.name, p.kind, p.cell) for p in found.error.problems]
    assert parts == [
        (6, "rain (mm)", "number", "see note"),
        (7, "date", "no_date", ""),
        (8, "date", "calendar", "1961-02-30"),
    ]
    # What could be read is there to show.
    rows = found.conversion.stations[""][4:]
    assert [d.day for d in rows["date"]] == [1, 4]
    assert [str(x) for x in rows["prcp"]] == ["nan", "4.0"]


def states(row) -> dict:
    return {name: read.text or read.state for name, read in row.reads.items()}


def test_the_preview_has_the_rows_that_prove_something(tmp_path):
    path = lines(
        tmp_path / "a.csv",
        "Two stations",
        "Station,Date,Rain (in),TMAX (F)",
        *(f"Taree,{d:02}/01/1961,{'T' if d == 9 else 1},{'M' if d == 12 else 77}"
          for d in range(1, 21)),
        "Grafton,01/01/1961,0.5,see note",
    )  # fmt: skip
    table = open_table(path)
    found = guess(table)
    problems = attempt(table, found.tentative()).error.problems
    shown = preview(table, found, problems)
    assert [(r.kind, r.number) for r in shown.rows] == [
        ("note", 1), ("names", 2), ("data", 3), ("data", 4), ("data", 5), ("gap", 0),
        ("data", 11), ("data", 14), ("data", 15), ("data", 22), ("data", 23),
    ]  # fmt: skip
    assert shown.proofs == [
        ("code", "T", 11), ("code", "M", 14), ("date_order", "13/01/1961", 15),
        ("station", "Grafton", 23), ("problem", "", 23),
    ]  # fmt: skip
    rows = {r.number: r for r in shown.rows}
    assert states(rows[3]) == {
        "station": "Taree", "date": "1961-01-01", "prcp": "25.4", "tmax": "25.0", "tmin": "none",
    }  # fmt: skip
    assert states(rows[11])["prcp"] == "open" and rows[11].marks == ["", "", "open", ""]
    assert states(rows[14])["tmax"] == "missing"
    assert states(rows[23])["tmax"] == "problem" and rows[23].marks[3] == "problem"
    # The answer closes the question.
    answered = guess(table, trace=("T",), trace_value=0.0)
    row = next(r for r in preview(table, answered).rows if r.number == 11)
    assert states(row)["prcp"] == "0.0"


def test_the_preview_of_unsettled_dates_and_columns(tmp_path):
    path = lines(tmp_path / "a.csv", "date,rain", "03/04/2011,1", "05/04/2011,")
    table = open_table(path)
    row = preview(table, guess(table)).rows[1]
    assert states(row) == {"date": "open", "prcp": "1.0", "tmax": "none", "tmin": "none"}
    assert row.marks == ["open", ""]
    row = preview(table, guess(table, date=None, prcp=None)).rows[1]
    assert set(states(row).values()) == {"open"}


def test_the_preview_of_a_row_per_month(tmp_path):
    path = workbook(
        tmp_path / "a.xlsx", [["Year", "Month", "Element", *range(1, 32)], *monthly_rows(DATA)]
    )
    table = open_table(path)
    shown = preview(table, guess(table))
    assert [r.kind for r in shown.rows] == ["names"] + ["data"] * 6
    assert shown.days[2] is None and len(shown.days) == 5
    first = DATA.iloc[1]
    assert shown.days[1]["date"].text == "1961-01-02"
    for v in ("prcp", "tmax", "tmin"):
        read_as = shown.days[1][v]
        assert read_as.text == f"{first[v]:.1f}" or read_as.state == "missing"


def test_two_files_with_a_value_for_the_same_day(tmp_path):
    parts = []
    for name, rows in {
        "a": ("1961-01-01,1", "1961-01-02,2"),
        "b": ("1961-01-02,7", "1961-01-03,3"),
    }.items():
        table = open_table(lines(tmp_path / f"{name}.csv", "date,rain (mm)", *rows))
        parts.append(convert(table, guess(table).mapping))
    with pytest.raises(CombineError) as caught:
        combine(parts)
    exc = caught.value
    assert (exc.kind, exc.variable, exc.day) == ("clash", "prcp", dt.date(1961, 1, 2))
    assert list(combine(parts, prefer=0)[""]["prcp"]) == [1, 2, 3]
    assert list(combine(parts, prefer=1)[""]["prcp"]) == [1, 7, 3]


def test_errors_and_warnings_have_a_kind(tmp_path):
    (tmp_path / "old.xls").write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 100)
    with pytest.raises(TableError) as caught:
        open_table(tmp_path / "old.xls")
    assert caught.value.kind == "old_excel"
    with pytest.raises(MappingError) as caught:
        guess(open_table(lines(tmp_path / "a.txt", "Dear all,", "no data here")))
    assert caught.value.kind == "no_data"
    path = lines(tmp_path / "b.csv", "date,rain (mm)", "1961-01-01,1", "1961-01-02,5000",
                 "1963-01-01,1", "1963-01-02,1", "end of file,")  # fmt: skip
    table = open_table(path)
    warnings = convert(table, guess(table).mapping).warnings
    assert [(w.kind, w.facts) for w in warnings] == [
        ("notes", {"row": 6, "text": "end of file"}),
        ("gap", {"station": "", "before": "1961-01-02", "after": "1963-01-01"}),
        ("implausible", {"station": "", "variable": "prcp", "count": 1, "worst": 5000.0}),
    ]
    assert json.loads(json.dumps(warnings))[0].startswith("notes under the data")


@pytest.mark.parametrize(
    "name, role, variable, unit",
    [
        ("Rainfall (mm)", "prcp", "prcp", "mm"),
        ("Precip (in)", "prcp", "prcp", "in"),
        ("TMAX (F)", "tmax", "tmax", "F"),
        ("Minimum temperature", "tmin", "tmin", None),
        ("Date", "date", "prcp", None),
        ("Observer", None, "prcp", None),
    ],
)
def test_what_a_columns_name_says(name, role, variable, unit):
    assert (column_role(name), column_unit(name, variable)) == (role, unit)


def test_equal_cells_are_one_object_and_keep_their_type(tmp_path):
    """A large table fits in memory (#396), and 1 and 1.0 still show as they are."""
    path = tmp_path / "a.csv"
    path.write_text("Date;Rain\r\n1961-01-01;12.5\r\n\r\n1961-01-02;12.5", newline="")
    rows = open_table(path).rows
    assert rows == [["Date", "Rain"], ["1961-01-01", "12.5"], [], ["1961-01-02", "12.5"]]
    assert rows[1][1] is rows[3][1]
    workbook(tmp_path / "a.xlsx", [["Station", "Rain"], [1, 1.5], [1, 1]])
    assert [type(c) for c in open_table(tmp_path / "a.xlsx").rows[2]] == [int, int]
