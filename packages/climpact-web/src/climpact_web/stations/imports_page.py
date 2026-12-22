"""The columns page in words (#396, board ``ImportFiles.dc.html``).

:mod:`.imports` reads the files; this module says what it found, in the interface's
language: the questions, each setting with its reason, the cells that can't be read, the
rows shown, and how a file was read once it has been (:func:`describe`). The core's facts
(:class:`climpact.tabular.Question`, ``Reason``, ``Problem``, ``Remark``) are worded here,
not its English sentences, so that they can be translated and can speak for several files.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from django.utils.dateformat import format as date_format
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from climpact_web.core import numbers
from climpact_web.stations import imports
from climpact_web.stations.station_file import VARIABLES, base_years, codes, codes_or

MAX_SHEET_CHOICES = 8  # shown as buttons; more are a list
NOT_USED = "none"


def and_list(items: list[str]) -> str:
    items = [str(i) for i in items]
    if len(items) < 2:
        return "".join(items)
    return _("%(first)s and %(last)s") % {"first": ", ".join(items[:-1]), "last": items[-1]}


def quoted(text: str) -> str:
    return _("“%(text)s”") % {"text": text}


def code_text(code: str) -> str:
    """A code as the page shows it: a minus sign for a number, "PR only" for one of a
    single variable."""
    only, sep, rest = str(code).partition("=")
    if sep and only in VARIABLES:
        return _("%(code)s in %(variable)s") % {"code": code_text(rest), "variable": codes([only])}
    return numbers.minus(str(code))


def names_text(names: list[str]) -> str:
    """A station's files, for the review table: the first and how many more."""
    if len(names) == 1:
        return names[0]
    return ngettext("%(name)s + %(count)d file", "%(name)s + %(count)d files", len(names) - 1) % {
        "name": names[0],
        "count": len(names) - 1,
    }


def source_label(names: list[str], station: str) -> str:
    """The From column: ``nsw_daily.xlsx › Grafton``."""
    label = names_text(names)
    return f"{label} › {station}" if station else label


# ---- choices --------------------------------------------------------------------------------


def delimiter_names() -> dict[str, str]:
    return {
        ",": _("Comma"),
        ";": _("Semicolon"),
        "\t": _("Tab"),
        "|": _("Bar"),
        "space": _("Spaces"),
    }


def order_names() -> dict[str, str]:
    return {
        "dmy": _("Day/month/year"),
        "mdy": _("Month/day/year"),
        "ymd": _("Year/month/day"),
    }


def unit_names() -> dict[str, str]:
    return {
        "mm": _("mm"),
        "0.1mm": _("tenths of a mm"),
        "cm": _("cm"),
        "in": _("inches"),
        "0.01in": _("hundredths of an inch"),
        "C": _("°C"),
        "0.1C": _("tenths of a °C"),
        "F": _("°F"),
        "K": _("K"),
    }


def role_names(monthly: bool = False) -> dict[str, str]:
    names = {
        "date": _("Date"),
        "prcp": _("PR rain"),
        "tmax": _("TX maximum"),
        "tmin": _("TN minimum"),
        "station": _("Station"),
        "year": _("Year"),
        "month": _("Month"),
        "day": _("Day"),
        "element": _("What it is"),
        NOT_USED: _("Not used"),
    }
    left_out = ("prcp", "tmax", "tmin", "day") if monthly else ("element",)
    return {k: v for k, v in names.items() if k not in left_out}


def variable_words() -> dict[str, str]:
    return {
        "prcp": _("rain"),
        "tmax": _("maximum temperature"),
        "tmin": _("minimum temperature"),
    }


# ---- the questions --------------------------------------------------------------------------


@dataclass
class Option:
    value: str
    title: str
    hint: str = ""
    checked: bool = False


@dataclass
class QuestionView:
    name: str
    title: str
    why: str = ""
    options: list[Option] = field(default_factory=list)
    entry: dict = field(default_factory=dict)  # a text field: name, label, value, unit
    entry_for: str = ""  # the option that needs it; "" with no options
    open: bool = True


def _times_in(counts: dict[str, int]) -> str:
    """ "41 times in taree.csv, 38 in grafton.csv and 12 in casino.csv"."""
    if len(counts) == 1:
        n = next(iter(counts.values()))
        return ngettext("%(count)s time", "%(count)s times", n) % {"count": numbers.grouped(n)}
    if len(counts) > 4:
        n = sum(counts.values())
        return ngettext(
            "%(count)s time in %(files)d files", "%(count)s times in %(files)d files", n
        ) % {"count": numbers.grouped(n), "files": len(counts)}
    parts = []
    for i, (name, n) in enumerate(counts.items()):
        words = {"count": numbers.grouped(n), "file": name}
        if i:
            parts.append(_("%(count)s in %(file)s") % words)
        else:
            text = ngettext("%(count)s time in %(file)s", "%(count)s times in %(file)s", n)
            parts.append(text % words)
    return and_list(parts)


def _codes_asked(asked: dict[str, object]) -> tuple[list[str], str]:
    """The codes a question is about in every file, and where they are."""
    totals: dict[str, dict[str, int]] = {}
    for name, question in asked.items():
        for code, n in question.facts["codes"].items():
            totals.setdefault(code, {})[name] = n
    first = next(iter(asked.values())).facts.get("rows") or {}
    listed = list(totals)
    if len(listed) == 1:
        text = _("It is there %(times)s, first in row %(row)s.") % {
            "times": _times_in(totals[listed[0]]),
            "row": first.get(listed[0], "?"),
        }
    else:
        parts = [
            _("%(code)s is there %(times)s")
            % {"code": quoted(code_text(c)), "times": _times_in(totals[c])}
            for c in listed
        ]
        text = and_list(parts) + "."
    return listed, text


def _long_date(year: int, month: int, day: int, short_year: bool = False) -> str:
    try:
        date = dt.date(2000 + year % 100 if short_year else year, month, day)
    except ValueError:
        return ""
    if short_year:
        return f"{date_format(date, 'j F')} ’{year % 100:02}"
    return date_format(date, "j F Y")


def _date_question(asked: dict, chosen: dict) -> QuestionView:
    question = next(iter(asked.values()))
    facts = question.facts
    if not question.options:
        dmy, mdy = facts["dmy"], facts["mdy"]
        return QuestionView(
            "date_order",
            _("The dates mix day/month and month/day"),
            _(
                "%(dmy)s in row %(dmy_row)s is not day/month, and %(mdy)s in row %(mdy_row)s is "
                "not month/day, so the file can't be read. A spreadsheet program may have swapped "
                "some of them. Export the file again from where it came."
            )
            % {"dmy": dmy[0], "dmy_row": dmy[1], "mdy": mdy[0], "mdy_row": mdy[1]},
        )
    parts = facts["parts"]
    options, months = [], []
    for order in question.options:
        named = dict(zip(order, parts, strict=True))
        month = named["m"]
        if 1 <= month <= 12:
            months.append(date_format(dt.date(2000, month, 1), "F"))
        title = _long_date(named["y"], month, named["d"], short_year=max(parts) < 100)
        hint = order_names()[order].lower()
        options.append(Option(order, title or hint, hint, chosen.get("date_order") == order))
    if len(set(months)) == 2 and len(options) == 2:
        title = _("Is %(date)s in %(first)s or in %(second)s?") % {
            "date": facts["example"],
            "first": months[0],
            "second": months[1],
        }
    else:
        title = _("Which day is %(date)s?") % {"date": facts["example"]}
    why = ngettext(
        "Every date in this file fits both orders. A wrong choice moves the rain to other "
        "months, and nothing would show it.",
        "Every date in these files fits both orders. A wrong choice moves the rain to other "
        "months, and nothing would show it.",
        len(asked),
    )
    return QuestionView("date_order", title, why, options)


