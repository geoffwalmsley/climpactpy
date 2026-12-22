"""Some rows of a table beside what a mapping makes of them, to check it by eye.

After the first rows come the ones that prove something: the date that settles the order of
day and month, the first of each code, the first row of the next station, and the cells that
can't be read.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Iterable
from dataclasses import dataclass, field

from climpact.tabular import cells
from climpact.tabular.convert import (
    Problem,
    Values,
    cell_text,
    column_index,
    read_day,
    read_month,
    station_text,
)
from climpact.tabular.guess import Guess, column_ref
from climpact.tabular.mapping import VARIABLES, Mapping, MappingError
from climpact.tabular.rows import before_notes, filled, is_units_row, rows_of_codes
from climpact.tabular.table import Cell, Table, is_blank

FIRST_ROWS = 3
MAX_NOTES = 2  # rows shown above the column names
MAX_PROBLEM_ROWS = 5
MAX_COLUMNS = 30  # besides the ones that are used
ROLES = ("station", "date", *VARIABLES)


@dataclass(frozen=True)
class Read:
    """What is read from a cell. ``state`` is ``value``, ``missing``, ``open`` (a question's
    answer decides), ``problem`` (it can't be read) or ``none`` (there is no such column)."""

    state: str
    text: str = ""


@dataclass
class PreviewRow:
    """A row of the file. ``kind`` is ``note``, ``names``, ``units``, ``data`` or ``gap``
    (rows left out)."""

    kind: str
    number: int = 0
    cells: list[str] = field(default_factory=list)  # one for each of Preview.columns
    marks: list[str] = field(default_factory=list)  # each cell's state, "" for a plain one
    reads: dict[str, Read] = field(default_factory=dict)  # by ROLES; empty but for data


@dataclass
class Preview:
    columns: list[int]  # the columns shown, from 0
    refs: list[str | int]  # how a mapping names each: Mapping's columns
    rows: list[PreviewRow]
    # The days read, when a row of the file isn't one; None: PreviewRow.reads has them.
    days: list[dict[str, Read] | None] | None = None  # None in the list: days left out
    # Why the rows after the first ones are there: (``date_order``, ``code``, ``station`` or
    # ``problem``, the code or the station, the row).
    proofs: list[tuple[str, str, int]] = field(default_factory=list)


NONE, OPEN, MISSING, PROBLEM = Read("none"), Read("open"), Read("missing"), Read("problem")


class _Reader:
    """Reads single cells as a conversion would, with the questions still open."""

    def __init__(self, table: Table, guess: Guess, problems: Iterable[Problem]):
        self.table, self.mapping = table, guess.mapping
        self.asked = {q.field for q in guess.questions}
        if any(q.field == "prcp" and not q.options for q in guess.questions):
            self.asked |= set(VARIABLES)  # which columns are the values?
        self.open_codes = guess.open_codes()
        self.values = Values(self.mapping)
        self.at: dict[str, int] = {}
        for name in ("station", "date", "year", "month", "day", "day_1", "element", *VARIABLES):
            column = getattr(self.mapping, name)
            if column is not None:
                try:
                    self.at[name] = column_index(table, self.mapping, column)
                except (MappingError, IndexError):  # not a column of this file
                    self.asked.add(name)
        self.bad = {(p.row, p.index) for p in problems}

    def value(self, number: int, index: int | None, variable: str) -> Read:
        if index is None:
            return OPEN if variable in self.asked else NONE
        if (number, index) in self.bad or (number, None) in self.bad:
            return PROBLEM
        cell = self.cell(number, index)
        if is_blank(cell):
            return MISSING
        unit = "prcp_unit" if variable == "prcp" else "temp_unit"
        if cells.matches(cell, self.open_codes) or {unit, "decimal"} & self.asked:
            return OPEN
        x = self.values.read(cell, variable)
        if isinstance(x, cells.CellError):
            return PROBLEM
        if math.isnan(x):
            return MISSING
        plain = getattr(self.mapping, unit) in ("mm", "C") and round(x, 1) != x
        return Read("value", f"{x:.10g}" if plain else f"{x:.1f}")

    def cell(self, number: int, index: int) -> Cell:
        return self.table.cell(number, index)

    def date(self, number: int) -> tuple[Read, int | None]:
        """The date, and the column that can't be read."""
        if {"date", "year", "month", "day", "date_order", "first_year"} & self.asked:
            return OPEN, None
        row = self.table.rows[number - 1]
        day, where, exc = read_day(row, self.at, self.mapping, self.table.epoch)
        if isinstance(exc, cells.NoSuchDay) and (number, self.at[where]) not in self.bad:
            return NONE, None  # a form with 31 lines for every month
        if day is None or (number, self.at[where]) in self.bad:
            return PROBLEM, self.at[where]
        return Read("value", day.isoformat()), None

    def daily(self, number: int) -> dict[str, Read]:
        reads = {v: self.value(number, self.at.get(v), v) for v in VARIABLES}
        reads["date"] = self.date(number)[0]
        if "station" in self.at:
            reads["station"] = Read("value", station_text(self.cell(number, self.at["station"])))
        return reads


def _shown_columns(table: Table, used: Iterable[int]) -> list[int]:
    return sorted({*range(min(table.width, MAX_COLUMNS)), *used})


def _cells(table: Table, number: int, columns: list[int]) -> list[str]:
    return [cell_text(table.cell(number, i)) for i in columns]


def _head(table: Table, mapping: Mapping, columns: list[int]) -> list[PreviewRow]:
    """The notes, names and units above the data."""
    out, notes = [], 0
    for n in filled(table):
        if n >= mapping.first_row:
            break
        if n == mapping.header_row:
            kind = "names"
        elif mapping.header_row and n > mapping.header_row and is_units_row(table.rows[n - 1]):
            kind = "units"
        else:
            kind, notes = "note", notes + 1
            if notes > MAX_NOTES:
                continue
        out.append(PreviewRow(kind, n, _cells(table, n, columns), [""] * len(columns)))
    return out


def _proofs(
    guess: Guess, reader: _Reader, numbers: list[int], problems: list[Problem]
) -> list[tuple[str, str, int]]:
    table, mapping = reader.table, guess.mapping
    out = []
    if (why := guess.reasons.get("date_order")) is not None and why.kind == "cell":
        out.append(("date_order", why.facts["text"], why.facts["row"]))
    columns = {v: [reader.at[v]] for v in VARIABLES if v in reader.at}
    if "day_1" in reader.at:
        first, step = reader.at["day_1"], mapping.day_step
        columns = dict.fromkeys(VARIABLES, list(range(first, first + 31 * step, step)))
    everywhere = sorted({i for v in columns.values() for i in v})
    codes = {}
    for code in mapping.missing:
        only, sep, rest = code.partition("=")
        codes[rest if sep and only in VARIABLES else code] = (
            columns.get(only, []) if sep and only in VARIABLES else everywhere
        )
    codes |= dict.fromkeys((*mapping.trace, *guess.open_codes()), everywhere)
    rows = rows_of_codes(table, mapping.first_row, codes)
    out += [("code", code, n) for code, n in sorted(rows.items(), key=lambda x: x[1])][:5]
    if "station" in reader.at and numbers:
        at = reader.at["station"]
        first = station_text(table.cell(numbers[0], at))
        for n in numbers:
            if (name := station_text(table.cell(n, at))) and name != first:
                out.append(("station", name, n))
                break
    bad = sorted({p.row for p in problems})[:MAX_PROBLEM_ROWS]
    return out + [("problem", "", n) for n in bad]


def preview(table: Table, guess: Guess, problems: Iterable[Problem] = ()) -> Preview:
    """The rows to show for a guess. ``problems`` are those of :func:`convert`'s error."""
    problems = list(problems)
    mapping = guess.mapping
    reader = _Reader(table, guess, problems)
    numbers = before_notes(table, filled(table, mapping.first_row))
    if mapping.layout == "monthly" and "day_1" in reader.at:
        return _monthly(reader, numbers)
    columns = _shown_columns(table, reader.at.values())
    proofs = _proofs(guess, reader, numbers, problems)
    first = numbers[:FIRST_ROWS]
    last = first[-1] if first else 0
    proofs = [p for p in proofs if p[2] > last]
    later = {n for _, _, n in proofs}
    bad = [n for why, _, n in proofs if why == "problem"]
    if bad:  # the row above the first one, to compare
        later |= (
            {n for n in numbers[: numbers.index(bad[0])][-1:] if n > last}
            if (bad[0] in numbers)
            else set()
        )
    rows = _head(table, mapping, columns)
    rows += [_data_row(reader, n, columns) for n in first]
    if later:
        rows.append(PreviewRow("gap"))
        rows += [_data_row(reader, n, columns) for n in sorted(later)]
    refs = [column_ref(table, mapping.header_row, i) for i in columns]
    return Preview(columns, refs, rows, None, sorted(proofs, key=lambda p: p[2]))


def _data_row(reader: _Reader, number: int, columns: list[int]) -> PreviewRow:
    reads = reader.daily(number)
    marks = dict.fromkeys(columns, "")
    for v in VARIABLES:
        if v in reader.at and reads[v].state != "value":
            marks[reader.at[v]] = reads[v].state
    date, where = reader.date(number)
    if where is not None:
        marks[where] = "problem"
    elif date.state == "open" and "date" in reader.at:
        marks[reader.at["date"]] = "open"
    if (number, None) in reader.bad:
        marks = dict.fromkeys(columns, "problem")
    texts = _cells(reader.table, number, columns)
    return PreviewRow("data", number, texts, list(marks.values()), reads)


# ---- a row per month ---------------------------------------------------------------------


def _monthly(reader: _Reader, numbers: list[int]) -> Preview:
    """The rows of the first two months of the first station, and two days of each."""
    table, mapping, at = reader.table, reader.mapping, reader.at
    first, step = at["day_1"], mapping.day_step
    days = [first, first + step, first + 30 * step]  # the 1st, the 2nd and the 31st
    inside = set(range(first, first + 31 * step))
    used = {i for name, i in at.items() if name != "day_1"}
    columns = sorted({i for i in range(first) if i < MAX_COLUMNS} | used | set(days))
    columns = [i for i in columns if i not in inside or i in days]
    words = {word.strip().casefold(): v for v, word in mapping.elements.items()}
    open_ = {"date", "year", "month"} & reader.asked
    months: dict[tuple[str, int, int], dict[str, int]] = {}  # the row of each variable
    station, shown = None, []
    for n in numbers:
        row = table.rows[n - 1]
        month, _, _ = (None, "", None) if open_ else read_month(row, at, mapping)
        if month is None:
            if len(shown) < 2 * FIRST_ROWS:
                shown.append(n)
            continue
        name = station_text(table.cell(n, at["station"])) if "station" in at else ""
        station = name if station is None else station
        variable = mapping.variable
        if "element" in at:
            variable = words.get(station_text(table.cell(n, at["element"])).casefold())
        if len(shown) < 2 * FIRST_ROWS:
            shown.append(n)
        key = (name, *month)
        if name != station or variable is None:
            continue
        if key not in months and len(months) == 2:
            continue
        months.setdefault(key, {}).setdefault(variable, n)
    rows = _head(table, mapping, columns)
    for n in shown:
        variable = mapping.variable
        if "element" in at:
            variable = words.get(station_text(table.cell(n, at["element"])).casefold())
        marks = [
            reader.value(n, i, variable).state.replace("value", "") if i in days and variable
            else "" for i in columns
        ]  # fmt: skip
        rows.append(PreviewRow("data", n, _cells(table, n, columns), marks))
    out: list[dict[str, Read] | None] = []
    for (name, year, month), found in sorted(months.items(), key=lambda x: x[0][1:]):
        if out:
            out.append(None)
        for d in (1, 2):
            reads = {
                v: reader.value(found[v], first + (d - 1) * step, v) if v in found else NONE
                for v in VARIABLES
            }
            reads["date"] = Read("value", dt.date(year, month, d).isoformat())
            if "station" in at:
                reads["station"] = Read("value", name)
            out.append(reads)
    refs = [column_ref(table, mapping.header_row, i) for i in columns]
    return Preview(columns, refs, rows, out)
