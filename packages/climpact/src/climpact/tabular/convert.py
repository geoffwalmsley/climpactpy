"""Apply a mapping to a table, strictly."""

from __future__ import annotations

import calendar
import datetime as dt
import math
from array import array
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from climpact.io.station import MISSING_VALUE
from climpact.tabular import cells
from climpact.tabular.cells import CellError, NoSuchDay
from climpact.tabular.mapping import VARIABLES, Column, Mapping, MappingError
from climpact.tabular.rows import after_header, before_notes, filled, has_hour, is_data
from climpact.tabular.table import WHITESPACE, Cell, Table, is_blank

MAX_PROBLEMS = 20  # listed in one error
HEADER_SEARCH = 100  # rows looked through for a saved mapping's column names

# Values outside these are reported, not changed: more likely a unit or a code than weather.
PLAUSIBLE = {"prcp": (0.0, 2000.0), "tmax": (-90.0, 60.0), "tmin": (-90.0, 60.0)}


@dataclass(frozen=True)
class Problem:
    """A cell that can't be read, where the user's program shows it.

    ``kind``, ``cell`` (its text) and ``name`` (the column's) say the same as ``message`` and
    ``column`` for a program that words it itself: a kind of :class:`CellError`, or
    ``width`` (cells that don't line up with the columns), ``mixed_dates``, ``no_date``,
    ``no_station``, ``no_such_day`` (a value for one) or ``twice`` (a month is)."""

    row: int
    column: str
    message: str
    kind: str = ""
    cell: str = ""
    name: str = ""
    index: int | None = None  # the column, from 0; None: the whole row

    def __str__(self) -> str:
        return f"row {self.row}, {self.column}: {self.message}"


class ConversionError(ValueError):
    """Some cells can't be read. ``problems`` has the first of them, ``count`` how many."""

    def __init__(self, name: str, problems: list[Problem], count: int):
        self.name, self.problems, self.count = name, problems, count
        lines = [str(p) for p in problems]
        if count > len(problems):
            lines.append(f"... and {count - len(problems)} more")
        super().__init__("\n".join([f"{name}: {count} cells can't be read", *lines]))


@dataclass
class Conversion:
    """The stations of a table: each one's rows in date order (``date``, ``prcp``,
    ``tmax``, ``tmin``; mm and °C; NaN for missing), as
    :func:`climpact.io.station.read_station_file` returns them."""

    stations: dict[str, pd.DataFrame]  # by the station column's text; "" without one
    mapping: Mapping
    warnings: list[Remark] = field(default_factory=list)


@dataclass
class Attempt:
    """What could be read of a table, and what could not."""

    conversion: Conversion | None  # None: nothing
    error: ConversionError | None


class CombineError(ValueError):
    """The files don't fit together. ``kind`` is ``stations`` (only some name theirs),
    ``twice`` (a day is in one file twice) or ``clash`` (two files have a value for the same
    ``day`` and ``variable``: say which file to use)."""

    def __init__(self, message: str, kind: str, station="", day=None, variable=None):
        super().__init__(message)
        self.kind, self.station, self.day, self.variable = kind, station, day, variable


class Remark(str):
    """A warning of a conversion: a sentence, with its ``kind`` and ``facts`` for a program
    that words it itself. ``notes`` (``row``, ``text``), ``time_of_day`` (``text``, ``row``,
    ``day``), ``repeated`` (``count``), ``gap`` (``before``, ``after``), ``no_values``
    (``variable``), ``implausible`` (``variable``, ``count``, ``worst``) and ``swapped``; all
    but the first two have the ``station``."""

    kind: str
    facts: dict

    def __new__(cls, text: str, kind: str, /, **facts):
        out = super().__new__(cls, text)
        out.kind, out.facts = kind, facts
        return out


