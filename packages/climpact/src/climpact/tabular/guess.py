"""Propose a mapping for a table, and say what it doesn't know.

The proposal comes with :class:`Question`\\ s, which must be answered before converting
(day/month or month/day, a code for trace rain), and with notes on what was assumed and is
worth a look (millimetres, since no unit is given). A question is answered by giving the
setting: a setting passed to :func:`guess` is never second-guessed.

Questions and reasons have what they are about as ``facts``, so that a program can word
them itself, in another language or for several files at once.
"""

from __future__ import annotations

import datetime as dt
import re
import statistics
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

from climpact.tabular import cells
from climpact.tabular.mapping import PRCP_UNITS, TEMP_UNITS, VARIABLES, Mapping, MappingError
from climpact.tabular.rows import (
    after_header,
    before_notes,
    filled,
    first_data,
    has_hour,
    is_compact_date,
    is_data,
    is_date,
    is_number,
    is_units_row,
    plain,
    rows_of_codes,
)
from climpact.tabular.table import WHITESPACE, Cell, Table, is_blank


@dataclass(frozen=True)
class Question:
    """Something the user must say. ``field`` is the :class:`Mapping` setting that answers
    it, ``options`` its possible values if they are few.

    ``facts`` by field: ``codes`` (how many times each is there) and ``rows`` (the first row
    of each) of ``trace`` and ``missing``, and ``known``, the sure missing codes;
    ``example`` and ``row`` of ``date_order`` (with its ``parts``, three numbers) and
    ``first_year``; ``comma`` and ``point`` of ``decimal``; ``columns``, as a mapping names
    them, when several fit; ``most`` of ``prcp_unit``; ``typical`` of ``temp_unit``."""

    field: str
    message: str
    options: tuple[str, ...] = ()
    facts: dict = field(default_factory=dict, compare=False)


@dataclass(frozen=True)
class Reason:
    """Why a setting is what it is. ``kind`` is

    - ``given``: the user's;
    - ``file``: plain from the file;
    - ``name``: a column's name says so, or a row of units under it;
    - ``notes``: the notes above the names say so;
    - ``cell``: one cell settles it, ``text`` in ``row``;
    - ``assumed``: nothing in the file says so, and it is worth a look."""

    kind: str
    facts: dict = field(default_factory=dict, compare=False)


@dataclass
class Guess:
    mapping: Mapping
    questions: list[Question] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # assumed: worth checking
    reasons: dict[str, Reason] = field(default_factory=dict)  # by the mapping's setting

    def open_codes(self) -> tuple[str, ...]:
        """The codes that are asked about: a trace or a value, missing or a value."""
        asked = (q for q in self.questions if q.field in ("missing", "trace"))
        return tuple(code for q in asked for code in q.facts["codes"])

    def tentative(self) -> Mapping | None:
        """A mapping to look at the file with before the questions are answered: codes that
        are asked about count as missing. None if the dates or columns can't be read yet."""
        asked = {q.field for q in self.questions}
        if asked - {"missing", "trace", "prcp_unit", "temp_unit", "sheet"}:
            return None
        return self.mapping.with_(missing=(*self.mapping.missing, *self.open_codes()))


# ---- column names ------------------------------------------------------------------------

