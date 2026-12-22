"""Read a file as rows of cells, before knowing what they mean."""

from __future__ import annotations

import csv
import datetime as dt
import re
import zipfile
import zlib
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

# A cell: text (every cell of a text file), or a spreadsheet's number or date; None if blank.
Cell = str | float | int | dt.datetime | None

MAX_BYTES = 200 * 1024 * 1024  # of a text file, or of an .xlsx once unpacked
DELIMITERS = (";", "\t", "|", ",")
WHITESPACE = "space"  # the delimiter of files with columns separated by runs of spaces
_DELIMITER_NAMES = {"tab": "\t", "comma": ",", "semicolon": ";", "pipe": "|"}


class TableError(ValueError):
    """The file can't be read as a table. The message is for the user. ``kind`` is
    ``old_excel``, ``too_large``, ``web_page``, ``empty``, ``not_text``, ``quote``, ``damaged``,
    ``opendocument``, ``zip`` or ``no_openpyxl``, and "" for a wrong argument."""

    def __init__(self, message: str, kind: str = ""):
        super().__init__(message)
        self.kind = kind


@dataclass
class Table:
    """A sheet's or a text file's cells."""

    name: str  # the file's name
    rows: list[list[Cell]]  # every row of the file, so row n of the file is rows[n - 1]
    sheet: str | None = None
    sheets: list[str] = field(default_factory=list)  # every sheet of a workbook
    delimiter: str | None = None  # of a text file
    epoch: dt.datetime | None = None  # day 0 of a workbook's date numbers

    @property
    def is_workbook(self) -> bool:
        return self.sheet is not None

    def cell(self, row: int, column: int) -> Cell:
        """The cell at a row (1-based, as the file shows it) and column (0-based)."""
        cells = self.rows[row - 1]
        return cells[column] if column < len(cells) else None

    @property
    def width(self) -> int:
        return max((len(row) for row in self.rows), default=0)


def is_blank(cell: Cell) -> bool:
    return cell is None or (isinstance(cell, str) and not cell.strip())


def open_table(
    path: str | Path,
    sheet: str | None = None,
    delimiter: str | None = None,
    max_bytes: int = MAX_BYTES,
) -> Table:
    """The cells of a ``.csv``, ``.txt`` or ``.xlsx`` file, told apart by their content.

    ``sheet`` is a workbook's sheet (default: the only one with data, else the first).
    ``delimiter`` is a text file's (default: found from its first lines): a character,
    ``tab``, ``comma``, ``semicolon``, ``pipe`` or ``space`` (runs of spaces).
    """
    path = Path(path)
    with path.open("rb") as f:
        head = f.read(8)
    if head.startswith(b"PK"):
        return _open_workbook(path, sheet, max_bytes)
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        raise TableError(
            f"{path.name}: this is an old Excel file (.xls). Open it in Excel or LibreOffice "
            "and save it as .xlsx or .csv",
            "old_excel",
        )
    if sheet is not None:
        raise TableError(f"{path.name}: a text file has no sheets")
    if path.stat().st_size > max_bytes:
        raise TableError(f"{path.name}: larger than {max_bytes // 2**20} MB", "too_large")
    text = _decode(path.read_bytes(), path.name)
    if re.match(r"\s*<(!doctype|html|\?xml)", text[:200], re.IGNORECASE):
        raise TableError(f"{path.name}: this is a web page, not a file of data", "web_page")
    text = text.replace("\r\n", "\n").replace("\r", "\n").rstrip("\x1a")  # old Mac and DOS files
    if delimiter is None:
        delimiter = find_delimiter(text)
    delimiter = _DELIMITER_NAMES.get(delimiter, delimiter)
    if delimiter != WHITESPACE and len(delimiter) != 1:
        raise TableError(f"the delimiter is one character, or {WHITESPACE!r}: got {delimiter!r}")
    if delimiter == WHITESPACE:
        same = _Same()
        rows = [[same(c) for c in _split_spaces(line)] for line in text.splitlines()]
    else:
        rows = _csv_rows(text, delimiter, path.name)
    if not any(not is_blank(c) for row in rows for c in row):
        raise TableError(f"{path.name}: the file is empty", "empty")
    return Table(path.name, rows, delimiter=delimiter)


