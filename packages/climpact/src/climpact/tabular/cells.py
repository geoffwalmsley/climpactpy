"""Read one cell as a number or a date, strictly: text that isn't exactly one raises."""

from __future__ import annotations

import datetime as dt
import re

from climpact.tabular.table import Cell

_NUMBER = {
    ".": re.compile(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?"),
    ",": re.compile(r"[+-]?(\d+,?\d*|,\d+)([eE][+-]?\d+)?"),
}
_NUMERIC_DATE = re.compile(r"(\d{1,4})([-/. ])(\d{1,2})\2(\d{1,4})\.?")
_COMPACT_DATE = re.compile(r"(\d{4})(\d{2})(\d{2})")
_NAMED_DATE = re.compile(r"(\d{1,2})[-/. ]+([^\W\d_]{3,})\.?[-/., ]+(\d{2,4})", re.UNICODE)
_TIME = re.compile(r"[T ]+\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?\s*([AaPp][Mm])?\s*(Z|[+-]\d{2}:?\d{2})?$")
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")

# Excel's day numbers of dates in the 1900 system before 1 March 1900 are off by one, and
# it has none before 1900: a longer record has text there and dates after.
EXCEL_START = dt.date(1900, 3, 1)


# Longer than any record, and inside what pandas' dates can hold.
FIRST_YEAR, LAST_YEAR = 1700, 2200


class CellError(ValueError):
    """The cell can't be read. The message completes "row 5, column Date: ".

    ``kind`` says what is wrong, for a program that words it differently: ``number`` (it
    isn't one), ``date_as_number``, ``date``, ``order`` (day/month or month/day), ``century``,
    ``impossible_year``, ``calendar`` (no such day), ``month_of_year``, ``year``, ``month``
    or ``day``."""

    def __init__(self, message: str, kind: str = ""):
        super().__init__(message)
        self.kind = kind


def number(cell: Cell, decimal: str) -> float:
    """The number in a cell. Raises :class:`CellError` if it holds anything else."""
    if isinstance(cell, (int, float)):
        return float(cell)
    if isinstance(cell, dt.datetime):
        raise CellError(f"a date ({cell.date()}), where a number was expected", "date_as_number")
    text = str(cell).strip().replace("−", "-")  # a typographic minus sign
    if not _NUMBER[decimal].fullmatch(text):
        raise CellError(f"{cell!r} is not a number", "number")
    return float(text.replace(",", "."))


def matches(cell: Cell, codes: tuple[str, ...]) -> bool:
    """Whether a cell is one of the codes: the same text in any case, or the same number
    (``-99.9`` matches ``-99,9`` and ``-99.90``)."""
    for code in codes:
        if isinstance(cell, str) and cell.strip().casefold() == code.strip().casefold():
            return True
        try:
            wanted = float(code.replace(",", "."))
            value = cell if isinstance(cell, (int, float)) else number(_dotted(cell), ".")
        except (ValueError, TypeError, AttributeError):
            continue
        if value == wanted:
            return True
    return False


def _dotted(cell: Cell) -> Cell:
    return cell.replace(",", ".") if isinstance(cell, str) else cell


class NoSuchDay(CellError):
    """A date that isn't in the calendar, such as 30 February."""


def date_parts(text: str) -> tuple[tuple[int, int, int], str] | None:
    """The three numbers of a date written with numbers, in the order written, and the
    order if it is certain (``ymd`` when the year comes first), else ``""``.

    None if the text isn't such a date. ``1 Jan 1961`` gives its parts as ``dmy``."""
    text = _TIME.sub("", text.strip())
    if m := _COMPACT_DATE.fullmatch(text):
        return (int(m[1]), int(m[2]), int(m[3])), "ymd"
    if m := _NUMERIC_DATE.fullmatch(text):
        parts = (int(m[1]), int(m[3]), int(m[4]))
        if len(m[1]) == 4:
            return parts, "ymd"
        return (parts, "") if len(m[1]) <= 2 and len(m[4]) in (2, 4) else None
    if m := _NAMED_DATE.fullmatch(text):
        name = m[2].casefold()[:3]
        if name in _MONTHS and len(m[3]) in (2, 4):
            return (int(m[1]), _MONTHS.index(name) + 1, int(m[3])), "dmy"
    return None


def has_time(cell: Cell) -> bool:
    if isinstance(cell, dt.datetime):
        return cell.time() != dt.time()
    return isinstance(cell, str) and bool(_TIME.search(cell.strip()))


def date(
    cell: Cell,
    order: str | None = None,
    first_year: int | None = None,
    epoch: dt.datetime | None = None,
) -> dt.date:
    """The date in a cell, leaving out a time of day.

    ``order`` is needed when the text gives the year last, ``first_year`` when it has two
    digits. A number is ``19610131``, or a workbook's day number (``epoch`` is its day 0).
    """
    if isinstance(cell, dt.datetime):
        return cell.date()
    if isinstance(cell, float) and cell.is_integer():
        cell = int(cell)
    if isinstance(cell, int):
        if 1000_01_01 <= cell <= 9999_12_31:
            return _date(cell // 10000, cell // 100 % 100, cell % 100, cell)
        if epoch is not None and 0 < cell < 1000_01_01:
            from openpyxl.utils.datetime import from_excel

            return from_excel(cell, epoch=epoch).date()
        raise CellError(f"{cell!r} is not a date", "date")
    if not isinstance(cell, str) or (found := date_parts(cell)) is None:
        raise CellError(f"{cell!r} is not a date", "date")
    parts, certain = found
    order = certain or order
    if not order:
        raise CellError(f"{cell!r}: day/month or month/day?", "order")
    named = dict(zip(order, parts, strict=True))
    year = full_year(named["y"], first_year, cell)
    return _date(year, named["m"], named["d"], cell)


def full_year(year: int, first_year: int | None, cell: Cell) -> int:
    """A year; one with two digits is in the 100 years from ``first_year``."""
    if year >= 100:
        return year
    if first_year is None:
        raise CellError(
            f"{cell!r}: the year has two digits, so the century is not known", "century"
        )
    year += first_year // 100 * 100
    return year + 100 if year < first_year else year


def _date(year: int, month: int, day: int, cell: Cell) -> dt.date:
    if not FIRST_YEAR <= year <= LAST_YEAR:
        raise CellError(f"{cell!r}: the year {year} is not possible", "impossible_year")
    try:
        return dt.date(year, month, day)
    except ValueError:
        raise NoSuchDay(f"{cell!r} is not a date in the calendar", "calendar") from None


def year_month(cell: Cell) -> tuple[int, int]:
    """A month: ``1961-01``, ``196101``, ``01/1961`` or any date in it."""
    if isinstance(cell, dt.datetime):
        return cell.year, cell.month
    text = str(int(cell)) if isinstance(cell, float) and cell.is_integer() else str(cell).strip()
    if m := re.fullmatch(r"(\d{4})[-/. ]?(\d{1,2})", text):
        year, month = int(m[1]), int(m[2])
    elif m := re.fullmatch(r"(\d{1,2})[-/. ](\d{4})", text):
        year, month = int(m[2]), int(m[1])
    else:
        found = date_parts(text)
        if found is None or found[1] != "ymd":
            raise CellError(f"{cell!r} is not a year and month", "month_of_year")
        year, month = found[0][:2]
    if not (1 <= month <= 12 and FIRST_YEAR <= year <= LAST_YEAR):
        raise CellError(f"{cell!r} is not a year and month", "month_of_year")
    return year, month


def whole(cell: Cell, low: int, high: int, what: str) -> int:
    """A year, month or day number in its own column. A month may be a name (``Jan``)."""
    if what == "month" and isinstance(cell, str) and cell.strip()[:3].casefold() in _MONTHS:
        return _MONTHS.index(cell.strip()[:3].casefold()) + 1
    try:
        value = float(cell) if isinstance(cell, (int, float)) else float(str(cell).strip())
    except ValueError:
        value = float("nan")
    if not value.is_integer() or not low <= value <= high:
        raise CellError(f"{cell!r} is not a {what}", what)
    return int(value)