class _Problems:
    def __init__(self, table: Table, mapping: Mapping):
        self.table, self.mapping, self.first, self.count = table, mapping, [], 0

    def add(self, row: int, index: int | None, message: str, kind: str, cell: Cell = None) -> None:
        self.count += 1
        if len(self.first) < MAX_PROBLEMS:
            label, name = "the whole row", ""
            if index is not None:
                label = _label(self.table, self.mapping, index)
                name = column_name(self.table, self.mapping, index)
            self.first.append(Problem(row, label, message, kind, cell_text(cell), name, index))

    def error(self) -> ConversionError | None:
        return ConversionError(self.table.name, self.first, self.count) if self.count else None

    def check(self) -> None:
        if self.count:
            raise self.error()


# ---- columns -----------------------------------------------------------------------------


def _same(a: Cell, b: str) -> bool:
    return " ".join(str(a).split()).casefold() == " ".join(b.split()).casefold()


def _names_used(mapping: Mapping) -> list[str]:
    names = ("station", "date", "year", "month", "day", "day_1", "element", *VARIABLES)
    return [c for n in names if isinstance(c := getattr(mapping, n), str)]


def locate_header(table: Table, mapping: Mapping) -> Mapping:
    """The mapping with its rows moved to where this file has them.

    Files of one layout can have more or fewer lines of notes above the column names, so
    when the header row doesn't hold the mapping's names, the first row that does is it."""
    names = _names_used(mapping)
    if mapping.header_row is None:
        if names:
            raise MappingError(f"column {names[0]!r} is a name, but the file has no header row")
        return mapping

    def holds(row: int) -> bool:
        return row <= len(table.rows) and all(
            any(_same(cell, name) for cell in table.rows[row - 1]) for name in names
        )

    for row in (mapping.header_row, *range(1, min(len(table.rows), HEADER_SEARCH) + 1)):
        if holds(row):
            return mapping.with_(header_row=row, first_row=after_header(table, row))
    header = table.rows[mapping.header_row - 1] if mapping.header_row <= len(table.rows) else []
    absent = [n for n in names if not any(_same(cell, n) for cell in header)]
    raise MappingError(
        f"{table.name}: no column named {absent[0]!r} in row {mapping.header_row}"
        if absent
        else f"{table.name}: the column names were not found",
        "no_name",
    )


def column_index(table: Table, mapping: Mapping, column: Column) -> int:
    """A column's position from 0."""
    if isinstance(column, int):
        if not 1 <= column <= table.width:
            raise MappingError(f"{table.name}: no column {column} (it has {table.width})")
        return column - 1
    header = table.rows[mapping.header_row - 1]
    found = [i for i, cell in enumerate(header) if not is_blank(cell) and _same(cell, column)]
    if len(found) > 1:
        raise MappingError(
            f"{table.name}: {len(found)} columns are named {column!r}; use the column's number",
            "two_names",
        )
    return found[0]


def _header_name(table: Table, mapping: Mapping, index: int) -> str:
    if mapping.header_row is None or is_blank(name := table.cell(mapping.header_row, index)):
        return ""
    return " ".join(cell_text(name).split())


def column_name(table: Table, mapping: Mapping, index: int) -> str:
    """A column's name, or its letter in a workbook or number in a text file."""
    if name := _header_name(table, mapping, index):
        return name
    if table.is_workbook:
        from openpyxl.utils import get_column_letter

        return get_column_letter(index + 1)
    return str(index + 1)


def _label(table: Table, mapping: Mapping, index: int) -> str:
    named = _header_name(table, mapping, index)
    return f"column {named!r}" if named else f"column {column_name(table, mapping, index)}"


def cell_text(cell: Cell) -> str:
    """A cell as the user's program shows it."""
    if cell is None:
        return ""
    if isinstance(cell, dt.datetime):
        return str(cell.date() if cell.time() == dt.time() else cell)
    return f"{cell:.10g}" if isinstance(cell, float) else str(cell).strip()


# ---- values ------------------------------------------------------------------------------