# Words in column names, without accents, in the languages most exports use. Exact names
# first, then patterns.
_EXACT = {
    "date": "yyyymmdd ymd date fecha data datum obsdate observationdate dates datetime messdatum",
    "year": "year yr yyyy ano annee an jahr anno years",
    "month": "month mon mo mm mes mois monat mese months",
    "day": "day dd dy dia jour tag giorno days",
    "station": "station stn stationid stationname stationnumber stationcode stnid id "
    "estacion codestacion stationsid bureauofmeteorologystationnumber wmo wmoid site name "
    "nombre nom",
    "prcp": "prcp pr prec precip rr rain rainfall precipitation ppt pcp pp rsk precipitacion "
    "lluvia precipitations pluie niederschlag chuva prectot precipitacao rainfallamount r",
    "tmax": "tmax tx tasmax maxt maxtemp tempmax txk tmaxima tmx xt temperaturemax "
    "maximumtemperature maxtemperature maximum max temperaturamaxima temperaturemaximale",
    "tmin": "tmin tn tasmin mint mintemp tempmin tnk tminima tmn nt temperaturemin "
    "minimumtemperature mintemperature minimum min temperaturaminima temperatureminimale",
    "element": "element elem variable parameter param elementcode elemento",
}
EXACT = {role: set(words.split()) for role, words in _EXACT.items()}
_PATTERNS = {
    "prcp": re.compile(
        r"rain|precip|pluie|lluvia|chuva|niederschlag|neerslag|nederbord|nedbor|pioggia|prcp"
    ),
    "tmax": re.compile(r"(max.*(temp|tair)|(temp|tair).*max|\btx\b|tmax)"),
    "tmin": re.compile(r"(min.*(temp|tair)|(temp|tair).*min|\btn\b|tmin)"),
    "date": re.compile(r"\bdate\b|\bfecha\b|\bdatum\b"),
    "station": re.compile(r"station|estacion"),
}
# Columns about a value, not the value.
_ABOUT = re.compile(
    r"quality|flag|\bqc\b|\bqn\b|attribut|period|accum|\btime\b|hour|source|normal|mean|"
    r"average|\bavg\b|days of|number of|anomal|latitude|longitude|elevation|departure|grass|"
    r"ground|soil|\b5 ?cm\b|\bwet bulb|\bdew\b|\bsea\b|days with|rain days|unit"
)
_UNIT_WORDS = {
    "prcp": [
        ("mm", re.compile(r"mm\b|millim|\bl ?/ ?m ?(2|\^2|²)")),
        ("cm", re.compile(r"\bcm\b|centim")),
        # "in" only at the end or in brackets: "rain in 24h" is not in inches.
        ("in", re.compile(r"\binch(es)?\b|\bins\b|[(\[/ .,]in\.?[)\]]?$|[(\[]in\.?[)\]]|\"|pulgada"
                          r"|polegada|\bpouce|\bzoll\b")),
    ],
    "temp": [
        ("F", re.compile(r"fahrenheit|\bdeg(ree)?s? ?f\b|°f|\bf\b|degf")),
        ("K", re.compile(r"kelvin|\bk\b|°k")),
        ("C", re.compile(r"celsius|centigrad|\bdeg(ree)?s? ?c\b|°c|\bc\b|degc")),
    ],
}  # fmt: skip
# Values written as whole numbers of a tenth or a hundredth.
_TENTHS = re.compile(
    r"\b0[.,]1 ?(?!\d)|tenth|\b1 ?/ ?10\b|[x*×] ?10\b|/ ?10\b|zehntel|dixieme|decima|decimo"
)
_HUNDREDTHS = re.compile(r"\b0[.,]01\b|hundredth|\b1 ?/ ?100\b|[x*×] ?100\b|/ ?100\b|centesim")
_SCALED = {("mm", 10): "0.1mm", ("in", 100): "0.01in", ("C", 10): "0.1C"}
UNKNOWN = "?"  # the name gives a unit this package doesn't read

# Codes for missing. Text ones, and numbers no rain or temperature has.
_MISSING_TEXT = {
    "na", "n/a", "#n/a", "nan", "null", "none", "missing", "miss", "-", "--", "---", "m", "x",
    "nd", "n.d.", "s/d", "sd", "*", "**", ".", "..", "...", "?", "/", "//", "///",
}  # fmt: skip
_MISSING_NEGATIVE = {-88.8, -99.0, -99.9, -99.99, -999.0, -999.9, -999.99, -888.8, -888.0,
                     -9999.0, -9999.9, -9999.99, -99999.0, -32768.0, -32767.0, -7777.0,
                     -8888.0, -6999.0}  # fmt: skip
_MISSING_POSITIVE = {
    99.0,
    99.9,
    99.99,
    999.0,
    999.9,
    999.99,
    9999.0,
    9999.9,
    99999.0,
    888.8,
    8888.0,
}
_TRACE = {"t", "tr", "tr.", "trace", "traces", "tz", "trza", "ip", "inap", "nil"}

_ELEMENT_WORDS = {v: EXACT[v] - {"r", "maximum", "minimum"} | w for v, w in {
    "prcp": {"12", "005", "5"}, "tmax": {"max", "002"}, "tmin": {"min", "003"},
}.items()}  # fmt: skip
_DAY_NAME = re.compile(r"(?:d|day|dia|jour|value|val|v)?[ _-]?0*(\d{1,2})")


def _bare(name: str) -> str:
    """The name without its unit in brackets and punctuation, to look up in ``EXACT``."""
    name = re.sub(r"[(\[].*?[)\]]", "", name)
    name = re.sub(r"\b(mm|°?c|°?f|deg[cf]|inch(es)?)\b\s*$", "", name.strip()) or name
    return re.sub(r"[^a-z0-9]", "", name)


def _unit(name: str, variable: str) -> str | None:
    """The unit a column name gives, ``UNKNOWN`` for one that can't be read (hundredths of
    a mm), None if it gives none."""
    kind = "prcp" if variable == "prcp" else "temp"
    unit = next((unit for unit, words in _UNIT_WORDS[kind] if words.search(name)), None)
    scale = 100 if _HUNDREDTHS.search(name) else 10 if _TENTHS.search(name) else 1
    if scale == 1:
        return unit
    return _SCALED.get((unit, scale), UNKNOWN)


