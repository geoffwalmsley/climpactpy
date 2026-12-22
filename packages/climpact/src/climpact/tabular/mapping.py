"""What each column of a table is: the settings a conversion is made with."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path

VARIABLES = ("prcp", "tmax", "tmin")

# What the values are in: 0.1mm is tenths of a millimetre, 0.01in hundredths of an inch.
PRCP_UNITS = ("mm", "0.1mm", "cm", "in", "0.01in")
TEMP_UNITS = ("C", "0.1C", "F", "K")
DATE_ORDERS = ("ymd", "dmy", "mdy")
DECIMALS = (".", ",")

# A column: its name in the header row, or its number, from 1.
Column = str | int


class MappingError(ValueError):
    """The mapping is not complete or not valid. The message is for the user. ``kind`` is set
    for what a file can be the cause of: ``no_data`` (no rows of daily data),
    ``units_differ`` (tmax's and tmin's), ``names`` (they don't fit the data's columns),
    ``no_name`` (a column's isn't there), ``two_names`` or ``start`` (data above the first
    row)."""

    def __init__(self, message: str, kind: str = ""):
        super().__init__(message)
        self.kind = kind


@dataclass(frozen=True)
class Mapping:
    """How to read a table. Columns are header names, or numbers from 1.

    ``layout`` is ``daily`` (a row per day) or ``monthly`` (a row per month, with a column
    per day). The date is ``date``, or ``year``, ``month`` and ``day`` (no ``day`` in the
    monthly layout). ``date_order`` is needed when ``date`` is text such as 01/02/1961.
    """

    layout: str = "daily"
    sheet: str | None = None
    delimiter: str | None = None  # of a text file; None: found from the file
    header_row: int | None = None  # from 1; None: the file has no column names
    first_row: int = 1  # the first row of data
    station: Column | None = None

    date: Column | None = None
    date_order: str | None = None
    first_year: int | None = None  # two-digit years are the 100 years from this one
    year: Column | None = None
    month: Column | None = None
    day: Column | None = None

    prcp: Column | None = None
    tmax: Column | None = None
    tmin: Column | None = None

    # The monthly layout: the column of day 1 and the distance to day 2's, then what the
    # rows hold: a column saying so with its words for each variable, or one variable.
    day_1: Column | None = None
    day_step: int = 1
    element: Column | None = None
    elements: dict[str, str] = field(default_factory=dict)  # {"prcp": "RAIN", ...}
    variable: str | None = None

    prcp_unit: str = "mm"
    temp_unit: str = "C"
    decimal: str = "."
    # Besides blank cells. "prcp=-99" is a code in the rain only, for a file where -99 is
    # also a temperature.
    missing: tuple[str, ...] = ()
    trace: tuple[str, ...] = ()  # codes for rain too small to measure
    trace_value: float | None = None  # in mm; None: missing

    def missing_codes(self, variable: str) -> tuple[str, ...]:
        """The codes for missing in one variable."""
        out = []
        for code in self.missing:
            only, sep, rest = code.partition("=")
            if sep and only in VARIABLES:
                if only == variable:
                    out.append(rest)
            else:
                out.append(code)
        return tuple(out)

    # ---- checking --------------------------------------------------------------------

    def check(self) -> None:
        """Raise :class:`MappingError` for the first thing that is missing or wrong."""

        def one_of(name, allowed):
            if getattr(self, name) not in allowed:
                raise MappingError(
                    f"{name} is {getattr(self, name)!r}: expected one of {', '.join(allowed)}"
                )

        one_of("layout", ("daily", "monthly"))
        one_of("prcp_unit", PRCP_UNITS)
        one_of("temp_unit", TEMP_UNITS)
        one_of("decimal", DECIMALS)
        if self.date_order is not None:
            one_of("date_order", DATE_ORDERS)
        if self.first_row < 1 or (self.header_row is not None and self.header_row < 1):
            raise MappingError("rows are numbered from 1")
        if self.header_row is not None and self.first_row <= self.header_row:
            raise MappingError("the first row of data comes after the header row")
        if self.date is None and (self.year is None or self.month is None):
            raise MappingError("give the date column, or the year, month and day columns")
        if self.date is not None and (self.year, self.month, self.day) != (None, None, None):
            raise MappingError("give the date column or the year, month and day columns, not both")
        if self.layout == "daily":
            if self.date is None and self.day is None:
                raise MappingError("give the date column, or the year, month and day columns")
            if all(getattr(self, v) is None for v in VARIABLES):
                raise MappingError("give at least one of the prcp, tmax and tmin columns")
        else:
            if self.day_1 is None or self.day_step < 1:
                raise MappingError("give the column of day 1")
            if (self.element is None) == (self.variable is None):
                raise MappingError(
                    "say what the rows hold: the column that names it, or one variable"
                )
            if self.variable is not None:
                one_of("variable", VARIABLES)
            elif not self.elements or not set(self.elements) <= set(VARIABLES):
                raise MappingError("give the element column's word for prcp, tmax or tmin")
        used = [
            c
            for name in ("station", "date", "year", "month", "day", "element", *VARIABLES)
            if (c := getattr(self, name)) is not None
        ]
        twice = {c for c in used if used.count(c) > 1}
        if twice:
            raise MappingError(f"column {twice.pop()!r} is used twice")

    # ---- saving ----------------------------------------------------------------------

    def to_dict(self) -> dict:
        """The settings that are not the defaults, as plain values."""
        default = Mapping()
        out = {k: v for k, v in asdict(self).items() if v != getattr(default, k)}
        # The ones a reader wants to see even when they are the default.
        out.update(layout=self.layout, prcp_unit=self.prcp_unit, temp_unit=self.temp_unit)
        return {k: list(v) if isinstance(v, tuple) else v for k, v in out.items()}

    @classmethod
    def from_dict(cls, data: dict) -> Mapping:
        if not isinstance(data, dict):
            raise MappingError("a mapping is a JSON object")
        kinds = {
            "header_row": int, "first_row": int, "first_year": int, "day_step": int,
            "elements": dict, "missing": list, "trace": list, "trace_value": (int, float),
        }  # fmt: skip
        columns = ("station", "date", "year", "month", "day", "day_1", "element", *VARIABLES)
        known = {f.name for f in fields(cls)}
        for key, value in data.items():
            if key not in known:
                raise MappingError(f"unknown setting {key!r}")
            kind = kinds.get(key, (str, int) if key in columns else str)
            if value is not None and (isinstance(value, bool) or not isinstance(value, kind)):
                raise MappingError(f"{key}: {value!r} is not valid")
        data = dict(data)
        if data.get("elements"):
            data["elements"] = {str(k): str(v) for k, v in data["elements"].items()}
        for key in ("missing", "trace"):
            if data.get(key) is not None:
                data[key] = tuple(str(v) for v in data[key])
        for key in [k for k, v in data.items() if v is None]:
            if key not in ("header_row",):
                del data[key]
        return cls(**data)

    def save(self, path: str | Path) -> None:
        text = json.dumps(self.to_dict(), indent=2, ensure_ascii=False)
        Path(path).write_text(text + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> Mapping:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise MappingError(f"{path}: not a mapping file ({exc})") from None
        try:
            return cls.from_dict(data)
        except MappingError as exc:
            raise MappingError(f"{path}: {exc}") from None

    def with_(self, **changes) -> Mapping:
        return replace(self, **changes)