def to_mm(value: float, unit: str) -> float:
    factor = {"mm": 1, "0.1mm": 0.1, "cm": 10, "in": 25.4, "0.01in": 0.254}[unit]
    return value if factor == 1 else round(value * factor, 6)


def to_celsius(value: float, unit: str) -> float:
    if unit == "F":
        return round((value - 32) * 5 / 9, 6)
    return {"C": value, "0.1C": round(value / 10, 6), "K": round(value - 273.15, 6)}[unit]


def value(cell: Cell, variable: str, mapping: Mapping) -> float:
    """A cell in mm or °C; NaN if it is blank or a missing code. Raises CellError."""
    if is_blank(cell) or cells.matches(cell, mapping.missing_codes(variable)):
        return math.nan
    if variable == "prcp" and cells.matches(cell, mapping.trace):
        return math.nan if mapping.trace_value is None else mapping.trace_value
    number = cells.number(cell, mapping.decimal)
    if variable == "prcp":
        return to_mm(number, mapping.prcp_unit)
    return to_celsius(number, mapping.temp_unit)


class Values:
    """:func:`value` for every cell of a table. A long record has few different values, so
    each is read once."""

    def __init__(self, mapping: Mapping):
        self.mapping = mapping
        self.seen: dict[str, dict[Cell, float | CellError]] = {v: {} for v in VARIABLES}

    def read(self, cell: Cell, variable: str) -> float | CellError:
        seen = self.seen[variable]
        if cell not in seen:
            try:
                seen[cell] = value(cell, variable, self.mapping)
            except CellError as exc:
                seen[cell] = exc
        return seen[cell]

    def __call__(self, cell: Cell, variable: str) -> float:
        x = self.read(cell, variable)
        if isinstance(x, CellError):
            raise x.with_traceback(None)
        return x


# ---- the layouts -------------------------------------------------------------------------


class _Days:
    """The days that are read, held as columns: a file can have a million rows."""

    def __init__(self):
        self.stations: list[str] = []
        self.ordinals = array("l")
        self.values = {v: array("d") for v in VARIABLES}

    def __len__(self) -> int:
        return len(self.stations)

    def add(self, station: str, day: dt.date, values: dict[str, float]) -> None:
        self.stations.append(station)
        self.ordinals.append(day.toordinal())
        for v, column in self.values.items():
            column.append(values.get(v, math.nan))

    def frame(self) -> pd.DataFrame:
        days = np.array(self.ordinals, dtype="int64") - dt.date(1970, 1, 1).toordinal()
        kind = pd.to_datetime(["1970-01-01"]).dtype  # as pandas reads dates: its versions differ
        return pd.DataFrame(
            {
                "station": self.stations,
                "date": days.astype("datetime64[D]").astype(kind),
                **{v: np.array(column) for v, column in self.values.items()},
            }
        )


_Rows = list[tuple[int, list[Cell]]]  # row numbers and their cells


def _data_rows(table: Table, mapping: Mapping, warnings: list[str]) -> _Rows:
    """The rows of data. Notes under the last one are left out with a warning. Data above the
    first one means that the mapping is for a file with more notes at the top."""
    start = (mapping.header_row or 0) + 1
    for number in filled(table, start):
        if number >= mapping.first_row:
            break
        if is_data(table.rows[number - 1]):
            raise MappingError(
                f"{table.name}: row {number} holds data, but the mapping starts at row "
                f"{mapping.first_row}",
                "start",
            )
    numbers = filled(table, mapping.first_row)
    kept = before_notes(table, numbers)
    if len(kept) < len(numbers):
        first = numbers[len(kept)]
        text = " ".join(str(c) for c in table.rows[first - 1] if not is_blank(c))
        warnings.append(
            Remark(
                f"notes under the data were left out, from row {first}: {text!r}",
                "notes",
                row=first,
                text=text,
            )
        )
    return [(n, table.rows[n - 1]) for n in kept]