def _trace_question(asked: dict, chosen: dict) -> QuestionView:
    listed, why = _codes_asked(asked)
    shown = and_list([quoted(code_text(c)) for c in listed])
    meaning = chosen.get("trace")
    amount = chosen.get("trace_value")
    return QuestionView(
        "trace",
        ngettext(
            "What does %(codes)s in the rain column mean?",
            "What do %(codes)s in the rain column mean?",
            len(listed),
        )
        % {"codes": shown},
        why,
        [
            Option("zero", _("A trace, read as 0 mm"),
                   _("Rain too small to measure. The usual choice."), meaning == "zero"),
            Option("value", _("A trace, read as another amount"),
                   _("You give the amount in mm."), meaning == "value"),
            Option("missing", _("A missing value"), _("The day has no rain value."),
                   meaning == "missing"),
        ],
        {"name": "trace-value", "label": _("Amount of a trace, in mm"), "unit": _("mm"),
         "value": "" if amount is None else numbers.number(amount, 3)},
        "value",
    )  # fmt: skip


def _missing_question(asked: dict, chosen: dict) -> QuestionView:
    listed, why = _codes_asked(asked)
    shown = and_list([code_text(c) for c in listed])
    doubt = chosen.get("doubt")
    return QuestionView(
        "missing",
        ngettext(
            "Does %(codes)s mean missing?", "Do %(codes)s mean missing?", len(listed)
        ) % {"codes": shown},
        why + " " + _("Other programs write it for a day without a value."),
        [
            Option("missing", _("A missing value"), _("The day has no value."), doubt == "missing"),
            Option("value", _("A real value"), _("It is used as measured."), doubt == "value"),
        ],
    )  # fmt: skip


def _unit_question(name: str, asked: dict, chosen: dict) -> QuestionView:
    question = next(iter(asked.values()))
    units = unit_names()
    rain = name == "prcp_unit"
    options = [Option(u, units[u], "", chosen.get(name) == u) for u in question.options]
    if question.facts.get("unknown"):
        why = _("The column's name gives a unit that Climpact doesn't know.")
    elif rain:
        most = max(q.facts.get("most") or 0 for q in asked.values())
        why = _("The file doesn't say. The most on one day is %(value)s.") % {
            "value": numbers.number(most)
        }
        for o in options:
            o.hint = _("That is %(value)s mm.") % {"value": numbers.number(to_mm(most, o.value), 1)}
    else:
        typical = question.facts.get("typical")
        why = _("The file doesn't say. A typical %(variable)s is %(value)s.") % {
            "variable": codes([question.facts.get("variable", "tmax")]),
            "value": numbers.fixed(typical, 1),
        }
        for o in options:
            o.hint = _("That is %(value)s °C.") % {
                "value": numbers.number(to_celsius(typical, o.value), 1)
            }
    title = _("What unit is the rain in?") if rain else _("What unit are the temperatures in?")
    return QuestionView(name, title, why, options)


def to_mm(value: float, unit: str) -> float:
    from climpact.tabular.convert import to_mm as convert

    return convert(value, unit)


def to_celsius(value: float, unit: str) -> float:
    from climpact.tabular.convert import to_celsius as convert

    return convert(value, unit)


def _column_question(name: str, asked: dict) -> QuestionView:
    """Several columns fit, or none does."""
    question = next(iter(asked.values()))
    what = {
        "date": _("Which column is the date?"),
        "year": _("Which column is the year?"),
        "month": _("Which column is the month?"),
        "day": _("Which column is the day?"),
        "station": _("Which column is the station?"),
        "element": _("Which column says what each row is?"),
        "prcp": _("Which column is the rain?"),
        "tmax": _("Which column is the maximum temperature?"),
        "tmin": _("Which column is the minimum temperature?"),
    }[name]
    columns = question.facts.get("columns") or ()
    if columns:
        options = [
            Option(f"{i}", str(c) if isinstance(c, str) else _("Column %(n)d") % {"n": c})
            for i, c in enumerate(columns)
        ]
        return QuestionView(name, what, _("Several columns fit."), options)
    if name == "prcp":
        what = _("Which columns are the rain and the temperatures?")
        why = _("Choose PR rain, TX maximum or TN minimum above the columns they are in. One "
                "of them is enough.")  # fmt: skip
    else:
        why = _("Choose Date above its column, or Year, Month and Day above theirs.")
    return QuestionView(name, what, why)


def question_view(name: str, asked: dict, chosen: dict) -> QuestionView:
    """A question of the core's (``asked``: by file) in words, for all the files that ask."""
    question = next(iter(asked.values()))
    if name == "date_order":
        return _date_question(asked, chosen)
    if name == "trace":
        return _trace_question(asked, chosen)
    if name == "missing":
        return _missing_question(asked, chosen)
    if name in ("prcp_unit", "temp_unit"):
        return _unit_question(name, asked, chosen)
    if name == "first_year":
        year = chosen.get("first_year")
        return QuestionView(
            name,
            _("What is the first year of the record?"),
            _(
                "The years have two digits: %(example)s in row %(row)s. The first year says which "
                "century they are in."
            )
            % {"example": question.facts["example"], "row": question.facts["row"]},
            entry={"name": "answer-first_year", "label": _("First year, such as 1931"),
                   "value": year or "", "unit": ""},
        )  # fmt: skip
    if name == "decimal":
        comma, point = question.facts["comma"], question.facts.get("point")
        why = (
            _("Some values have a comma (%(comma)s) and others a point (%(point)s).")
            % {"comma": comma, "point": point}
            if point
            else _("%(comma)s in row %(row)s can be read both ways.")
            % {"comma": comma, "row": question.facts["row"]}
        )
        value = chosen.get("decimal")
        return QuestionView(
            name,
            _("Which is the decimal mark?"),
            why,
            [
                Option(",", _("The comma"), _("%(text)s is read as %(value)s.")
                       % {"text": comma, "value": comma.replace(",", ".")}, value == ","),
                Option(".", _("The point"), _("A value with a comma is reported.") if point else
                       _("%(text)s is not a number, and is reported.") % {"text": comma},
                       value == "."),
            ],
        )  # fmt: skip
    if name == "sheet":
        return QuestionView(
            name,
            _("Which sheet is the data in?"),
            _("%(count)d sheets of this workbook have daily data.")
            % {"count": len(question.options)},
            [Option(s, s, "", chosen.get("sheet") == s) for s in question.options],
        )
    if name == "variable":
        words = variable_words()
        return QuestionView(
            name,
            _("What are the values?"),
            _("The file doesn't say what its rows hold."),
            [
                Option(v, codes([v]), words[v], chosen.get("variable") == v)
                for v in question.options or VARIABLES
            ],
        )
    return _column_question(name, asked)


def join_question(one: dict, held: dict[str, list[str]]) -> QuestionView:
    """Are files that hold a variable each one station?"""
    files, parts = one["files"], one["parts"]
    listed = and_list([
        _("%(file)s has %(variables)s") % {"file": n, "variables": codes(held.get(n, []))}
        for n in files[:4]
    ])  # fmt: skip
    if len(files) > 4:
        listed = _("%(list)s, and so on") % {"list": listed}
    answer = one["set"].get("join")
    if len(parts) == 1:
        title = _("Are these %(count)d files one station?") % {"count": len(files)}
        together = _("One station")
    else:
        title = _("Are these %(count)d files %(stations)d stations?") % {
            "count": len(files),
            "stations": len(parts),
        }
        together = _("%(count)d stations") % {"count": len(parts)}
    return QuestionView(
        "join",
        title,
        listed + ".",
        [
            Option("join", together, _("The files are joined by date."), answer == "join"),
            Option("apart", _("%(count)d stations") % {"count": len(files)},
                   _("Each has one variable, and gets fewer indices."), answer == "apart"),
        ],
        open=answer is None,
    )  # fmt: skip


