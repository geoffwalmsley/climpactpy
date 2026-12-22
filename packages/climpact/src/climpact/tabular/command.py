"""``climpact convert``."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from climpact.io.output_files import software_credit
from climpact.tabular.convert import Conversion, combine, convert, write_station_file
from climpact.tabular.guess import Question, guess
from climpact.tabular.mapping import (
    DATE_ORDERS,
    DECIMALS,
    PRCP_UNITS,
    TEMP_UNITS,
    VARIABLES,
    Mapping,
    MappingError,
)
from climpact.tabular.table import Table, TableError, open_table


def _column(text: str) -> str | int:
    return int(text) if text.isdigit() else text


def _codes(texts: list[str]) -> tuple[str, ...]:
    return tuple(t.strip() for t in texts if t.strip().casefold() != "none")


def _elements(text: str) -> dict[str, str]:
    out = {}
    for part in text.split(","):
        variable, sep, word = part.partition("=")
        if not sep or variable.strip() not in VARIABLES or not word.strip():
            raise argparse.ArgumentTypeError("expected prcp=WORD,tmax=WORD,tmin=WORD")
        out[variable.strip()] = word.strip()
    return out


# The options that are settings of the mapping, by the setting's name.
_COLUMNS = {
    "date": "the date column",
    "year": "the year column, when year, month and day have their own",
    "month": "the month column",
    "day": "the day column",
    "prcp": "the rain column",
    "tmax": "the maximum temperature column",
    "tmin": "the minimum temperature column",
    "station": "the column that names the station, in a file with several",
}
_SETTINGS = (*_COLUMNS, "sheet", "delimiter", "header_row", "date_order", "first_year", "prcp_unit",
             "temp_unit", "decimal", "missing", "trace", "trace_value", "element", "elements",
             "variable")  # fmt: skip


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "files", type=Path, nargs="+", metavar="FILE", help="the .csv, .txt or .xlsx files"
    )
    parser.add_argument(
        "--out",
        type=Path,
        help="folder for the station files (NAME.txt) and a record of how each was made "
        "(NAME.conversion.json); without it, only show how the files would be read",
    )
    parser.add_argument(
        "--mapping", type=Path, metavar="FILE", help="read the files as this saved mapping says"
    )
    parser.add_argument(
        "--save-mapping",
        type=Path,
        metavar="FILE",
        help="save how the first file was read, to use with --mapping on others like it",
    )
    parser.add_argument(
        "--combine",
        action="store_true",
        help="join the files into one record: one file per variable, or one per decade",
    )
    parser.add_argument(
        "--name", help="station name (default: the station column, else the file name)"
    )

    columns = parser.add_argument_group("columns", "A column's name, or its number from 1.")
    for name, text in _COLUMNS.items():
        columns.add_argument(f"--{name}", type=_column, metavar="COLUMN", help=text)

    reading = parser.add_argument_group("reading the values")
    reading.add_argument("--sheet", help="the workbook's sheet")
    reading.add_argument(
        "--delimiter",
        metavar="CHARACTER",
        help="what separates the columns of a text file: tab, comma, semicolon, pipe, space "
        "(any number of them) or another character (default: found from the file)",
    )
    reading.add_argument(
        "--header-row", type=int, metavar="N", help="the row with the column names, from 1"
    )
    reading.add_argument(
        "--date-order",
        choices=DATE_ORDERS,
        help="the order of a date written with numbers: dmy is 31/01/1961",
    )
    reading.add_argument(
        "--first-year",
        type=int,
        metavar="YEAR",
        help="the first year of the record, for years with two digits",
    )
    reading.add_argument("--prcp-unit", choices=PRCP_UNITS, help="the unit of the rain")
    reading.add_argument("--temp-unit", choices=TEMP_UNITS, help="the unit of the temperatures")
    reading.add_argument("--decimal", choices=DECIMALS, help="the decimal mark")
    reading.add_argument(
        "--missing",
        action="append",
        metavar="CODE",
        help="a code that means missing, such as -999 or NA; repeat it to give every one, or "
        "give none. Blank cells are always missing. prcp=-99 is a code in the rain only",
    )
    reading.add_argument(
        "--trace",
        action="append",
        metavar="CODE",
        help="a code for a trace, rain too small to measure, such as T; repeat it for several",
    )
    reading.add_argument(
        "--trace-value",
        type=float,
        metavar="MM",
        help="the rain to use for a trace, usually 0 (default: missing)",
    )

    monthly = parser.add_argument_group(
        "a row per month", "For files with a column for each day of the month."
    )
    monthly.add_argument(
        "--element", type=_column, metavar="COLUMN", help="the column that says what a row holds"
    )
    monthly.add_argument(
        "--elements",
        type=_elements,
        metavar="WORDS",
        help="its words, such as prcp=RAIN,tmax=MAX,tmin=MIN",
    )
    monthly.add_argument(
        "--variable", choices=VARIABLES, help="what every row holds, without such a column"
    )


@dataclass
class _Read:
    """A file, read."""

    path: Path
    table: Table
    conversion: Conversion
    notes: list[str]


def _given(args: argparse.Namespace) -> dict:
    given = {name: v for name in _SETTINGS if (v := getattr(args, name)) is not None}
    for name in ("missing", "trace"):
        if name in given:
            given[name] = _codes(given[name])
    return given


def _open(path: Path, given: dict, saved: Mapping | None) -> Table:
    delimiter = given.get("delimiter") or (saved.delimiter if saved else None)
    if "sheet" in given or saved is None:
        return open_table(path, given.get("sheet"), delimiter)
    table = open_table(path, None, delimiter)
    if table.is_workbook and len(table.sheets) > 1:
        if saved.sheet not in table.sheets:
            what = f"no sheet {saved.sheet!r}" if saved.sheet else "several sheets"
            raise TableError(f"{path.name}: {what} ({', '.join(table.sheets)}): give --sheet")
        return open_table(path, saved.sheet)
    # A workbook with one sheet needs no name: a saved one may be another station's.
    return table


def _read(path: Path, given: dict, saved: Mapping | None) -> _Read | list[Question]:
    table = _open(path, given, saved)
    if saved is not None:
        return _Read(path, table, convert(table, saved.with_(**given)), [])
    found = guess(table, **given)
    if found.questions:
        return found.questions
    return _Read(path, table, convert(table, found.mapping), found.notes)


def _option(question: Question) -> str:
    """How to answer a question on the command line."""
    name = "--" + question.field.replace("_", "-")
    if question.field == "trace":
        return "--trace CODE --trace-value 0, or --missing CODE"
    if question.field == "missing":
        return "--missing CODE for each, or --missing none"
    if question.field == "date":
        return "--date COLUMN, or --year, --month and --day"
    if question.options:
        return f"{name} with one of: {', '.join(question.options)}"
    if question.field in VARIABLES:
        return "--prcp, --tmax and --tmin"
    return name


def _describe(read: _Read) -> list[str]:
    m = read.conversion.mapping
    lines = []
    if read.table.sheet is not None:
        lines.append(f"sheet {read.table.sheet}")
    lines.append(
        f"names in row {m.header_row}, data from row {m.first_row}"
        if m.header_row
        else f"no column names, data from row {m.first_row}"
    )

    def column(c) -> str:
        return f"column {c}" if isinstance(c, int) else repr(c)

    if m.date is not None:
        order = f", {m.date_order}" if m.date_order else ""
        lines.append(f"date: {column(m.date)}{order}")
    else:
        parts = [p for p in ("year", "month", "day") if getattr(m, p) is not None]
        lines.append(f"{', '.join(parts)}: {', '.join(column(getattr(m, p)) for p in parts)}")
    if m.layout == "monthly":
        what = m.variable or f"{column(m.element)} {m.elements}"
        lines.append(f"a column for each day from {column(m.day_1)}; {what}")
    else:
        for v in VARIABLES:
            if (c := getattr(m, v)) is not None:
                unit = m.prcp_unit if v == "prcp" else m.temp_unit
                lines.append(f"{v}: {column(c)}, in {unit}")
    if m.station is not None:
        lines.append(f"station: {column(m.station)}")
    lines.append(f"missing: {', '.join(('blank cells', *m.missing))}")
    if m.trace:
        value = "missing" if m.trace_value is None else f"{m.trace_value:g} mm"
        lines.append(f"trace: {', '.join(m.trace)}, read as {value}")
    return lines


def _file_name(station: str) -> str:
    name = re.sub(r"[^\w.-]+", "_", station).strip("._")
    if not name:
        raise MappingError(f"station {station!r} can't be a file name: give --name")
    return name


def _show(read: _Read) -> None:
    print(f"{read.path}:")
    for line in _describe(read):
        print(f"  {line}")
    for note in read.notes:
        print(f"  Check: {note}")
    for warning in read.conversion.warnings:
        print(f"  Warning: {warning}")
    for name, df in read.conversion.stations.items():
        first, last = df["date"].iloc[0].date(), df["date"].iloc[-1].date()
        who = f"{name}: " if name else ""
        print(f"  {who}{len(df)} days, {first} to {last}")
        if name == next(iter(read.conversion.stations)):
            shown = df.head(3).assign(date=df["date"].dt.strftime("%Y-%m-%d"))
            print("    " + shown.to_string(index=False, na_rep="missing").replace("\n", "\n    "))


def _source(read: _Read) -> dict:
    return {
        "file": read.path.name,
        "sha256": hashlib.sha256(read.path.read_bytes()).hexdigest(),
        "mapping": read.conversion.mapping.to_dict(),
        "warnings": read.conversion.warnings,
    }


def _stations(
    reads: list[_Read], args: argparse.Namespace
) -> dict[str, tuple[pd.DataFrame, list[_Read]]]:
    """What to write, by file name: each station's rows and the files they are from."""
    out: dict[str, tuple[pd.DataFrame, list[_Read]]] = {}

    def add(name: str, df: pd.DataFrame, sources: list[_Read]) -> None:
        name = _file_name(name)
        # Some systems don't tell Perth.txt from PERTH.txt.
        if same := next((n for n in out if n.casefold() == name.casefold()), None):
            if out[same][1] == sources:
                raise MappingError(
                    f"{sources[0].path.name} has stations that would share the file {name}.txt"
                    + (": --name is for one station" if args.name else f" ({same}, {name})")
                )
            raise MappingError(
                f"two files are station {name}: use --combine to join them into one record"
            )
        out[name] = (df, sources)

    if args.combine:
        for station, df in combine(r.conversion for r in reads).items():
            sources = [r for r in reads if {station, ""} & set(r.conversion.stations)]
            add(args.name or station or sources[0].path.stem, df, sources)
    else:
        for r in reads:
            for station, df in r.conversion.stations.items():
                add(args.name or station or r.path.stem, df, [r])
    return out