def column_role(name: str) -> str | None:
    """What a column's name says it holds: a :class:`Mapping` column, or None."""
    name = plain(name)
    for role, names in EXACT.items():
        if _bare(name) in names:
            return role
    for role, pattern in _PATTERNS.items():
        if pattern.search(name) and not _ABOUT.search(name):
            return role
    return None


def column_unit(name: str, variable: str) -> str | None:
    """The unit a column's name gives, ``?`` for one that can't be read, None for none."""
    return _unit(plain(name), variable)


# ---- rows --------------------------------------------------------------------------------


def _find_rows(table: Table) -> tuple[int | None, int]:
    """The header row and the first row of data."""
    numbers = before_notes(table, filled(table))
    for i, number in enumerate(numbers):
        row = table.rows[number - 1]
        # A row of day numbers (1 2 3 ... 31) is the header of the monthly layout.
        if _day_columns(row) is not None:
            return number, after_header(table, number)
        if is_data(row) and all(is_data(table.rows[n - 1]) for n in numbers[i : i + 4]):
            for above in reversed(numbers[max(i - 2, 0) : i]):
                names = [c for c in table.rows[above - 1] if not is_blank(c)]
                words = [c for c in names if not is_number(c) and not is_date(c)]
                if len(words) >= 2 and len(words) > len(names) / 2 and not is_units_row(names):
                    return above, after_header(table, above)
            return None, number
    raise MappingError(f"{table.name}: no rows of daily data were found", "no_data")


def _day_columns(row: list[Cell]) -> tuple[int, int] | None:
    """Where columns named for the days 1 to 31 start, and the distance between them."""
    at: dict[int, int] = {}
    for i, cell in enumerate(row):
        if is_blank(cell):
            continue
        text = str(int(cell)) if isinstance(cell, float) and cell.is_integer() else plain(cell)
        if (m := _DAY_NAME.fullmatch(text)) and 1 <= int(m[1]) <= 31:
            at.setdefault(int(m[1]), i)
    if len(at) < 31:
        return None
    step = at[2] - at[1]
    if step < 1 or any(at[d] != at[1] + (d - 1) * step for d in range(1, 32)):
        return None
    return at[1], step


# ---- the proposal ------------------------------------------------------------------------