def clash_question(one: dict) -> QuestionView:
    """Two joined files have a value for the same day: which file to use."""
    clash = one["clash"]
    prefer = one["set"].get("prefer")
    return QuestionView(
        "prefer",
        _("Two files have a value for the same day. Which one is used?"),
        _("The first is %(variable)s on %(date)s. Values that only one file has are all used.")
        % {"variable": codes([clash["variable"]]), "date": clash["day"]},
        [Option(n, n, "", prefer == n) for n in clash["files"]],
        open=prefer is None,
    )


# ---- the settings, each with its reason -----------------------------------------------------


@dataclass
class Setting:
    label: str
    name: str = ""  # the control's name; "" for a line that isn't a choice
    options: list[Option] = field(default_factory=list)
    value: str = ""  # shown when there is nothing to choose
    why: str = ""
    check: bool = False  # assumed: worth a look
    entry: dict = field(default_factory=dict)

    @property
    def described(self) -> str:
        """The id of its reason, for the control to refer to."""
        return f"why-{self.name}" if self.name else ""


def _choices(names: dict[str, str], chosen: str, allowed=None) -> list[Option]:
    return [
        Option(k, v, checked=k == chosen)
        for k, v in names.items()
        if allowed is None or k in allowed
    ]


def _unit_setting(name: str, reading, several: bool, answered: bool) -> Setting:
    from climpact.tabular.mapping import PRCP_UNITS, TEMP_UNITS

    rain = name == "prcp_unit"
    allowed = PRCP_UNITS if rain else TEMP_UNITS
    unit = getattr(reading.mapping, name)
    units = {k: v for k, v in unit_names().items() if k in allowed}
    out = Setting(_("Rain in") if rain else _("Temperature in"), name)
    if name in reading.open:
        out.options = [Option("", _("Choose above"), checked=True), *_choices(units, "")]
        out.why, out.check = _("Your answer is needed"), True
        return out
    out.options = _choices(units, unit)
    why = reading.guess.reasons.get(name)
    kind = why.kind if why else "assumed"
    if kind == "given":
        out.why = _("Your answer") if answered else _("Your choice")
    elif kind == "name":
        out.why = (
            _("From the column's name") if rain or not several else _("From the columns' names")
        )
    elif rain:
        out.check = True
        most = (why.facts.get("most") if why else None) or 0
        out.why = _("Check: no unit in the file. The most on one day is %(value)s") % {
            "value": numbers.number(most)
        }
    else:
        out.check = True
        out.why = _("Check: no unit in the file. A typical %(variable)s is %(value)s") % {
            "variable": codes([why.facts["variable"]]),
            "value": numbers.fixed(why.facts["typical"], 1),
        }
    if unit in ("in", "0.01in") and not out.check:
        out.why += ". " + _("1 in is 25.4 mm")
    return out


def _date_setting(one: dict, readings: list, reading, in_file: str) -> Setting:
    out = Setting(_("Dates"), "date_order")
    order = reading.mapping.date_order
    form = reading.guess.reasons.get("date")
    form = form.facts.get("form") if form else None
    if "date_order" in reading.open:
        orders = reading.asked["date_order"].options
        out.options = [Option("", _("Choose above"), checked=True),
                       *_choices(order_names(), "", orders)]  # fmt: skip
        out.why, out.check = _("Your answer is needed"), True
        return out
    if form != "order":
        out.name, out.why = "", in_file
        out.value = {
            "stored": _("Stored as dates"),
            "numbers": _("Stored as day numbers"),
            "named": _("With the month's name"),
            "ymd": _("Year-month-day"),
        }.get(form or "", "")
        if form == "numbers":
            out.why, out.check = _("Check the first and last dates below"), True
        if not out.value:
            m = reading.mapping
            parts = [str(getattr(m, p)) for p in ("year", "month", "day") if getattr(m, p)]
            out.value = _("In %(count)d columns") % {"count": len(parts)} if parts else "–"
            if not parts:
                out.why, out.check = _("Your answer is needed"), True
        return out
    allowed = ("dmy", "mdy", "ymd") if order == "ymd" else ("dmy", "mdy")
    out.options = _choices(order_names(), order, allowed)
    why = reading.guess.reasons["date_order"]
    if why.kind == "cell":
        out.why = _("%(date)s in row %(row)s can be nothing else") % {
            "date": why.facts["text"],
            "row": why.facts["row"],
        }
    elif "date_order" in one["set"]:
        out.why = _("Your answer") if "date_order" in reading.asked else _("Your choice")
    elif settled := imports.settled_order(readings):
        out.why = _("As in %(file)s, where %(date)s can be nothing else") % {
            "file": settled[1],
            "date": settled[2]["text"],
        }
    return out


def missing_text(shown: list[str]) -> str:
    if not shown:
        return _("Blank only")
    return _("%(codes)s and blank") % {
        "codes": ", ".join(
            code_text(c) if c.replace("-", "").replace(".", "").isdigit() or len(c) < 4 or "=" in c
            else quoted(c)
            for c in shown
        )
    }  # fmt: skip


def _missing_setting(one: dict, reading, in_file: str) -> Setting:
    """As found, blank only, or codes that are typed (``set["other"]``)."""
    chosen = one["set"]
    typed = "missing" in chosen
    value = "found" if not typed else "other" if chosen.get("other") else "blank"
    current = [] if typed else list(dict.fromkeys(reading.mapping.missing))
    names = {"found": _("As found in the file") if typed else missing_text(current)}
    if typed or current:
        names["blank"] = _("Blank only")
    names["other"] = _("Other codes…")
    out = Setting(_("Missing"), "missing", _choices(names, value))
    if value == "other":
        out.entry = {
            "name": "codes",
            "label": _("Codes for missing, with a space between"),
            "value": " ".join(chosen["missing"]),
        }
    why = reading.guess.reasons.get("missing")
    if typed:
        out.why = _("Your choice")
    elif why is not None and why.kind == "assumed":
        counts = why.facts["codes"]
        out.check = True
        if len(counts) == 1:
            code, n = next(iter(counts.items()))
            out.why = ngettext(
                "Check: %(code)s is there %(count)s time",
                "Check: %(code)s is there %(count)s times",
                n,
            ) % {"code": code_text(code), "count": numbers.grouped(n)}
        else:
            out.why = _("Check: %(list)s") % {
                "list": ", ".join(
                    ngettext("%(code)s %(count)s time", "%(code)s %(count)s times", n)
                    % {"code": code_text(c), "count": numbers.grouped(n)}
                    for c, n in counts.items()
                )
            }
    elif chosen.get("extra") or "missing" in reading.asked:
        out.why = _("Your answer")
    else:
        out.why = in_file
    return out