def _check_widths(table: Table, mapping: Mapping, rows: _Rows, problems: _Problems) -> None:
    """Refuse rows of a text file whose cells don't line up with the columns: a blank value
    in a file separated by spaces, or a decimal comma in one separated by commas."""
    if table.is_workbook or not rows:
        return
    header = table.rows[mapping.header_row - 1] if mapping.header_row else []
    names = max((i + 1 for i, c in enumerate(header) if not is_blank(c)), default=0)
    if table.delimiter == WHITESPACE:
        width = Counter(len(row) for _, row in rows).most_common(1)[0][0]
        if names and names != width and _names_used(mapping):
            raise MappingError(
                f"{table.name}: row {mapping.header_row} has {names} names and the data has "
                f"{width} columns. Give each column's number instead of its name",
                "names",
            )
        for number, row in rows:
            if len(row) != width:
                problems.add(
                    number,
                    None,
                    f"{len(row)} values, where the others have {width}. In a file separated by "
                    "spaces, a blank value can't be told apart: write a missing code there",
                    "width",
                )
        return
    if not names:
        names = Counter(len(row) for _, row in rows).most_common(1)[0][0]
    for number, row in rows:
        if any(not is_blank(c) for c in row[max(names, len(header)) :]):
            problems.add(
                number,
                None,
                f"{len(row)} values for {names} columns. If the decimal mark is a comma, "
                "separate the columns with another character",
                "width",
            )


def _get(row: list[Cell], index: int) -> Cell:
    return row[index] if index < len(row) else None


def station_text(cell: Cell) -> str:
    if isinstance(cell, float) and cell.is_integer():
        cell = int(cell)
    return "" if cell is None else str(cell).strip()


def _year(cell: Cell, mapping: Mapping) -> int:
    year = cells.whole(cell, 0, cells.LAST_YEAR, "year")
    year = cells.full_year(year, mapping.first_year, cell)
    if year < cells.FIRST_YEAR:
        raise CellError(f"{cell!r} is not a year", "year")
    return year


def _only_station(rows: _Rows, index: int | None) -> str:
    """The station's name when the column has only one, for rows that leave it blank."""
    if index is None:
        return ""
    names = {name for _, row in rows if (name := station_text(_get(row, index)))}
    return names.pop() if len(names) == 1 else ""


def read_day(
    row: list[Cell], at: dict[str, int], mapping: Mapping, epoch: dt.datetime | None
) -> tuple[dt.date | None, str, CellError | None]:
    """A row's date. If it can't be read: None, which of ``at``'s columns, and why."""
    where = "date" if "date" in at else "year"
    try:
        if "date" in at:
            day = cells.date(_get(row, at["date"]), mapping.date_order, mapping.first_year, epoch)
            return day, where, None
        year = _year(_get(row, at["year"]), mapping)
        where = "month"
        month = cells.whole(_get(row, at["month"]), 1, 12, "month")
        where = "day"
        d = cells.whole(_get(row, at["day"]), 1, 31, "day")
        if d > calendar.monthrange(year, month)[1]:
            text = f"{year}-{month:02}-{d:02} is not a date in the calendar"
            raise NoSuchDay(text, "calendar")
        return dt.date(year, month, d), where, None
    except CellError as exc:
        return None, where, exc


def read_month(
    row: list[Cell], at: dict[str, int], mapping: Mapping
) -> tuple[tuple[int, int] | None, str, CellError | None]:
    """The year and month of a row that holds one, as :func:`read_day`."""
    where = "date" if "date" in at else "year"
    try:
        if "date" in at:
            return cells.year_month(_get(row, at["date"])), where, None
        year = _year(_get(row, at["year"]), mapping)
        where = "month"
        return (year, cells.whole(_get(row, at["month"]), 1, 12, "month")), where, None
    except CellError as exc:
        return None, where, exc