class _Guesser:
    def __init__(self, table: Table, given: dict):
        self.table = table
        self.value_columns: list[int] = []  # where the values are, from 0
        self.given = given  # the user's settings, which are never changed
        self.found: dict = {}
        self.questions: list[Question] = []
        self.notes: list[str] = []
        self.reasons: dict[str, Reason] = {}
        self.doubtful: tuple[str, ...] = ()  # codes asked about: not used to judge the units

    def get(self, name: str):
        return self.given.get(name, self.found.get(name))

    def set(self, name: str, value, why: str = "file", **facts) -> None:
        if name not in self.given:
            self.found[name] = value
            self.reasons[name] = Reason(why, facts)

    def ask(self, name: str, message: str, options: tuple[str, ...] = (), **facts) -> None:
        if name not in self.given:
            self.questions.append(Question(name, message, options, facts))

    # ---- columns ---------------------------------------------------------------------

    def index(self, column) -> int | None:
        """A column's position from 0, or None if the file doesn't have it."""
        if column is None:
            return None
        if isinstance(column, int):
            return column - 1
        for i, name in enumerate(self.header):
            if name == plain(column):
                return i
        return None

    def ref(self, i: int):
        """How a mapping names column ``i``: by its name when that is unique."""
        return column_ref(self.table, self.header_row, i)

    def values(self, i: int, limit: int | None = None) -> list[Cell]:
        """The cells of column ``i`` that are not blank, in the first ``limit`` rows of data."""
        end = None if limit is None else self.first_row - 1 + limit
        rows = self.table.rows[self.first_row - 1 : end]
        return [c for row in rows if i < len(row) and not is_blank(c := row[i])]

    def row_of(self, text: str) -> int | None:
        """The first row where a value is written as ``text``."""
        for n, row in enumerate(self.table.rows[self.first_row - 1 :], start=self.first_row):
            if any(i < len(row) and isinstance(row[i], str) and row[i].strip() == text
                   for i in self.value_columns):  # fmt: skip
                return n
        return None

    def rows_of(self, codes: Iterable[str]) -> dict[str, int]:
        """The first row of each code, among the values."""
        return rows_of_codes(
            self.table, self.first_row, dict.fromkeys(codes, tuple(self.value_columns))
        )

    def match(self, role: str, taken: set[int]) -> None:
        """Set ``role``'s column from the names, or ask when several fit."""
        if role in self.given:
            return
        free = [i for i, name in enumerate(self.header) if name and i not in taken]
        # Every name that fits: an exact one may not be the best ("Rain" beside "Total
        # precipitation", which has the snow too).
        found = [
            i
            for i in free
            if _bare(self.header[i]) in EXACT[role]
            or (
                role in _PATTERNS
                and _PATTERNS[role].search(self.header[i])
                and not _ABOUT.search(self.header[i])
            )
        ]
        found = [i for i in found if self.values(i)]  # not an empty column
        if role == "date" and len(found) > 1:
            # The start and end of a reading, beside the day it counts for.
            found = [i for i in found if not any(map(has_hour, self.values(i, 50)))]
        if len(found) > 1:
            names = tuple(str(self.ref(i)) for i in found)
            text = f"Several columns could be {_WORDS[role]}: {', '.join(names)}."
            self.ask(role, text, names, columns=tuple(self.ref(i) for i in found))
        elif found:
            self.set(role, self.ref(found[0]), "name")
            taken.add(found[0])

    # ---- steps -----------------------------------------------------------------------

    def run(self) -> Guess:
        table = self.table
        if table.is_workbook:
            if len(table.sheets) > 1:
                self.set("sheet", table.sheet)
                self.ask(
                    "sheet",
                    f"The workbook has {len(table.sheets)} sheets with data: "
                    f"{', '.join(table.sheets)}. Which one?",
                    tuple(table.sheets),
                )
        self.rows()
        days = _day_columns(table.rows[self.header_row - 1]) if self.header_row else None
        self.set("layout", "monthly" if days and "date" not in self.given else "daily")
        monthly = self.get("layout") == "monthly"
        if monthly and days:
            self.set("day_1", self.ref(days[0]))
            self.set("day_step", days[1])
        taken = {i for r in _ROLES if (i := self.index(self.given.get(r))) is not None}
        if monthly and days:
            taken |= {days[0] + d * days[1] for d in range(31)}
        self.date_columns(taken, monthly)
        self.dates_known(monthly)
        if monthly:
            self.match("station", taken)
            self.elements(taken)
        else:
            for variable in VARIABLES:
                self.match(variable, taken)
            self.any_variable()
            self.match("station", taken)
        self.stations()
        if not monthly:
            self.dates()
        self.numbers(monthly)
        try:
            mapping = Mapping(**{**self.found, **self.given})
        except TypeError as exc:
            raise MappingError(str(exc)) from None
        reasons = {name: Reason("given") for name in self.given} | self.reasons
        return Guess(mapping, self.questions, self.notes, reasons)

    def rows(self) -> None:
        table = self.table
        if "header_row" in self.given:
            self.header_row = self.given["header_row"]
            if self.header_row is not None and not 1 <= self.header_row <= len(table.rows):
                raise MappingError(f"{table.name}: no row {self.header_row}")
            if self.header_row is None:
                self.set("first_row", first_data(table))
            else:
                self.set("first_row", after_header(table, self.header_row))
        else:
            self.header_row, first_row = _find_rows(table)
            self.set("header_row", self.header_row)
            self.set("first_row", first_row)
        self.first_row = self.get("first_row")
        top = table.rows[self.header_row - 1] if self.header_row else []
        if table.delimiter == WHITESPACE and top and self.first_row <= len(table.rows):
            width = len(table.rows[self.first_row - 1])
            if len(top) != width:
                # "Rain (mm)" is two cells here, so the names don't say which column is which.
                self.notes.append(
                    f"The names in row {self.header_row} were not used: they make {len(top)} "
                    f"columns and the data {width}. Give each column's number."
                )
                self.set("header_row", None, "unmatched", names=len(top), columns=width,
                         row=self.header_row)  # fmt: skip
                self.header_row, top = None, []
        self.header = ["" if is_blank(c) else plain(c) for c in top]

    def date_columns(self, taken: set[int], monthly: bool) -> None:
        if any(name in self.given for name in ("date", "year", "month", "day")):
            return
        for role in ("year", "month") if monthly else ("year", "month", "day"):
            self.match(role, taken)
        parts = ("year", "month") if monthly else ("year", "month", "day")
        if all(self.get(p) is not None for p in parts):
            return
        for p in parts:  # "Day" alone holds dates; "Month" of a monthly file, 1961-01
            self.reasons.pop(p, None)
            if (i := self.index(self.found.pop(p, None))) is not None:
                taken.discard(i)
        self.questions = [q for q in self.questions if q.field not in parts]
        before = len(self.questions)
        self.match("date", taken)
        if self.get("date") is None and len(self.questions) == before:
            # No name says so: a column that holds dates.
            width = self.table.width
            dated = [
                i
                for i in range(width)
                if i not in taken
                and (sample := self.values(i, 50))
                and all(
                    (is_date(c) and not has_hour(c))
                    or is_compact_date(c)
                    or (monthly and _is_month(c))
                    for c in sample
                )
            ]
            if len(dated) == 1:
                self.set("date", self.ref(dated[0]))
                taken.add(dated[0])
            else:
                self.ask("date", "Which column is the date, or which are the year, month and day?")

    def dates_known(self, monthly: bool) -> None:
        """Ask for the date when the user has given only some of its columns, or none."""
        parts = ("year", "month") if monthly else ("year", "month", "day")
        if (
            self.get("date") is None
            and any(self.get(p) is None for p in parts)
            and not {"date", *parts} & {q.field for q in self.questions}
        ):
            text = "Which column is the date, or which are the year, month and day?"
            self.questions.append(Question("date", text))

    def any_variable(self) -> None:
        asked = {q.field for q in self.questions}
        if not any(self.get(v) is not None or v in asked for v in VARIABLES):
            text = (
                "Which columns are the rain, the maximum temperature and the minimum temperature?"
            )
            self.questions.append(Question("prcp", text))
            return
        absent = [v for v in VARIABLES if self.get(v) is None and v not in asked]
        if absent:
            self.notes.append(
                f"No column was found for {' or '.join(_WORDS[v] for v in absent)}. "
                "They will be missing."
            )

    def elements(self, taken: set[int]) -> None:
        if "variable" in self.given or "element" in self.given and "elements" in self.given:
            return
        if "element" not in self.given:
            self.match("element", taken)
        columns = [self.index(self.get("element"))]
        if columns == [None]:
            columns = [i for i in range(self.table.width) if i not in taken]
        named = self.get("element") is not None
        for i in columns:
            words = {}
            for text in {str(c).strip() for c in self.values(i)}:
                for v, known in _ELEMENT_WORDS.items():
                    # A bare number may be a station's: it counts only in an element column.
                    if (named or not text.isdigit()) and (
                        _bare(plain(text)) in known or plain(text) in known
                    ):
                        words.setdefault(v, []).append(text)
            if words and all(len(w) == 1 for w in words.values()):
                self.set("element", self.ref(i))
                self.set("elements", {v: words[v][0] for v in VARIABLES if v in words})
                taken.add(i)
                return
        self.found.pop("element", None)
        self.reasons.pop("element", None)
        self.ask("variable", "Are the values rain, maximum temperature or minimum temperature?",
                 VARIABLES)  # fmt: skip

    def stations(self) -> None:
        """Say how many stations there are. A column with another value for every day, such as
        a row's number, isn't one of stations."""
        i = self.index(self.get("station"))
        if i is None or "station" in self.given:
            return
        names = Counter(str(c).strip() for c in self.values(i))
        if len(names) > 1 and names.total() == len(names) and self.get("layout") == "daily":
            self.found.pop("station")
            self.reasons.pop("station")
        elif len(names) > 1:
            self.notes.append(f"The file has {len(names)} stations.")

    def dates(self) -> None:
        i = self.index(self.get("date"))
        if i is None:
            year = self.index(self.get("year"))
            if year is None:
                return
            for n, row in enumerate(self.table.rows[self.first_row - 1 :], self.first_row):
                if year < len(row) and _short_year(row[year]):
                    self.ask_first_year(str(row[year]), n)
                    return
            return
        # The dates that are text, with the first row of each.
        texts, seen, numbers, stored = [], set(), 0, 0
        for n, row in enumerate(self.table.rows[self.first_row - 1 :], self.first_row):
            c = row[i] if i < len(row) else None
            if isinstance(c, dt.datetime):
                stored += 1
            elif isinstance(c, (int, float)) and not 1000_01_01 <= c <= 9999_12_31:
                numbers += 1
            elif isinstance(c, str) and c not in seen:
                seen.add(c)
                if (found := cells.date_parts(c)) is not None:
                    texts.append((c, *found, n))
        # How the dates are written: ``stored`` as dates, ``numbers``, ``ymd``, ``named`` (a
        # month's name) or ``order`` (day and month in the order of ``date_order``).
        form = (
            "stored" if stored else "numbers" if numbers
            else "order" if any(not order for _, _, order, _ in texts)
            else "named" if any(order == "dmy" for _, _, order, _ in texts) else "ymd"
        )  # fmt: skip
        why = self.reasons.get("date", Reason("given"))
        self.reasons["date"] = Reason(why.kind, {"form": form})
        if numbers and self.table.is_workbook:
            self.notes.append(
                "The dates are stored as numbers and were read as the workbook's day numbers. "
                "Check the first and last dates."
            )
        open_ = [(c, p, n) for c, p, order, n in texts if not order]
        if open_ and "date_order" not in self.given:
            self.date_order(open_)
        for c, p, order, n in texts:
            if order != "ymd" and _two_digits(c, p):
                self.ask_first_year(c, n)
                break

    def date_order(self, dates: list[tuple[str, tuple[int, int, int], int]]) -> None:
        """The order that fits every date, or a question when several do."""
        orders = ["dmy", "mdy"]
        if any(_two_digits(c, p) for c, p, _ in dates):
            orders.append("ymd")  # 61-01-31
        misfit = {}
        for order in orders:
            d, m = order.index("d"), order.index("m")
            misfit[order] = next(((c, n) for c, p, n in dates if p[m] > 12 or p[d] > 31), None)
        fit = [order for order in orders if misfit[order] is None]
        if len(fit) == 1:
            # The date that rules out the last of the other orders.
            text, row = max((x for x in misfit.values() if x), key=lambda x: x[1])
            self.set("date_order", fit[0], "cell", text=text, row=row)
        elif fit:
            # One where the day isn't the month's number: 1 January says nothing.
            example, _, row = next((x for x in dates if x[1][0] != x[1][1]), dates[0])
            words = {"dmy": "day/month/year", "mdy": "month/day/year", "ymd": "year/month/day"}
            self.ask(
                "date_order",
                f"Is {example} {' or '.join(words[o] for o in fit)}? The dates fit "
                f"{'both' if len(fit) == 2 else 'all of them'}.",
                tuple(fit),
                example=example,
                row=row,
                parts=next(p for c, p, _ in dates if c == example),
            )
        else:
            self.ask(
                "date_order",
                f"No order of day and month fits every date: {misfit['dmy'][0]} isn't day/month "
                f"and {misfit['mdy'][0]} isn't month/day. The file mixes both, so it can't be "
                "read.",
                dmy=misfit["dmy"],
                mdy=misfit["mdy"],
            )

    def ask_first_year(self, example: str, row: int) -> None:
        self.ask(
            "first_year",
            f"The years have two digits ({example}). What is the first year of the record, "
            "such as 1931?",
            example=example,
            row=row,
        )

    # ---- values ----------------------------------------------------------------------

    def numbers(self, monthly: bool) -> None:
        by_variable = self.monthly_values() if monthly else self.daily_values()
        if not by_variable:
            return
        self.decimal([c for values in by_variable.values() for c in values])
        self.missing(by_variable)
        decimal = self.get("decimal") or "."
        known = Mapping(missing=tuple(self.get("missing") or ()))
        parsed: dict[str, list[float]] = {}
        texts: Counter = Counter()
        for variable, values in by_variable.items():
            parsed[variable] = []
            codes = (*known.missing_codes(variable), *self.doubtful)
            for c, n in values.items():
                if cells.matches(c, codes):
                    continue
                try:
                    parsed[variable] += [cells.number(c, decimal)] * n
                except cells.CellError:
                    if variable == "prcp":
                        texts[str(c).strip()] += n
        self.trace(texts, parsed.get("prcp", []))
        self.units(parsed)

    # The cells of each variable, as how many times each is there: a long record has few
    # different values.

    def daily_values(self) -> dict[str, Counter]:
        out = {}
        for v in VARIABLES:
            if (i := self.index(self.get(v))) is not None:
                self.value_columns.append(i)
                out[v] = Counter(self.values(i))
        return out

    def monthly_values(self) -> dict[str, Counter]:
        first, step = self.index(self.get("day_1")), self.get("day_step") or 1
        if first is None:
            return {}
        self.value_columns = list(range(first, first + 31 * step, step))
        element = self.index(self.get("element"))
        words = {w.casefold(): v for v, w in (self.get("elements") or {}).items()}
        out: dict[str, Counter] = {}
        for row in self.table.rows[self.first_row - 1 :]:
            variable = self.get("variable")
            if element is not None and element < len(row):
                variable = words.get(str(row[element]).strip().casefold())
            if variable:
                days = row[first : first + 31 * step : step]
                out.setdefault(variable, Counter()).update(c for c in days if not is_blank(c))
        return out

    def decimal(self, values: list[Cell]) -> None:
        if "decimal" in self.given:
            return
        commas = [c for c in values if isinstance(c, str) and re.fullmatch(r"[+-]?\d*,\d+", c)]
        points = [c for c in values if isinstance(c, str) and re.fullmatch(r"[+-]?\d*\.\d+", c)]
        if not commas:
            if points:
                self.set("decimal", ".", "cell", text=points[0], row=self.row_of(points[0]))
            else:
                self.set("decimal", ".")
        elif points:
            self.ask(
                "decimal",
                f"Some values have a decimal comma ({commas[0]}) and others a point "
                f"({points[0]}). Which is the decimal mark?",
                (".", ","),
                comma=commas[0],
                point=points[0],
                row=self.row_of(commas[0]),
            )
        elif all(re.fullmatch(r"[+-]?\d{1,3},\d{3}", c) for c in commas):
            self.ask(
                "decimal",
                f"Is the comma in {commas[0]} a decimal mark?",
                (".", ","),
                comma=commas[0],
                row=self.row_of(commas[0]),
            )
        else:
            self.set("decimal", ",", "cell", text=commas[0], row=self.row_of(commas[0]))

    def missing(self, by_variable: dict[str, Counter]) -> None:
        """The codes for missing: known words, and known numbers that stand well away from
        the variable's other values. -99 in a file in tenths of a °C is -9.9 °C."""
        if "missing" in self.given:
            return
        words: Counter = Counter()
        # Of each number that can be a code: the variables where it is one, where it is a
        # value, and where it can't be said.
        found: dict[str, Counter] = {}
        real: set[str] = set()
        doubtful: Counter = Counter()
        for variable, values in by_variable.items():
            numbers: Counter = Counter()
            for c, n in values.items():
                if isinstance(c, str) and c.strip().casefold() in _MISSING_TEXT:
                    words[c.strip()] += n
                    continue
                try:
                    numbers[c if isinstance(c, (int, float)) else float(c.replace(",", "."))] += n
                except (ValueError, AttributeError):
                    continue
            others = {x: n for x, n in numbers.items()
                      if x not in _MISSING_NEGATIVE | _MISSING_POSITIVE}  # fmt: skip
            low, high = min(others, default=0.0), max(others, default=0.0)
            margin = max(10.0, 0.1 * (high - low))
            for x, n in numbers.items():
                if x not in _MISSING_NEGATIVE | _MISSING_POSITIVE:
                    continue
                code = f"{x:g}"
                near = [m for y, m in others.items() if abs(y - x) <= 0.1 * abs(x)]
                often = n >= 3 and n > 5 * (sum(near) / len(near) if near else 0)
                if x < 0 and x < low - margin:
                    found.setdefault(code, Counter())[variable] += n
                elif often or x < low or x >= 888 or (x > high and n > 2):
                    doubtful[code] += n
                else:
                    real.add(code)
        codes = sorted(words, key=words.get, reverse=True)
        told = [f"{c} ({words[c]} times)" for c in codes]
        counts = {c: words[c] for c in codes}
        for code, where in found.items():
            if code in doubtful:
                doubtful[code] += sum(where.values())
            elif code in real:
                for variable, n in where.items():
                    codes.append(f"{variable}={code}")
                    counts[codes[-1]] = n
                    told.append(f"{code} in {variable} only ({n} times)")
            else:
                codes.append(code)
                counts[code] = sum(where.values())
                told.append(f"{code} ({sum(where.values())} times)")
        if codes:
            self.set("missing", tuple(codes), "assumed", codes=counts)
        else:
            self.set("missing", ())
        self.doubtful = tuple(doubtful)
        if codes:
            self.notes.append(f"Read as missing: {', '.join(told)}.")
        if doubtful:
            listed = ", ".join(f"{c} ({n} times)" for c, n in doubtful.items())
            self.ask(
                "missing",
                f"Is this a code for missing: {listed}? Give every missing code"
                + (f", with {', '.join(codes)}" if codes else "")
                + ", or none if it is a real value.",
                codes=dict(doubtful),
                known=tuple(codes),
                rows=self.rows_of(doubtful),
            )

    def trace(self, texts: Counter, rain: list[float]) -> None:
        if "trace" in self.given:
            return
        codes = [t for t in texts if t.casefold() in _TRACE]
        negative = Counter(f"{x:g}" for x in rain if x < 0)
        if codes or negative:
            seen = Counter({c: texts[c] for c in codes}) + negative
            listed = ", ".join(f"{c} ({n} times)" for c, n in seen.most_common(5))
            self.ask(
                "trace",
                f"The rain column has {listed}. Is it a trace (rain too small to measure) or no "
                "rain? Give the code and the value to use, usually 0, or list it as missing.",
                tuple(seen),
                codes=dict(seen.most_common()),
                rows=self.rows_of(seen),
            )

    def units(self, parsed: dict[str, list[float]]) -> None:
        # The names say so, or a row of units under them.
        under = {}
        if self.header_row is not None:
            for row in self.table.rows[self.header_row : self.first_row - 1]:
                under.update({i: plain(c) for i, c in enumerate(row) if not is_blank(c)})
        above = " ".join(
            plain(c)
            for row in self.table.rows[: self.first_row - 1]
            for c in row
            if not is_blank(c)
        )
        said = {}
        for v in parsed:
            i = self.index(self.get(v))
            if i is not None and i < len(self.header):
                name = self.header[i]
                said[v] = _unit(name, v) or (_unit(under[i], v) if i in under else None)
        temps = {said[v] for v in ("tmax", "tmin") if said.get(v)}
        if len(temps) > 1:
            raise MappingError(
                f"{self.table.name}: tmax and tmin have different units", "units_differ"
            )
        temp = self.temp_unit(parsed, temps.pop() if temps else None)
        # "RR : precipitation amount in 0.1 mm", in the notes above the names.
        tenths = re.search(r"\b0[.,]1 ?mm|tenths? of (a )?(mm|millim)", above) is not None
        self.rain_unit(parsed.get("prcp"), said.get("prcp"), temp, tenths)

    def rain_unit(
        self, rain: list[float] | None, said: str | None, temp: str | None, tenths: bool
    ) -> None:
        """The rain's unit. ``temp`` is the temperatures', or the one they seem to have: an
        archive in tenths has both in tenths, and one in °F has the rain in inches."""
        if rain is None:
            return
        if said == UNKNOWN:
            self.ask("prcp_unit", "What unit is the rain in? The column's name gives one that "
                     "isn't known.", PRCP_UNITS, unknown=True)  # fmt: skip
            return
        if said:
            self.set("prcp_unit", said, "name")
            return
        wet = [x for x in rain if x > 0]
        hundredths = [x for x in wet if round(x, 1) != round(x, 4)]
        whole = all(x.is_integer() for x in wet)
        like_inches = len(wet) >= 30 and max(wet) < 25 and len(hundredths) > len(wet) / 5
        if wet and (like_inches or temp == "F"):
            self.ask(
                "prcp_unit",
                f"Is the rain in millimetres or inches? The most on one day is {max(wet):g}.",
                ("mm", "in"),
                most=max(wet),
            )
        elif wet and whole and (tenths or temp == "0.1C" or (len(wet) >= 30 and max(wet) > 300)):
            self.ask(
                "prcp_unit",
                f"Is the rain in millimetres or tenths of one? The most on one day is "
                f"{max(wet):g}.",
                ("mm", "0.1mm"),
                most=max(wet),
            )
        elif "prcp_unit" not in self.given:
            self.set("prcp_unit", "mm", "assumed", most=max(rain, default=None))
            self.notes.append("No unit is given for rain. Read as millimetres.")

    def temp_unit(self, parsed: dict[str, list[float]], said: str | None) -> str | None:
        """Set the temperatures' unit, or ask. Returns the unit, or the likely one."""
        variable = "tmax" if parsed.get("tmax") else "tmin"
        temps = parsed.get(variable)
        if "temp_unit" in self.given:
            return self.given["temp_unit"]
        if not temps:
            return None
        if said == UNKNOWN:
            self.ask("temp_unit", "What unit are the temperatures in? The column's name gives one "
                     "that isn't known.", TEMP_UNITS, unknown=True)  # fmt: skip
            return None
        if said:
            self.set("temp_unit", said, "name")
            return said
        middle = statistics.median(temps)
        high = sorted(temps)[int(len(temps) * 0.99)]
        if middle > 200 and high < 340:
            likely = ("K", "0.1C")
        elif high > 130:
            likely = ("0.1C", "K", "F", "C")
        elif high > 57 or middle > 42:
            likely = ("F", "C", "0.1C")
        else:
            self.set("temp_unit", "C", "assumed", typical=middle, variable=variable)
            self.notes.append("No unit is given for temperature. Read as °C.")
            return "C"
        what = {"K": "kelvin", "0.1C": "tenths of a °C", "F": "°F"}[likely[0]]
        self.ask(
            "temp_unit",
            f"What unit are the temperatures in? A typical one is {middle:g}, which looks "
            f"like {what}.",
            likely,
            typical=middle,
            variable=variable,
        )
        return likely[0]