def settings_list(run, one: dict, readings: list, reading, table) -> list[Setting]:
    """The panel "How these files are read", for the file shown."""
    mapping, chosen = reading.mapping, one["set"]
    several = len(readings) > 1
    in_file = _("Found in the files") if several else _("Found in the file")
    monthly = mapping.layout == "monthly"
    out = []
    if len(reading.sheets) > 1:
        out.append(
            Setting(
                _("Sheet"),
                "sheet",
                ([] if chosen.get("sheet") else [Option("", _("Choose above"), checked=True)])
                + [Option(s, s, checked=chosen.get("sheet") == s) for s in reading.sheets],
                why=_("Of %(count)d sheets with data. Your choice") % {"count": len(reading.sheets)}
                if chosen.get("sheet")
                else _("Your answer is needed"),
                check=not chosen.get("sheet"),
            )
        )
    if not table.is_workbook:
        names = delimiter_names()
        names.setdefault(table.delimiter, table.delimiter)
        out.append(
            Setting(
                _("Columns end at"),
                "delimiter",
                _choices(names, table.delimiter),
                why=_("Your choice") if chosen.get("delimiter") else in_file,
            )
        )
    if monthly or chosen.get("layout"):
        out.append(
            Setting(
                _("Each row is"),
                "layout",
                _choices({"monthly": _("A month"), "daily": _("A day")}, mapping.layout),
                why=_("Your choice")
                if chosen.get("layout")
                else _("Found: the columns are named 1 to 31"),
            )
        )
    if monthly and mapping.element is not None:
        at = [i for i, n in enumerate(reading.names) if n == mapping.element]
        words = []
        if at:
            rows = table.rows[mapping.first_row - 1 :]
            words = sorted({str(r[at[0]]).strip() for r in rows if at[0] < len(r) and r[at[0]]})[
                :40
            ]
        for v in VARIABLES:
            word = mapping.elements.get(v, "")
            out.append(
                Setting(
                    _("%(variable)s is the word") % {"variable": codes([v])},
                    f"word-{v}",
                    [Option("", _("Not there"), checked=not word)]
                    + [
                        Option(w, w, checked=w == word)
                        for w in dict.fromkeys([*words, *filter(None, [word])])
                    ],
                    why=_("In the column %(name)s") % {"name": quoted(str(mapping.element))},
                )
            )
    if not monthly:
        out.append(_header_setting(one, reading, table, in_file))
        out.append(_date_setting(one, readings, reading, in_file))
    if chosen.get("first_year"):
        out.append(
            Setting(
                _("Two-digit years"),
                value=_("From %(year)d") % {"year": chosen["first_year"]},
                why=_("Your answer"),
            )
        )
    if decimal := _decimal_setting(one, reading, table):
        out.append(decimal)
    held = {v for r in readings if r.guess for v in variables_of(r.mapping)}
    if "prcp" in held or "prcp_unit" in reading.open:
        out.append(_unit_setting("prcp_unit", _that_has(readings, reading, "prcp"), several,
                                 _asked(readings, "prcp_unit")))  # fmt: skip
    if held & {"tmax", "tmin"} or "temp_unit" in reading.open:
        out.append(_unit_setting("temp_unit", _that_has(readings, reading, "tmax", "tmin"),
                                 True, _asked(readings, "temp_unit")))  # fmt: skip
    out.append(_missing_setting(one, reading, in_file))
    if trace := _trace_setting(readings, chosen):
        out.append(trace)
    station = mapping.station
    if station is not None or "station" in one["columns"].get(_sig(run, reading.name), {}):
        name = station if station is not None else _("found")
        out.append(
            Setting(
                _("Stations"),
                "station",
                [
                    Option("column", _("In the column %(name)s") % {"name": quoted(str(name))}
                           if station is not None else _("In a column"),
                           checked=station is not None),
                    Option("one", _("The file is one station"), checked=station is None),
                ],
                why=in_file if station is not None else _("Your choice"),
            )
        )  # fmt: skip
    if len(one["files"]) > 1 and not one["parts"]:
        joined = chosen.get("join") == "join"
        out.append(
            Setting(
                _("Each file is"),
                "join",
                [
                    Option("apart",
                           _("One station") if station is None else _("Stations of its own"),
                           checked=not joined),
                    Option("join", _("A part of one station") if station is None else
                           _("A part of the same stations"), checked=joined),
                ],
                why=_("The files are joined by date")
                if joined
                else _("Named after the file; you can change it next")
                if station is None
                else in_file,
            )
        )  # fmt: skip
    return out


def _sig(run, name: str) -> str:
    return run.report["imports"]["files"][name]["sig"]


def _asked(readings: list, name: str) -> bool:
    return any(name in r.asked for r in readings)


def variables_of(mapping) -> list[str]:
    if mapping.layout == "monthly":
        return [v for v in VARIABLES if v in mapping.elements or v == mapping.variable]
    return [v for v in VARIABLES if getattr(mapping, v) is not None]


def _that_has(readings: list, reading, *variables):
    """The file shown, or the first that has one of the variables."""
    for r in (reading, *readings):
        if r.guess and set(variables) & set(variables_of(r.mapping)):
            return r
    return reading


def _header_setting(one: dict, reading, table, in_file: str) -> Setting:
    row = reading.mapping.header_row
    why = reading.guess.reasons.get("header_row")
    first = reading.mapping.first_row
    rows = [n for n in range(1, min(first + 3, len(table.rows)) + 1) if any(table.rows[n - 1])]
    options = [
        Option(str(n), _("Row %(row)d") % {"row": n}, checked=n == row)
        for n in dict.fromkeys([*([row] if row else []), *rows])
    ]
    options.append(Option("none", _("No names"), checked=row is None))
    out = Setting(_("Column names"), "header_row", options, why=in_file)
    if "header_row" in one["set"]:
        out.why = _("Your choice")
    elif why is not None and why.kind == "unmatched":
        out.check = True
        out.why = (
            _(
                "Check: the names in row %(row)d make %(names)d columns and the data %(columns)d, "
                "so say which is which above the table"
            )
            % why.facts
        )
    return out


def _decimal_setting(one: dict, reading, table) -> Setting | None:
    names = {".": _("Point"), ",": _("Comma")}
    out = Setting(_("Decimal mark"), "decimal")
    if "decimal" in reading.open:
        out.options = [Option("", _("Choose above"), checked=True), *_choices(names, "")]
        out.why, out.check = _("Your answer is needed"), True
        return out
    why = reading.guess.reasons.get("decimal")
    if table.is_workbook and (why is None or why.kind != "cell"):
        return None  # stored as numbers
    out.options = _choices(names, reading.mapping.decimal)
    if why is not None and why.kind == "cell":
        out.why = _("%(text)s in row %(row)s") % {
            "text": why.facts["text"],
            "row": why.facts["row"],
        }
    elif "decimal" in one["set"]:
        out.why = _("Your answer") if "decimal" in reading.asked else _("Your choice")
    else:
        out.why = _("No value has a decimal")
    return out


def _trace_setting(readings: list, chosen: dict) -> Setting | None:
    found = list(
        dict.fromkeys(
            c for r in readings if "trace" in r.asked for c in r.asked["trace"].facts["codes"]
        )
    )
    meaning = chosen.get("trace")
    if not found or meaning is None or (meaning == "value" and chosen.get("trace_value") is None):
        return None
    value = {
        "zero": _("0 mm"),
        "missing": _("Missing"),
        "value": _("%(value)s mm") % {"value": numbers.number(chosen.get("trace_value") or 0, 3)},
    }[meaning]
    label = _("%(codes)s in rain") % {"codes": and_list([quoted(code_text(c)) for c in found])}
    return Setting(label, value=value, why=_("Your answer"))


# ---- cells that can't be read ----------------------------------------------------------------


@dataclass
class ProblemView:
    row: int
    text: str
    code: str = ""  # a text that can be read as missing


def problem_view(problem) -> ProblemView:
    where = {"row": problem.row, "column": problem.name, "cell": quoted(problem.cell)}
    if problem.index is None:
        text = _("%(problem)s") % {"problem": problem.message}
        return ProblemView(problem.row, text)
    words = {
        "number": _("column %(column)s: %(cell)s is not a number"),
        "date_as_number": _("column %(column)s: %(cell)s is a date, not a number"),
        "date": _("column %(column)s: %(cell)s is not a date"),
        "calendar": _("column %(column)s: %(cell)s is not a date in the calendar"),
        "century": _("column %(column)s: the year of %(cell)s has two digits"),
        "impossible_year": _("column %(column)s: the year of %(cell)s is not possible"),
        "month_of_year": _("column %(column)s: %(cell)s is not a year and month"),
        "year": _("column %(column)s: %(cell)s is not a year"),
        "month": _("column %(column)s: %(cell)s is not a month"),
        "day": _("column %(column)s: %(cell)s is not a day"),
        "no_date": _("column %(column)s: there is no date"),
        "no_station": _("column %(column)s: there is no station"),
        "no_such_day": _("column %(column)s: %(cell)s is on a day that the month doesn't have"),
        "twice": _("column %(column)s: the month is there twice"),
        "mixed_dates": _(
            "column %(column)s: %(cell)s is text, but other rows have real dates. The spreadsheet "
            "program probably swapped day and month in those. Import the original file again with "
            "this column as text"
        ),
    }
    template = words.get(problem.kind)
    text = template % where if template else f"{problem.name}: {problem.message}"
    code = ""
    if problem.kind == "number" and problem.cell and not _is_number(problem.cell):
        code = problem.cell
    return ProblemView(problem.row, text, code)