def _daily(table: Table, mapping: Mapping, rows: _Rows, problems: _Problems) -> _Days:
    at = {
        name: column_index(table, mapping, column)
        for name in ("station", "date", "year", "month", "day", *VARIABLES)
        if (column := getattr(mapping, name)) is not None
    }
    values_of = Values(mapping)
    variables = [v for v in VARIABLES if v in at]
    if "date" in at:
        _check_dates_mixed(table, rows, at["date"], problems)
    only_station = _only_station(rows, at.get("station"))
    out = _Days()
    for number, row in rows:
        values = {}
        for v in variables:
            try:
                values[v] = values_of(_get(row, at[v]), v)
            except CellError as exc:
                problems.add(number, at[v], str(exc), exc.kind, _get(row, at[v]))
        empty = all(math.isnan(x) for x in values.values()) and len(values) == len(variables)
        day, where, exc = read_day(row, at, mapping, table.epoch)
        if day is None:
            if empty and isinstance(exc, NoSuchDay):  # a form with 31 lines for every month
                continue
            cell = _get(row, at[where])
            if is_blank(cell):
                problems.add(number, at[where], "no date", "no_date")
            else:
                problems.add(number, at[where], str(exc), exc.kind, cell)
            continue
        station = ""
        if "station" in at:
            station = station_text(_get(row, at["station"])) or only_station
            if not station:
                problems.add(number, at["station"], "no station", "no_station")
                continue
        out.add(station, day, values)
    return out


def _check_dates_mixed(table, all_rows, index, problems) -> None:
    """A spreadsheet column with real dates and text dates usually means that the program
    read 01/02/1961 as a date with day and month swapped and left 13/02/1961 as text. The
    swapped dates look right, so nothing in the file can be trusted: refuse it.

    Text dates before 1900 are normal, as Excel has no dates there."""
    if not table.is_workbook:
        return
    rows = [(n, _get(row, index)) for n, row in all_rows]
    if not any(isinstance(c, dt.datetime) for _, c in rows):
        return
    for number, cell in rows:
        if not isinstance(cell, str) or (found := cells.date_parts(cell)) is None:
            continue
        parts, order = found
        year = parts[0] if order == "ymd" else parts[2]
        if year >= 1900 or year < 100:
            problems.add(
                number,
                index,
                f"{cell!r} is text, but other rows have real dates. The spreadsheet program "
                "probably swapped day and month in those. Import the original file again "
                "with this column as text, or as dates in the right order",
                "mixed_dates",
                cell,
            )
            problems.check()


def _monthly(table: Table, mapping: Mapping, rows: _Rows, problems: _Problems) -> _Days:
    at = {
        name: column_index(table, mapping, column)
        for name in ("station", "date", "year", "month", "element", "day_1")
        if (column := getattr(mapping, name)) is not None
    }
    values_of = Values(mapping)
    only_station = _only_station(rows, at.get("station"))
    words = {word.strip().casefold(): v for v, word in mapping.elements.items()}
    days: dict[tuple[str, dt.date], dict[str, float]] = {}
    for number, row in rows:
        variable = mapping.variable
        if "element" in at:
            word = station_text(_get(row, at["element"])).casefold()
            variable = words.get(word)
            if variable is None:  # another element of the archive: snow, wind, ...
                continue
        month_of, where, exc = read_month(row, at, mapping)
        if month_of is None:
            problems.add(number, at[where], str(exc), exc.kind, _get(row, at[where]))
            continue
        year, month = month_of
        station = station_text(_get(row, at["station"])) or only_station if "station" in at else ""
        if "station" in at and not station:
            problems.add(number, at["station"], "no station", "no_station")
            continue
        length = calendar.monthrange(year, month)[1]
        for d in range(1, 32):
            index = at["day_1"] + (d - 1) * mapping.day_step
            try:
                x = values_of(_get(row, index), variable)
            except CellError as exc:
                problems.add(number, index, str(exc), exc.kind, _get(row, index))
                continue
            if d > length:
                if not math.isnan(x) and x != 0:  # some forms have 0 on 30 February
                    problems.add(
                        number,
                        index,
                        f"a value for {year}-{month:02}-{d:02}, which is not in the calendar",
                        "no_such_day",
                        _get(row, index),
                    )
                continue
            values = days.setdefault((station, dt.date(year, month, d)), {})
            if variable in values:
                problems.add(number, index, f"{year}-{month:02} is given twice", "twice")
                break
            values[variable] = x
    out = _Days()
    for (station, day), values in days.items():
        out.add(station, day, values)
    return out