def column_ref(table: Table, header_row: int | None, i: int) -> str | int:
    """How a mapping names column ``i`` (from 0): by its name when that is unique."""
    if header_row is None or is_blank(name := table.cell(header_row, i)):
        return i + 1
    same = [c for c in table.rows[header_row - 1] if not is_blank(c) and plain(c) == plain(name)]
    return " ".join(name.split()) if isinstance(name, str) and len(same) == 1 else i + 1


def _two_digits(text: str, parts: tuple[int, int, int]) -> bool:
    """Whether a date has no year of four digits."""
    return max(parts) < 100 and not re.search(r"\d{4}", text)


def _short_year(cell: Cell) -> bool:
    try:
        return 0 <= float(cell) < 100
    except (TypeError, ValueError):
        return False


def _is_month(cell: Cell) -> bool:
    try:
        cells.year_month(cell)
        return True
    except cells.CellError:
        return False


_WORDS = {
    "date": "the date", "year": "the year", "month": "the month", "day": "the day",
    "station": "the station", "prcp": "the rain", "tmax": "the maximum temperature",
    "tmin": "the minimum temperature", "element": "the element",
}  # fmt: skip
_ROLES = ("station", "date", "year", "month", "day", "element", *VARIABLES)


def guess(table: Table, **given) -> Guess:
    """Propose a :class:`Mapping`. ``given`` are settings the user has chosen (any field of
    ``Mapping``): they are kept as they are, and answer the question about them."""
    return _Guesser(table, given).run()