def _is_number(text: str) -> bool:
    try:
        float(text.replace(",", "."))
        return True
    except ValueError:
        return False


def error_sentence(exc: Exception) -> str:
    """Why a file can't be read at all (the core's ``TableError`` and ``MappingError``)."""
    words = {
        "old_excel": _("This is an old Excel file (.xls). Open it in Excel or LibreOffice and save "
                       "it as .xlsx or .csv."),
        "too_large": _("The file is too large to read here. Split it, or make station files from "
                       "it with “climpact convert” on your computer."),
        "web_page": _("This is a web page, not a file of data."),
        "empty": _("The file is empty."),
        "not_text": _("This is not a text file or an Excel workbook (.xlsx)."),
        "quote": _("A quotation mark in the file is not closed, so the rows after it can't be "
                   "read."),
        "damaged": _("The file is damaged, or is not a workbook."),
        "opendocument": _("This is an OpenDocument file. Save it as .xlsx or .csv."),
        "zip": _("This is not an Excel workbook (.xlsx)."),
        "no_openpyxl": _("Reading .xlsx files needs openpyxl, which is not installed. Save the "
                         "sheet as .csv."),
        "no_data": _("No rows of daily data were found."),
        "units_differ": _("The names of the maximum and minimum temperature columns give different "
                          "units."),
        "no_name": _("The column names are not in that row."),
        "two_names": _("Two columns have the same name."),
        "names": _("The names don't fit the columns of the data. Choose “No names” and say which "
                   "column is which."),
        "start": _("There is data above the first row of data."),
    }  # fmt: skip
    kind = getattr(exc, "kind", "")
    if kind in words:
        return words[kind]
    text = str(exc)
    return text[:1].upper() + text[1:] + ("" if text.endswith(".") else ".")


def remark_sentences(remarks: list) -> list[str]:
    """What the core noticed while reading, but for what the review finds itself (repeated
    dates, a variable without values)."""
    out = []
    for r in remarks:
        f = getattr(r, "facts", {})
        kind = getattr(r, "kind", "")
        if kind == "notes":
            out.append(
                _("Row %(row)s and the rows after it are notes, and were left out: %(text)s")
                % {"row": f["row"], "text": quoted(f["text"][:80])}
            )
        elif kind == "time_of_day":
            out.append(
                _(
                    "The dates have a time of day, which was left out: %(text)s in row %(row)s is "
                    "read as %(day)s. Check that this is the day the values are for."
                )
                % {"text": quoted(f["text"]), "row": f["row"], "day": f["day"]}
            )
        elif kind == "gap":
            out.append(
                _("There are no rows between %(before)s and %(after)s.")
                % {"before": f["before"], "after": f["after"]}
            )
        elif kind == "implausible":
            unit = _("mm") if f["variable"] == "prcp" else _("°C")
            out.append(
                ngettext(
                    "%(count)s value of %(variable)s is not plausible: %(worst)s %(unit)s. Check "
                    "the unit and the missing codes.",
                    "%(count)s values of %(variable)s are not plausible, such as %(worst)s "
                    "%(unit)s. Check the unit and the missing codes.",
                    f["count"],
                )
                % {
                    "count": numbers.grouped(f["count"]),
                    "variable": codes([f["variable"]]),
                    "worst": numbers.number(f["worst"], 1),
                    "unit": unit,
                }
            )
        elif kind == "swapped":
            out.append(_("TX is below TN on most days: the columns may be swapped."))
        elif not kind:
            out.append(str(r))
    return list(dict.fromkeys(out))


# ---- the rows shown -------------------------------------------------------------------------


@dataclass
class Cell:
    text: str
    kind: str = ""  # open, missing, problem, unused, none
    span: int = 1


@dataclass
class ShownRow:
    kind: str
    number: str
    cells: list[Cell]
    read: list[Cell]


@dataclass
class Rows:
    columns: list[dict]  # a header each: index, options, label, and used
    heads: list[str]
    rows: list[ShownRow]
    days: list[list[Cell]] | None
    under: str
    first_number: int  # the first of the heads that is a number


def _cell(read) -> Cell:
    if read.state == "value":
        return Cell(numbers.as_written(read.text) if _is_number(read.text) else read.text)
    text = {
        "missing": _("missing"),
        "open": _("your answer"),
        "problem": _("not read"),
        "none": "–",
    }[read.state]
    return Cell(text, read.state)


def _read_cells(reads: dict, stations: bool) -> list[Cell]:
    names = (["station"] if stations else []) + ["date", *VARIABLES]
    out = []
    for n in names:
        read = reads.get(n)
        # A date is not a number: no minus signs in it.
        cell = Cell(read.text) if read and n in ("date", "station") and read.text else _cell(read)
        out.append(cell)
    return out


def rows_view(run, found: dict, one: dict, table, reading) -> Rows:
    from climpact.tabular import preview

    mapping = reading.mapping
    shown = preview(table, reading.guess, reading.problems)
    monthly = shown.days is not None
    roles = role_names(monthly)
    at = _roles_at(table, mapping)
    first_day = None
    if monthly:
        from climpact.tabular.convert import column_index

        first_day = column_index(table, mapping, mapping.day_1)
        days = {first_day + d * mapping.day_step: d + 1 for d in range(31)}
    columns = []
    for i, ref in zip(shown.columns, shown.refs, strict=True):
        role = at.get(i, NOT_USED)
        name = ref if isinstance(ref, str) else _("Column %(n)d") % {"n": i + 1}
        entry = {
            "index": i,
            "index_text": str(i),
            "classes": "" if role != NOT_USED else "import-select--unused",
            "role": role,
            "used": role != NOT_USED,
            "label": _("What the column %(name)s is") % {"name": name},
            "options": _choices(roles, role),
        }
        if monthly and i in days:
            day = days[i]
            entry.update(used=True, options=[], fixed=_("Day %(day)d") % {"day": day}
                         if day < 31 else _("… to day 31"))  # fmt: skip
        columns.append(entry)
    stations = mapping.station is not None
    siblings = _sibling_values(run, found, one, reading, shown) if one["parts"] else {}
    width = len(shown.columns)
    heads = ([_("Station")] if stations else []) + [_("Date"), _("PR mm"), _("TX °C"), _("TN °C")]
    rows = []
    for r in shown.rows:
        if r.kind == "gap":
            gap = [Cell("⋮", "gap", width)]
            rows.append(ShownRow("gap", "", gap, [Cell("⋮", "gap", len(heads))]))
            continue
        cells = [
            Cell(t, m or ("" if c["used"] or r.kind != "data" else "unused"))
            for t, m, c in zip(r.cells, r.marks, columns, strict=True)
        ]
        filled = [c for c in cells if c.text]
        if r.kind == "note" and len(filled) == 1:
            cells = [Cell(filled[0].text, "note", width)]
        if r.kind == "data":
            read = (
                [] if monthly else _read_cells({**r.reads, **siblings.get(r.number, {})}, stations)
            )
        else:
            word = {
                "note": _("A note, not read"),
                "names": _("Column names"),
                "units": _("Units"),
            }[r.kind]
            read = [Cell(word, "word", len(heads))]
        rows.append(ShownRow(r.kind, str(r.number), cells, read))
    days_read = None
    if monthly:
        days_read = [
            [Cell("⋮", "gap", len(heads))] if d is None else _read_cells(d, stations)
            for d in shown.days
        ]
    return Rows(columns, heads, rows, days_read, _under(one, reading, shown, monthly), 2 if stations
                else 1)  # fmt: skip