def convert(table: Table, mapping: Mapping) -> Conversion:
    """The stations of a table, read as ``mapping`` says.

    Raises :class:`~climpact.tabular.mapping.MappingError` when the mapping doesn't fit the
    file and :class:`ConversionError` when cells can't be read. A date given twice keeps
    both rows, as in a Climpact file, and the quality checks report it."""
    found = attempt(table, mapping)
    if found.error is not None:
        raise found.error
    return found.conversion


def attempt(table: Table, mapping: Mapping) -> Attempt:
    """As :func:`convert`, but with what could be read when some cells can't be: to show the
    user, not to calculate from. A cell that isn't read is NaN, and a row without a date is
    left out. Raises :class:`~climpact.tabular.mapping.MappingError`."""
    mapping.check()
    mapping = locate_header(table, mapping)
    problems, warnings = _Problems(table, mapping), []
    data = _data_rows(table, mapping, warnings)
    _check_widths(table, mapping, data, problems)
    if problems.count:
        return Attempt(None, problems.error())
    layout = _daily if mapping.layout == "daily" else _monthly
    try:
        rows = layout(table, mapping, data, problems)
    except ConversionError as exc:  # nothing in the file can be trusted
        return Attempt(None, exc)
    if not rows and problems.count:
        return Attempt(None, problems.error())
    if not rows:
        raise MappingError(f"{table.name}: no rows of data from row {mapping.first_row}", "no_data")
    frame = rows.frame()
    stations = {
        str(name): group.drop(columns="station")
        .sort_values("date", kind="stable")
        .reset_index(drop=True)
        for name, group in frame.groupby("station", sort=False)
    }
    conversion = Conversion(stations, mapping)
    if (mapping.date is not None and mapping.layout == "daily") and (
        timed := _time_of_day(data, column_index(table, mapping, mapping.date))
    ):
        warnings.append(timed)
    conversion.warnings = warnings + _warnings(stations, mapping)
    return Attempt(conversion, problems.error())


# ---- after reading -----------------------------------------------------------------------


def _time_of_day(rows: _Rows, index: int) -> Remark | None:
    """What was read from dates with a time: the time is left out, which is wrong by a day
    for local days written in UTC."""
    for number, row in rows:
        cell = _get(row, index)
        if not is_blank(cell) and has_hour(cell):
            day = str(cell)[:10]
            return Remark(
                f"the dates have a time of day, which was left out: {str(cell)!r} in row {number} "
                f"is read as {day}. Check that this is the day the values are for",
                "time_of_day",
                text=str(cell),
                row=number,
                day=day,
            )
    return None


