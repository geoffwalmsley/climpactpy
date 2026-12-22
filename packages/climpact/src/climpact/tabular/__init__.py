"""Read daily station data from spreadsheets and CSV exports (#395).

Climpact reads one text format (:mod:`climpact.io.station`). This package turns the files
people have into it, in four steps:

1. :func:`open_table` reads a ``.csv``, ``.txt`` or ``.xlsx`` file as rows of cells.
2. :func:`guess` proposes a :class:`Mapping` (which column is which, the date order, the
   units, the missing codes) with what it assumed, and the questions it can't answer.
3. :func:`preview` shows some rows beside what is read from them, to check it by eye.
4. :func:`convert` applies a mapping strictly: a cell it can't read is a
   :class:`ConversionError` naming the row and column, never a guess or a silent gap.

Nothing here is part of R Climpact.
"""

from climpact.tabular.convert import (
    Attempt,
    CombineError,
    Conversion,
    ConversionError,
    Problem,
    Remark,
    attempt,
    combine,
    convert,
    station_file_text,
    write_station_file,
)
from climpact.tabular.guess import Guess, Question, Reason, guess
from climpact.tabular.mapping import Mapping, MappingError
from climpact.tabular.preview import Preview, PreviewRow, Read, preview
from climpact.tabular.table import Table, TableError, open_table

__all__ = [
    "Attempt",
    "CombineError",
    "Conversion",
    "ConversionError",
    "Guess",
    "Mapping",
    "MappingError",
    "Preview",
    "PreviewRow",
    "Problem",
    "Question",
    "Read",
    "Reason",
    "Remark",
    "Table",
    "TableError",
    "attempt",
    "combine",
    "convert",
    "guess",
    "open_table",
    "preview",
    "station_file_text",
    "write_station_file",
]