def _roles_at(table, mapping) -> dict[int, str]:
    from climpact.tabular import MappingError
    from climpact.tabular.convert import column_index

    out = {}
    for role in imports.ROLES:
        if (column := getattr(mapping, role)) is not None:
            try:
                out[column_index(table, mapping, column)] = role
            except (MappingError, IndexError):
                continue
    return out


def _sibling_values(run, found: dict, one: dict, reading, shown) -> dict[int, dict]:
    """In the rows of a file with one variable, what the files it is joined with have for
    the day; "your answer" until the user has said whether they are."""
    from climpact.tabular import Read, attempt

    held = set(variables_of(reading.mapping))
    group = next((g for g in one["parts"].values() if reading.name in g), [])
    others = [n for n in group if n != reading.name]
    answer = one["set"].get("join")
    if not others or answer == "apart":
        return {}
    dates = {r.number: r.reads["date"].text for r in shown.rows if r.kind == "data"}
    out: dict[int, dict] = {n: {} for n in dates}
    for name in others:
        table, other = imports.table_and_guess(run, found, one, name)
        tentative = other.guess.tentative()
        values = {}
        if answer == "join" and tentative is not None:
            tried = attempt(table, tentative).conversion
            df = next(iter(tried.stations.values())) if tried else None
            if df is not None:
                df = df.drop_duplicates(subset="date").set_index("date")
                values = {str(d.date()): row for d, row in df.iterrows() if str(d.date()) in
                          set(dates.values())}  # fmt: skip
        for v in set(variables_of(other.mapping)) - held:
            for number, date in dates.items():
                if answer is None:
                    out[number][v] = Read("open")
                elif date in values:
                    x = values[date][v]
                    out[number][v] = Read("missing") if x != x else Read("value", f"{x:.1f}")
    return out


def _under(one: dict, reading, shown, monthly: bool) -> str:
    if monthly:
        rows = len(reading.mapping.elements) or 1
        first = ngettext(
            "%(count)d row of the file makes one month.",
            "%(count)d rows of the file make one month.",
            rows,
        ) % {"count": rows}
        return (
            first
            + " "
            + _("A value on a day that doesn't exist, such as 30 February, is reported.")
        )
    if one["parts"]:
        return _(
            "If two files have a value for the same day and variable, that is reported, and you "
            "say which file to use."
        )
    if reading.problem_count:
        return _("Rows are numbered as in your spreadsheet.")
    parts = []
    for why, text, row in shown.proofs:
        if why == "date_order":
            words = _("the row that settles the order of the date (%(row)s)")
        elif why == "station":
            words = _("the first row of the next station (%(row)s)")
        else:
            words = _("the first %(code)s (%(row)s)")
        code = code_text(text) if _is_number(text) else quoted(text)
        parts.append(words % {"row": row, "code": code})
    if parts:
        return _("After the first rows: %(list)s.") % {"list": and_list(parts)}
    held = variables_of(reading.mapping)
    if held == ["prcp"]:
        return _(
            "A blank cell is missing, never 0 mm. A station with rain only gets the rain indices."
        )
    return _("A blank cell is missing, never 0 mm.")


# ---- the page --------------------------------------------------------------------------------


@dataclass
class StationView:
    name: str
    period: str
    days: str
    status: str
    warning: bool
    chosen: bool


@dataclass
class Step:
    key: str
    number: int
    label: str
    file: str
    state: str
    kind: str  # question, ready or done
    current: bool


@dataclass
class Page:
    """The columns page for one layout."""

    key: str
    files: list[Option]
    shown: str  # the file shown
    lead: str
    questions: list[QuestionView]
    settings: list[Setting]
    how: str
    error: str = ""
    problems: list[ProblemView] = field(default_factory=list)
    problems_title: str = ""
    more_problems: str = ""
    others: str = ""  # other files with cells that can't be read
    rows: Rows | None = None
    meta: str = ""
    sum: str = ""
    remarks: list[str] = field(default_factory=list)
    stations: list[StationView] = field(default_factory=list)
    stations_note: str = ""
    foot: str = ""
    leave: str = ""
    go: str = ""
    blocked: bool = False


def questions_of(one: dict, readings: list) -> list[QuestionView]:
    """Every question of the layout's files, each asked once; the answered ones stay, with
    their answer."""
    asked: dict[str, dict] = {}
    for r in readings:
        for name, question in r.asked.items():
            asked.setdefault(name, {})[r.name] = question
    open_ = {name for r in readings for name in r.open}
    out = []
    if one["parts"]:
        held = {r.name: variables_of(r.mapping) for r in readings if r.guess}
        out.append(join_question(one, held))
    for name, by_file in asked.items():
        if name not in open_ and name not in (
            "date_order", "trace", "missing", "prcp_unit", "temp_unit", "first_year", "decimal",
            "variable",
        ):  # fmt: skip
            continue  # a column's or the sheet's: its answer shows in the table
        if name == "date_order" and name not in open_ and name not in one["set"]:
            continue  # settled by another file
        view = question_view(name, by_file, one["set"])
        view.open = name in open_
        out.append(view)
    if one.get("clash") and imports.joined(one):
        out.append(clash_question(one))
    return out


def period(first: str, last: str) -> str:
    return first[:4] if first[:4] == last[:4] else f"{first[:4]}–{last[:4]}"


def days_text(count: int) -> str:
    return ngettext("%(count)s day", "%(count)s days", count) % {"count": numbers.grouped(count)}


def missing_share(percent: float) -> str:
    return _("%(percent)s%% missing") % {"percent": numbers.fixed(percent, 1)}


def _sum(one: dict, reading) -> str:
    """The line over the values read: the period, the days and what is missing."""
    mapping = reading.mapping
    held = variables_of(mapping)
    parts = []
    stations = reading.stations
    if held and len(held) < 3 and not one["parts"]:
        absent = [v for v in VARIABLES if v not in held]
        parts.append(
            _("%(variables)s only: no column for %(others)s")
            % {"variables": codes(held), "others": codes_or(absent)}
        )
    if len(stations) > 1:
        parts.append(_("%(count)d stations") % {"count": len(stations)})
    if stations:
        first, last = min(s.first for s in stations), max(s.last for s in stations)
        parts.append(period(first, last))
    if not stations and mapping.layout == "daily":
        parts.append(days_text(reading.rows))
    if len(stations) == 1:
        parts.append(days_text(stations[0].days))
        if one["parts"] and one["set"].get("join") == "join":
            parts.append(codes(VARIABLES))
        elif not reading.problem_count:
            parts.append(missing_share(stations[0].missing_percent))
    if reading.problem_count:
        parts.append(
            ngettext("%(count)s cell not read", "%(count)s cells not read", reading.problem_count)
            % {"count": numbers.grouped(reading.problem_count)}
        )
    if len(stations) > 1 and (changed := units_changed(mapping)):
        parts.append(changed)
    return " · ".join(parts)


def units_changed(mapping) -> str:
    units = unit_names()
    held = variables_of(mapping)
    from_, to = [], []
    if "prcp" in held and mapping.prcp_unit != "mm":
        from_.append(units[mapping.prcp_unit])
        to.append(_("mm"))
    if {"tmax", "tmin"} & set(held) and mapping.temp_unit != "C":
        from_.append(units[mapping.temp_unit])
        to.append(_("°C"))
    if not from_:
        return ""
    return _("%(units)s changed to %(to)s") % {"units": and_list(from_), "to": and_list(to)}