def _warnings(stations: dict[str, pd.DataFrame], mapping: Mapping) -> list[Remark]:
    """What looks wrong but was read as it is."""
    out = []
    for name, df in stations.items():
        who = f"{name}: " if name else ""
        repeated = int(df["date"].duplicated().sum())
        if repeated:
            text = f"{who}{repeated} dates are given more than once"
            if repeated > len(df) / 10:
                text += "; the file may have more than one reading a day, or several stations"
            out.append(Remark(text, "repeated", station=name, count=repeated))
        steps = df["date"].diff()
        if steps.max() > pd.Timedelta(days=366):
            i = int(steps.argmax())
            before, after = df["date"].iloc[i - 1].date(), df["date"].iloc[i].date()
            text = f"{who}no rows between {before} and {after}"
            out.append(Remark(text, "gap", station=name, before=str(before), after=str(after)))
        for v in VARIABLES:
            x = df[v].dropna()
            if x.empty:
                if mapping.layout == "monthly" or getattr(mapping, v) is not None:
                    out.append(Remark(f"{who}no {v} values", "no_values", station=name, variable=v))
                continue
            low, high = PLAUSIBLE[v]
            strange = x[(x < low) | (x > high)]
            if len(strange):
                unit = "mm" if v == "prcp" else "°C"
                worst = strange.loc[strange.abs().idxmax()]
                text = (
                    f"{who}{len(strange)} {v} values are not plausible, such as {worst:g} {unit}: "
                    "check the unit and the missing codes"
                )
                facts = {"variable": v, "count": len(strange), "worst": float(worst)}
                out.append(Remark(text, "implausible", station=name, **facts))
        both = df[["tmax", "tmin"]].dropna()
        if len(both) and (both["tmax"] < both["tmin"]).mean() > 0.5:
            text = f"{who}tmax is below tmin on most days: the columns may be swapped"
            out.append(Remark(text, "swapped", station=name))
    return out


def combine(
    conversions: Iterable[Conversion], prefer: int | None = None
) -> dict[str, pd.DataFrame]:
    """One set of stations from several files, such as one for each variable, or one for
    each decade. Raises :class:`CombineError` when two files give a value for the same day,
    unless ``prefer`` says which file's to use there (its place in ``conversions``)."""
    conversions = list(conversions)
    names = {name for c in conversions for name in c.stations if name}
    if len(names) > 1 and any("" in c.stations for c in conversions):
        raise CombineError("some files name their stations and others don't, so which rows belong "
                           "together isn't known", "stations")  # fmt: skip
    # Files without a station column are of the one station the others name.
    only = names.pop() if len(names) == 1 else ""
    if prefer is not None:  # the first value of a day is the one used
        conversions.insert(0, conversions.pop(prefer))
    parts: dict[str, list[pd.DataFrame]] = {}
    for conversion in conversions:
        for name, df in conversion.stations.items():
            name = name or only
            parts.setdefault(name, []).append(df)
    out = {}
    for name, frames in parts.items():
        if len(frames) == 1:
            out[name] = frames[0]
            continue
        who = f"station {name!r}" if name else "the files"
        for df in frames:
            if df["date"].duplicated().any():
                day = df.loc[df["date"].duplicated(), "date"].iloc[0].date()
                raise CombineError(
                    f"{who}: {day} is given more than once in one file", "twice", name, day
                )
        stacked = pd.concat(frames).groupby("date")
        clash = (stacked[list(VARIABLES)].count() > 1).stack()
        if clash.any() and prefer is None:
            day, variable = clash[clash].index[0]
            raise CombineError(
                f"{who}: two files give {variable} for {day.date()}",
                "clash",
                name,
                day.date(),
                variable,
            )
        out[name] = stacked[list(VARIABLES)].first().reset_index()
    return out


def _text(x: float) -> str:
    if math.isnan(x):
        return str(MISSING_VALUE)
    return f"{x:.1f}" if round(x, 1) == x else f"{x:.10g}"


def station_file_text(df: pd.DataFrame) -> str:
    """A station's rows as a Climpact text file: year, month, day, precipitation, maximum
    and minimum temperature, with -99.9 for missing."""
    lines = [
        f"{day.year} {day.month} {day.day} {_text(p)} {_text(x)} {_text(n)}\n"
        for day, p, x, n in zip(df["date"], df["prcp"], df["tmax"], df["tmin"], strict=True)
    ]
    return "".join(lines)


def write_station_file(df: pd.DataFrame, path: str | Path) -> None:
    """Write :func:`station_file_text`."""
    Path(path).write_text(station_file_text(df), encoding="ascii")
