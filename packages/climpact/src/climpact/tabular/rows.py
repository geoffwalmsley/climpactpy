"""Tell a row of data from a row of names, units or notes."""

from __future__ import annotations

import datetime as dt
import re
import unicodedata

from climpact.tabular import cells
from climpact.tabular.table import Cell, Table, is_blank


def plain(cell: Cell) -> str:
    """A column name in lower case, without accents and with single spaces."""
    text = unicodedata.normalize("NFKD", str(cell).replace("º", "°"))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(re.sub(r"[_\n]+", " ", text).split()).casefold()


def is_number(cell: Cell) -> bool:
    if isinstance(cell, (int, float)):
        return True
    if not isinstance(cell, str):
        return False
    for decimal in ".,":
        try:
            cells.number(cell, decimal)
            return True
        except cells.CellError:
            continue
    return False


def is_date(cell: Cell) -> bool:
    return isinstance(cell, dt.datetime) or (
        isinstance(cell, str) and cells.date_parts(cell) is not None and not is_number(cell)
    )


_COMPACT = re.compile(r"(1[789]|2[01])\d\d(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])")


def is_compact_date(cell: Cell) -> bool:
    """``19610131``, which is also a number."""
    text = str(int(cell)) if isinstance(cell, float) and cell.is_integer() else str(cell)
    return bool(_COMPACT.fullmatch(text))


def has_hour(cell: Cell) -> bool:
    """Whether a date has a time of day other than midnight."""
    if isinstance(cell, dt.datetime):
        return cell.time() != dt.time()
    return cells.has_time(cell) and not re.search(r"[T ]0?0:00(:00(\.0+)?)?\s*Z?$", str(cell))


def is_data(row: list[Cell]) -> bool:
    """Whether a row looks like data: a date, or three numbers."""
    return any(is_date(c) or is_compact_date(c) for c in row) or (
        sum(is_number(c) for c in row) >= 3
    )


def only_unit(name: str) -> bool:
    name = name.strip("()[] ")
    unit = r"mm|l/m2|°?[cfk]|deg ?[cfk]|in(ch(es)?)?"
    date = r"[ymd]{1,4}([-/. ][ymd]{1,4})*"
    return bool(re.fullmatch(rf"(0[.,]0?1 ?)?({unit})|{date}|-", name))


def filled(table: Table, start: int = 1) -> list[int]:
    """The rows from ``start`` that are not empty."""
    return [
        n
        for n, row in enumerate(table.rows[start - 1 :], start=start)
        if any(not is_blank(c) for c in row)
    ]


def is_units_row(row: list[Cell]) -> bool:
    return all(only_unit(plain(c)) for c in row if not is_blank(c))


def after_header(table: Table, header_row: int) -> int:
    """The first row of data under the column names: the next one that isn't empty or a row
    of units."""
    for n in filled(table, header_row + 1):
        if not is_units_row(table.rows[n - 1]):
            return n
    return header_row + 1


def before_notes(table: Table, numbers: list[int]) -> list[int]:
    """The rows without the last ones when these are notes: one or two cells of words."""
    end = len(numbers)
    while end:
        row = [c for c in table.rows[numbers[end - 1] - 1] if not is_blank(c)]
        if len(row) > 2 or any(is_number(c) or is_date(c) or is_compact_date(c) for c in row):
            return numbers[:end]
        end -= 1
    return numbers