def convert_command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    for path in args.files:
        if not path.is_file():
            parser.error(f"file not found: {path}")
    given = _given(args)

    def failed(message: str) -> int:
        print(f"climpact convert: error: {message}", file=sys.stderr)
        return 1

    try:
        saved = Mapping.load(args.mapping) if args.mapping else None
        reads, asked = [], False
        for path in args.files:
            read = _read(path, given, saved)
            if isinstance(read, _Read):
                reads.append(read)
                _show(read)
                continue
            asked = True
            print(f"{path}: please say:", file=sys.stderr)
            for question in read:
                print(f"  {question.message}\n    {_option(question)}", file=sys.stderr)
        if asked:
            return 1
        if args.save_mapping:
            reads[0].conversion.mapping.save(args.save_mapping)
            print(f"Saved the mapping to {args.save_mapping}")
        stations = _stations(reads, args)
        if args.out is None:
            print("Nothing written: give --out to write the station files.")
            return 0
        targets = {name: args.out / f"{name}.txt" for name in stations}
        sources = {path.resolve() for path in args.files}
        for target in targets.values():
            if target.resolve() in sources:
                return failed(f"{target} is an input file: choose another --out folder")
        args.out.mkdir(parents=True, exist_ok=True)
        for name, (df, made_from) in stations.items():
            write_station_file(df, targets[name])
            record = {
                "software": software_credit(),
                "created": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "station_file": targets[name].name,
                "days": len(df),
                "sources": [_source(r) for r in made_from],
            }
            text = json.dumps(record, indent=2, ensure_ascii=False)
            (args.out / f"{name}.conversion.json").write_text(text + "\n", encoding="utf-8")
            print(f"Wrote {targets[name]}")
    except ValueError as exc:  # TableError, MappingError, ConversionError, combine's
        return failed(str(exc))
    except OSError as exc:
        return failed(f"{exc.filename}: {exc.strerror}")
    return 0