def _meta(reading) -> str:
    mapping = reading.mapping
    parts = [
        _("names in row %(row)d") % {"row": mapping.header_row}
        if mapping.header_row
        else _("no column names"),
        _("data from row %(row)d") % {"row": mapping.first_row},
    ]
    if mapping.layout == "monthly" or len(reading.stations) > 1:
        parts.append(
            ngettext("%(count)s row", "%(count)s rows", reading.rows)
            % {"count": numbers.grouped(reading.rows)}
        )
    else:
        parts.append(days_text(reading.stations[0].days if reading.stations else reading.rows))
    return " · ".join(parts)


def _lead(one: dict, readings: list, reading) -> str:
    count = len(one["files"])
    if reading.guess is None:
        return ""
    if any(r.problem_count for r in readings) and not any(r.open for r in readings):
        return ngettext(
            "The columns are clear, but some cells of this file can't be read.",
            "The columns are clear, but some cells of these files can't be read.",
            count,
        )
    if one["parts"]:
        return _("Each of these files holds one variable. Check how they are read.")
    if reading.mapping.layout == "monthly":
        return ngettext(
            "This file has a row for each month and a column for each day. Check how it is read.",
            "These files have a row for each month and a column for each day. Check how they are "
            "read.",
            count,
        )
    if count == 2:
        return _(
            "These files are not in Climpact's own format, so check how they are read. Say it "
            "once: it is used for both files."
        )
    if count > 1:
        return _(
            "These files are not in Climpact's own format, so check how they are read. Say it "
            "once: it is used for all %(count)d files."
        ) % {"count": count}
    text = (
        _("This workbook is not in Climpact's own format, so check how it is read.")
        if reading.sheets
        else _("This file is not in Climpact's own format, so check how it is read.")
    )
    if units_changed(reading.mapping):
        text += " " + _("Its values are changed to mm and °C.")
    return text


def station_count(one: dict, readings: list) -> int:
    """How many stations the files make, as far as is known."""
    chosen = {
        r.name: [s.name for s in r.stations if s.name not in one["skip"].get(r.name, [])]
        for r in readings
    }
    if not imports.joined(one):
        return sum(len(v) for v in chosen.values())
    return sum(
        len({s for n in group for s in chosen.get(n, []) if s}) or 1
        for group in imports.groups(one)
    )


def _go(one: dict, readings: list) -> str:
    count = len(one["files"])
    many = any(len(r.stations) > 1 for r in readings)
    if many or imports.joined(one) or one["parts"]:
        n = station_count(one, readings)
        if one["parts"] and one["set"].get("join") is None:
            n = len(one["parts"])
        return ngettext(
            "Read %(count)d station this way", "Read %(count)d stations this way", n
        ) % {"count": n}
    if count == 1:
        return _("Read the file this way")
    return _("Read %(count)d files this way") % {"count": count}


def _stations_table(one: dict, reading, space) -> list[StationView]:
    if len(reading.stations) < 2:
        return []
    skipped = one["skip"].get(reading.name, [])
    total = space.base_end - space.base_start + 1
    out = []
    for s in reading.stations:
        status = missing_share(s.missing_percent)
        if not s.recorded:
            status = _("no values")
        elif len(s.recorded) < 3:
            status = _("%(variables)s only") % {"variables": codes(s.recorded)} + " · " + status
        counts = base_years(s.years, s.recorded, space.base_start, space.base_end)
        lowest = min(counts.values(), default=0)
        warning = 6 * lowest < 5 * total
        if warning:
            status += " · " + base_text(lowest, total)
        out.append(
            StationView(
                s.name,
                period(s.first, s.last),
                numbers.grouped(s.days),
                status,
                warning,
                s.name not in skipped,
            )
        )
    return out


def base_text(covered: int, total: int, variables: str = "") -> str:
    """ "TX TN 14 of 30 base years"."""
    text = ngettext(
        "%(covered)d of %(total)d base year", "%(covered)d of %(total)d base years", total
    ) % {"covered": covered, "total": total}
    return f"{variables} {text}" if variables else text


def steps(run, current: str = "") -> list[Step]:
    """The strip at the top: a step for each layout, when there are several."""
    found = imports.state(run.report)
    out = []
    for i, (key, one) in enumerate(found["layouts"].items(), start=1):
        count = len(one["files"])
        if one["done"]:
            state, kind = _("read"), "done"
        else:
            readings = imports.evaluate(run, found, one)
            questions = [q for q in questions_of(one, readings) if q.open]
            state, kind = _step_state(questions, readings)
        label = "" if count == 1 else _files_label(one)
        out.append(Step(key, i, label, one["files"][0], state, kind, key == current))
    return out


def _step_state(questions: list, readings: list) -> tuple[str, str]:
    if questions:
        n = len(questions)
        return ngettext("%(count)d question", "%(count)d questions", n) % {"count": n}, "question"
    if any(r.error for r in readings):
        return _("can't be read"), "question"
    if n := sum(r.problem_count for r in readings):
        return (
            ngettext("%(count)s cell to settle", "%(count)s cells to settle", n)
            % {"count": numbers.grouped(n)},
            "question",
        )
    return _("no question"), "ready"


def _files_label(one: dict) -> str:
    count = len(one["files"])
    if one["parts"]:
        return _("%(count)d files with one variable each") % {"count": count}
    return _("%(count)d files with the same columns") % {"count": count}


def page(run, key: str, shown: str = "") -> Page:
    """The columns page of a layout, on one of its files."""
    found = imports.state(run.report)
    one = found["layouts"][key]
    readings = imports.evaluate(run, found, one)
    by_name = {r.name: r for r in readings}
    if shown not in by_name:
        bad = [r.name for r in readings if r.error or r.problem_count]
        shown = (bad or one["files"])[0]
    reading = by_name[shown]
    count = len(one["files"])
    questions = questions_of(one, readings)
    out = Page(
        key=key,
        files=[Option(r.name, _file_label(one, r), checked=r.name == shown) for r in readings],
        shown=shown,
        lead=_lead(one, readings, reading),
        questions=questions,
        settings=[],
        how=_("How this workbook is read")
        if count == 1 and reading.sheets
        else ngettext("How this file is read", "How these %(count)d files are read", count)
        % {"count": count},
        leave=ngettext("Leave this file out", "Leave these files out", count),
        go=_go(one, readings),
    )
    failed = [r for r in readings if r.error]
    if reading.error:
        out.error = _("%(file)s can't be read this way. %(why)s") % {
            "file": shown,
            "why": error_sentence(reading.error),
        }
    if reading.problem_count:
        out.problems_title = ngettext(
            "%(count)s cell in %(file)s can't be read",
            "%(count)s cells in %(file)s can't be read",
            reading.problem_count,
        ) % {"count": numbers.grouped(reading.problem_count), "file": shown}
        out.problems = _problem_views(reading)
        hidden = reading.problem_count - len(reading.problems)
        if hidden > 0:
            out.more_problems = ngettext(
                "And %(count)s more like these.", "And %(count)s more like these.", hidden
            ) % {"count": numbers.grouped(hidden)}
    others = [r.name for r in readings if r.name != shown and (r.error or r.problem_count)]
    if others:
        out.others = ngettext(
            "%(files)s has cells that can't be read too. Choose it under “In the file”.",
            "%(files)s have cells that can't be read too. Choose them under “In the file”.",
            len(others),
        ) % {"files": and_list(others[:5])}
    if reading.guess is not None and reading.error is None:
        chosen = one["set"]
        order = imports.settled_order(readings)
        if order and "date_order" in reading.asked:  # another file settles this one's
            chosen = {"date_order": order[0], **chosen}
        table, understood = imports.table_and_guess(run, found, one, shown, chosen)
        out.settings = settings_list(run, one, readings, reading, table)
        reading.guess = understood.guess
        out.rows = rows_view(run, found, one, table, reading)
        out.meta, out.sum = _meta(reading), _sum(one, reading)
        out.remarks = remark_sentences(reading.remarks)
        out.stations = _stations_table(one, reading, run.workspace)
        if out.stations:
            column = quoted(str(reading.mapping.station))
            out.stations_note = _("from the column %(name)s") % {"name": column}
    else:
        out.settings = _fallback_settings(one, run, shown)
    open_ = [q for q in questions if q.open]
    cells = sum(r.problem_count for r in readings)
    out.blocked = bool(open_ or cells or failed) or not station_count(one, readings)
    out.foot = _foot(run, key, count, len(open_), cells, bool(failed), out.blocked)
    return out