def _decode(data: bytes, name: str) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    if b"\x00" in data[:4096]:
        raise TableError(f"{name}: this is not a text file or an .xlsx workbook", "not_text")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")  # Excel's "CSV" in Western Europe


def _split_spaces(line: str) -> list[Cell]:
    """A line's cells, separated by runs of spaces. Quoted ones can hold spaces (R's
    ``write.table``), and lose their quotation marks."""
    if '"' not in line:
        return line.split()
    return [quoted or bare for quoted, bare in re.findall(r'"([^"]*)"|([^\s"]+)', line)]


class _Same:
    """Equal cells as one object. A long record has few different values, so its cells take
    a fifth of the memory."""

    def __init__(self):
        self.seen: dict[type, dict[Cell, Cell]] = {}

    def __call__(self, cell: Cell) -> Cell:
        # By type, as 1 and 1.0 are equal but are not shown the same.
        return self.seen.setdefault(type(cell), {}).setdefault(cell, cell)


def _lines(text: str) -> Iterator[str]:
    """The lines with their ends, one at a time (``io.StringIO`` takes four bytes a letter)."""
    start = 0
    while end := text.find("\n", start) + 1:
        yield text[start:end]
        start = end
    if start < len(text):
        yield text[start:]


def _csv_rows(text: str, delimiter: str, name: str) -> list[list[Cell]]:
    """The CSV's rows, one a line of the file: a quoted cell with line breaks leaves the
    lines it covers empty, so that row numbers are the file's."""
    reader = csv.reader(_lines(text), delimiter=delimiter)
    rows: list[list[Cell]] = []
    same = _Same()
    line = 0  # the last one read
    try:
        for cells in reader:
            first, line = line + 1, reader.line_num
            while len(rows) < reader.line_num - 1:
                rows.append([])
            # A quotation mark that is never closed takes in whole rows up to the next one.
            if any(line.count(delimiter) >= 2 for c in cells for line in c.split("\n")[1:]):
                raise TableError(
                    f"{name}: a quotation mark in line {first} is not closed until line "
                    f"{reader.line_num}, so the rows between can't be read. Remove it",
                    "quote",
                )
            rows.append([same(c.strip()) for c in cells])
    except csv.Error as exc:
        raise TableError(f"{name}: line {reader.line_num}: {exc}", "damaged") from None
    return rows