def _file_label(one: dict, reading) -> str:
    """A file in the list of those to show; with its variable when each has one."""
    if one["parts"] and reading.guess is not None:
        return f"{reading.name}: {codes(variables_of(reading.mapping))}"
    return reading.name


def combine_sentence(exc) -> str:
    """Why files can't be joined (the core's ``CombineError``)."""
    if exc.kind == "stations":
        return _(
            "The files can't be joined: some name their stations and others don't, so it isn't "
            "known which rows belong together."
        )
    if exc.kind == "twice":
        return _("The files can't be joined: %(day)s is in one of them more than once.") % {
            "day": exc.day
        }
    return _("The files can't be joined: two have a value for the same day.")


def _problem_views(reading) -> list[ProblemView]:
    """Each cell; rows that don't fit the columns are one problem, not one each."""
    out, seen, wide = [], set(), None
    for p in reading.problems:
        if p.kind == "width":
            if wide is None:
                wide = p
            continue
        view = problem_view(p)
        if view.code in seen:
            view.code = ""  # one button for a text that is there several times
        elif view.code:
            seen.add(view.code)
        out.append(view)
    if wide is not None:
        out.insert(
            0,
            ProblemView(
                wide.row,
                _(
                    "the row has more or fewer values than there are columns. If the decimal mark "
                    "is a comma, export the file with semicolons between the columns; if the "
                    "columns are separated by spaces, write a code where a value is missing"
                ),
            ),
        )
    return out


def _fallback_settings(one: dict, run, shown: str) -> list[Setting]:
    """What can be changed back when nothing can be read: the choices that led there."""
    chosen = one["set"]
    out = []
    if chosen.get("delimiter"):
        names = delimiter_names()
        out.append(Setting(_("Columns end at"), "delimiter", _choices(names, chosen["delimiter"]),
                           why=_("Your choice")))  # fmt: skip
    if "header_row" in chosen:
        row = chosen["header_row"]
        options = [
            Option(str(n), _("Row %(row)d") % {"row": n}, checked=n == row) for n in range(1, 11)
        ]
        options.append(Option("none", _("No names"), checked=row is None))
        out.append(Setting(_("Column names"), "header_row", options, why=_("Your choice")))
    return out


def _foot(
    run, key: str, count: int, questions: int, cells: int, failed: bool, blocked: bool
) -> str:
    if questions:
        text = ngettext(
            "%(count)d question to answer before %(files)s can be read.",
            "%(count)d questions to answer before %(files)s can be read.",
            questions,
        )
    elif cells:
        text = ngettext(
            "%(count)s cell to settle before %(files)s can be read.",
            "%(count)s cells to settle before %(files)s can be read.",
            cells,
        )
    elif failed or blocked:
        text = _("Nothing can be read from %(files)s with these settings.")
    else:
        following = [k for k, one in imports.waiting(run.report) if k != key]
        if following:
            one = run.report["imports"]["layouts"][following[0]]
            what = one["files"][0] if len(one["files"]) == 1 else _files_label(one)
            return _(
                "Next: %(what)s, then the table of all your stations. Nothing is added yet."
            ) % {"what": what}
        return _("Next: the table of your stations. Nothing is added yet.")
    files = ngettext("this file", "these files", count)
    return text % {"count": questions or numbers.grouped(cells), "files": files}


# ---- how the files were read, on Add stations -------------------------------------------------


@dataclass
class HowRead:
    key: str
    files: str
    columns: str
    values: str
    size: int
    remembered: bool


def describe(run) -> list[HowRead]:
    """ "How the files not in Climpact's format were read": a row for each layout."""
    out = []
    files = run.report.get("files") or {}
    for key, one in (run.report.get("imports") or {}).get("layouts", {}).items():
        if not one.get("done"):
            continue
        maps = {}
        for name in one.get("stations", []):
            for source in (files.get(name) or {}).get("converted", {}).get("from", []):
                maps[source["file"]] = source["mapping"]
        if not maps:
            continue
        from climpact.tabular import Mapping

        mappings = [Mapping.from_dict(m) for m in maps.values()]
        out.append(
            HowRead(
                key,
                ", ".join(one["files"]),
                _columns_text(mappings),
                _values_text(mappings),
                one.get("zip_size", 0),
                bool(one.get("remembered")),
            )
        )
    return out


def _columns_text(mappings: list) -> str:
    """ "Date (day/month/year), PR “Rainfall (mm)”, TX “Maximum temperature”"."""
    m = mappings[0]

    def name(column) -> str:
        return quoted(column) if isinstance(column, str) else _("column %(n)d") % {"n": column}

    parts = []
    if m.station is not None:
        parts.append(_("Station"))
    if m.date is not None:
        order = order_names().get(m.date_order or "")
        parts.append(_("Date (%(order)s)") % {"order": order.lower()} if order else _("Date"))
    else:
        parts.append(_("Year, month and day") if m.layout == "daily" else _("Year and month"))
    if m.layout == "monthly":
        parts.append(_("a column for each day"))
        words = m.elements or ({m.variable: ""} if m.variable else {})
        parts += [f"{codes([v])} {quoted(w)}" if w else codes([v]) for v, w in words.items()]
    else:
        for v in VARIABLES:
            column = next((c for x in mappings if (c := getattr(x, v)) is not None), None)
            if column is not None:
                parts.append(f"{codes([v])} {name(column)}")
    text = ", ".join(parts)
    if m.sheet:
        return _("Sheet %(sheet)s: %(columns)s") % {"sheet": quoted(m.sheet), "columns": text}
    return text


def _values_text(mappings: list) -> str:
    """ "mm and °C · decimal comma · −999 missing · T read as 0 mm"."""
    units = unit_names()
    rain = next((x for x in mappings if "prcp" in variables_of(x)), None)
    temp = next((x for x in mappings if {"tmax", "tmin"} & set(variables_of(x))), None)
    given = ([units[rain.prcp_unit]] if rain else []) + ([units[temp.temp_unit]] if temp else [])
    to = ([_("mm")] if rain else []) + ([_("°C")] if temp else [])
    text = and_list(given)
    if given != to:
        text = _("%(units)s changed to %(to)s") % {"units": text, "to": and_list(to)}
    parts = [text]
    if any(m.decimal == "," for m in mappings):
        parts.append(_("decimal comma"))
    missing = list(dict.fromkeys(c for m in mappings for c in m.missing))
    if missing:
        shown = ", ".join(code_text(c) if len(c) < 8 else quoted(c) for c in missing)
        parts.append(_("%(codes)s missing") % {"codes": shown})
    traces = {c: m.trace_value for m in mappings for c in m.trace}
    for value in dict.fromkeys(traces.values()):
        listed = ", ".join(code_text(c) for c, v in traces.items() if v == value)
        parts.append(
            _("%(codes)s read as %(value)s mm")
            % {"codes": listed, "value": numbers.number(value or 0, 3)}
        )
    return " · ".join(parts)