def find_delimiter(text: str) -> str:
    """The delimiter that splits most lines into the same number of columns. It looks at the
    middle of the file, since an export can begin with a page of notes.

    Semicolons, tabs and bars win over commas, which may be decimal marks. A line of a
    file separated by spaces has none of them."""
    lines = [line for line in text.splitlines() if line.strip()]
    middle = max(len(lines) // 2 - 30, 0)
    lines = lines[middle : middle + 60]
    best, best_score = WHITESPACE, 0.0
    for delimiter in DELIMITERS:
        counts = Counter(line.count(delimiter) for line in lines)
        counts.pop(0, None)
        if not counts:
            continue
        columns, agreeing = counts.most_common(1)[0]
        share = agreeing / len(lines)
        if share > 0.5 and share > best_score + (0.2 if best != WHITESPACE else 0):
            best, best_score = delimiter, share
        del columns
    if best == "," and _decimal_commas(lines):
        return WHITESPACE
    return best


def _decimal_commas(lines: list[str]) -> bool:
    """Whether the lines are split by spaces and their commas are decimal marks
    (``1961 1 1 0,0 12,5 3,1``). Some of the numbers may have a point."""
    number = re.compile(r"[+-]?\d+([,.]\d+)?|\d+([-/.])\d+\2\d+")  # or a date
    data = [
        line
        for line in lines
        if len(cells := line.split()) >= 2 and all(map(number.fullmatch, cells))
    ]
    return len(data) > len(lines) / 2


# ---- workbooks ---------------------------------------------------------------------------


def _open_workbook(path: Path, sheet: str | None, max_bytes: int) -> Table:
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            # zipfile reads no more of a member than the size its header declares.
            size = sum(info.file_size for info in z.infolist())
    except zipfile.BadZipFile:
        raise TableError(
            f"{path.name}: the file is damaged, or not a workbook", "damaged"
        ) from None
    if "xl/workbook.xml" not in names:
        kind = "an OpenDocument file" if "content.xml" in names else "a zip file"
        raise TableError(
            f"{path.name}: this is {kind}, not an .xlsx workbook. Save it as .xlsx",
            "opendocument" if "content.xml" in names else "zip",
        )
    if size > max_bytes:
        raise TableError(
            f"{path.name}: larger than {max_bytes // 2**20} MB when unpacked", "too_large"
        )
    try:
        import openpyxl
        from openpyxl.utils.exceptions import InvalidFileException
    except ImportError:
        raise TableError(
            "reading .xlsx files needs openpyxl: pip install 'climpact[excel]', or save the "
            "sheet as .csv",
            "no_openpyxl",
        ) from None
    damaged = (InvalidFileException, zipfile.BadZipFile, zlib.error, EOFError, KeyError,
               ValueError, TypeError, SyntaxError)  # fmt: skip
    try:
        # data_only: the values Excel last calculated, not the formulas.
        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except damaged as exc:
        raise TableError(f"{path.name}: the workbook can't be read ({exc})", "damaged") from None
    try:
        sheets = [ws.title for ws in book.worksheets]
        if sheet is not None and sheet not in sheets:
            raise TableError(f"{path.name}: no sheet {sheet!r} (sheets: {', '.join(sheets)})")
        read = {}
        for ws in book.worksheets:
            if sheet is None or ws.title == sheet:
                read[ws.title] = _sheet_rows(ws)
    except TableError:
        raise
    except damaged as exc:
        raise TableError(f"{path.name}: the workbook can't be read ({exc})", "damaged") from None
    finally:
        book.close()
    with_data = [t for t, rows in read.items() if any(not is_blank(c) for r in rows for c in r)]
    if not with_data:
        raise TableError(f"{path.name}: " + (f"sheet {sheet!r}" if sheet else "every sheet")
                         + " is empty", "empty")  # fmt: skip
    chosen = sheet if sheet is not None else with_data[0]
    return Table(
        path.name,
        read[chosen],
        sheet=chosen,
        sheets=with_data if sheet is None else sheets,
        epoch=book.epoch,
    )


def _sheet_rows(ws) -> list[list[Cell]]:
    # A sheet's stated size can be wrong, or a million empty rows: read what is there.
    ws.reset_dimensions()
    rows: list[list[Cell]] = []
    same = _Same()
    for cells in ws.iter_rows(values_only=True):
        row = [same(_workbook_cell(c)) for c in cells]
        while row and row[-1] is None:
            row.pop()
        rows.append(row)
    while rows and not rows[-1]:
        rows.pop()
    return rows


def _workbook_cell(value) -> Cell:
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, dt.datetime):
        # A date kept as a fraction of a day can fall just short of midnight.
        if value.time() >= dt.time(23, 59, 59):
            return (value + dt.timedelta(seconds=1)).replace(hour=0, minute=0, second=0,
                                                             microsecond=0)  # fmt: skip
        return value
    if isinstance(value, dt.date):
        return dt.datetime(value.year, value.month, value.day)
    if isinstance(value, (dt.time, dt.timedelta)):
        return str(value)
    if isinstance(value, str):
        return value.strip() or None
    return value
