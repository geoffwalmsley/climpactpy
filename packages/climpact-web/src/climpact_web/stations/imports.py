"""Files that are not in Climpact's format, on Add stations (#396).

A spreadsheet or a CSV export is not refused: the core (:mod:`climpact.tabular`, #395)
guesses which column is which, the user checks the guess on the columns page
(``ImportFiles.dc.html``, :mod:`.imports_page`, ``views_import.py``), and the stations it
makes are files in Climpact's format like any other, a row each of the review table
(:mod:`.add_stations`). A file in Climpact's format never comes here (:func:`is_other`).

Files with the same columns are one *layout*, and are set together. The originals wait in
the run's ``imports/`` folder, and its report has, under ``imports``:

``files``
    ``{name: {"sha256", "size", "sig", "sheets", "variables", "station", "workbook"}}``:
    what :func:`sniff` found, ``sig`` being the file's layout, ``sheets`` the sheets with
    daily data and ``station`` its one station, if a column names it.
``layouts``
    ``{key: layout}`` in the order they came. A layout has its ``files``; ``parts`` when
    they hold a variable each (``{station: [files]}``); what the user has ``set``, for every
    file; ``columns`` they chose, by ``sig``; the stations to ``skip``, by file; and ``done``
    once its files are read (``stations``, the files made; ``zip_size``), ``remembered``
    when it was read as an earlier one of the workspace.

Only what the user chose is kept: everything else is guessed again from the file whenever
it is shown or read, so a choice made for one file never hides what another one holds. The
workspace remembers the layouts it has read (``Workspace.imports``, :func:`remember`); a
later file with one of them goes straight to the table when nothing about it is new
(:func:`_as_remembered`).
"""

from __future__ import annotations

import copy
import functools
import hashlib
import json
import re
import shutil
import threading
import zipfile
from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from django.conf import settings
from django.utils import timezone

from climpact_web.stations.station_file import VARIABLES, decode

ACCEPT = (
    ".txt,.csv,.tsv,.dat,.prn,.xlsx,.xlsm,text/plain,text/csv,"
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
)
FOLDER = "imports"  # of the originals, in the run's folder
MADE = "made"  # of the zips of what was made from each layout
MAX_REMEMBERED = 30  # layouts a workspace keeps
MAX_SHEETS = 12  # looked at for daily data
KEEP_TABLES = 5 * 1024 * 1024  # bytes: a larger file is read again each time
LARGE = 1024 * 1024  # bytes: such files are read one at a time
_large = threading.RLock()
ROLES = ("date", "prcp", "tmax", "tmin", "station", "year", "month", "day", "element")
# What is set for every file of a layout and answers a question of the core's.
SHARED = ("date_order", "first_year", "decimal", "prcp_unit", "temp_unit", "variable")


# ---- which files ---------------------------------------------------------------------------


def is_workbook(data: bytes) -> bool:
    return data[:4] == b"PK\x03\x04" or data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def _six_columns(line: str) -> bool:
    """Whether a line looks like Climpact's: six values, the first three a date."""
    fields = line.replace(",", "\t").split()
    try:
        year, month, day = (float(f) for f in fields[:3])
    except ValueError:
        return False
    return len(fields) == 6 and 1000 <= year <= 2999 and 1 <= month <= 12 and 1 <= day <= 31


def is_other(data: bytes, ok: bool) -> bool:
    """Whether a file is in another format than Climpact's. ``ok`` is whether it reads as
    one of Climpact's: such a file is taken as it is, unless its column names say that the
    columns are others (rain last, inches). One that doesn't, but whose lines look like
    Climpact's, has mistakes in it, which the review reports with their lines."""
    if is_workbook(data):
        return True
    text = decode(data)
    if text is None:
        return False
    lines = [line for line in text.split("\n") if line.strip()]
    if not lines:
        return False
    if ok:
        return _names_disagree(lines[0])
    alike = sum(map(_six_columns, lines))
    return alike < len(lines) / 2


def _names_disagree(header: str) -> bool:
    from climpact.tabular.guess import column_role, column_unit

    names = header.split()
    if len(names) != 6:
        names = [n.strip().strip('"') for n in re.split(r"[,\t]", header)]
    if len(names) != 6:
        return False
    for name, expected in zip(names, ("year", "month", "day", *VARIABLES), strict=True):
        role = column_role(name)
        if role is not None and role != expected:
            return True
        if expected in VARIABLES and column_unit(name, expected) not in (None, "mm", "C"):
            return True
    return False


# ---- looking at a file, once ---------------------------------------------------------------


def folder(run) -> Path:
    return run.folder / FOLDER


@functools.lru_cache(maxsize=4)
def _kept_table(path: str, digest: str, sheet: str | None, delimiter: str | None):
    return _read_table(path, sheet, delimiter)


def in_turn(sizes):
    """Hold while files of these sizes are read. A large one takes many times its size in
    memory, and the hosted web server has little, so they are read one after the other.
    Not inside a transaction: the one before may be waiting for it."""
    return _large if any(size > LARGE for size in sizes) else nullcontext()


def sizes(run) -> list[int]:
    return [f["size"] for f in state(run.report)["files"].values()]


def _read_table(path: str, sheet: str | None, delimiter: str | None):
    from climpact.tabular import open_table

    workbook = is_workbook(Path(path).open("rb").read(8))
    limit = settings.IMPORT_MAX_WORKBOOK_MB if workbook else settings.IMPORT_MAX_TEXT_MB
    return open_table(path, sheet, delimiter, max_bytes=limit * 1024 * 1024)


def table_of(path: Path, digest: str, sheet: str | None = None, delimiter: str | None = None):
    """The file's cells. Small files are kept for the next request: every change to a
    setting reads them again."""
    if path.stat().st_size > KEEP_TABLES:
        return _read_table(str(path), sheet, delimiter)
    return _kept_table(str(path), digest, sheet, delimiter)


def sniff(path: Path, digest: str) -> dict:
    """What tells a file's layout. Raises the core's ``TableError`` or ``MappingError`` when
    it isn't a table of daily data."""
    from climpact.tabular import MappingError, guess
    from climpact.tabular.rows import plain
    from climpact.tabular.table import is_blank

    table = table_of(path, digest)
    sheets, found, failed = [], None, None
    names = table.sheets[:MAX_SHEETS] if table.is_workbook else [None]
    for sheet in names:
        one = table if sheet in (None, table.sheet) else table_of(path, digest, sheet)
        try:
            proposed = guess(one, **({"sheet": sheet} if sheet else {}))
        except MappingError as exc:  # a sheet of notes
            failed = failed or exc
            continue
        if sheet:
            sheets.append(sheet)
        found = found or (one, proposed)
    if found is None:
        raise failed
    table, proposed = found
    mapping = proposed.mapping
    names = []
    if mapping.header_row is not None:
        names = [
            "" if is_blank(c) else " ".join(plain(c).split())
            for c in table.rows[mapping.header_row - 1]
        ]
    asked = {q.field for q in proposed.questions}
    layout = ["workbook" if table.is_workbook else table.delimiter, *names]
    if not names:
        layout.append(table.width)
    return {
        "sig": hashlib.sha256(json.dumps(layout).encode()).hexdigest()[:12],
        "workbook": table.is_workbook,
        "sheets": sheets,
        "variables": [] if asked & set(VARIABLES) else
        [v for v in VARIABLES if getattr(mapping, v) is not None]
        or ([mapping.variable] if mapping.variable else []),
        "station": _one_station(table, mapping),
    }  # fmt: skip


def _one_station(table, mapping) -> str:
    from climpact.tabular.convert import column_index, station_text

    if mapping.station is None:
        return ""
    at = column_index(table, mapping, mapping.station)
    names = {station_text(r[at]) for r in table.rows[mapping.first_row - 1 :] if at < len(r)}
    names.discard("")
    return names.pop() if len(names) == 1 else ""


# ---- the layouts of a run ------------------------------------------------------------------


def state(report: dict) -> dict:
    """The report's imports: a copy, to change and keep with :func:`keep`."""
    found = copy.deepcopy(report.get("imports") or {})
    found.setdefault("files", {})
    found.setdefault("layouts", {})
    return found


def keep(run, found: dict) -> None:
    run.report = {**run.report, "imports": found}


def waiting(report: dict) -> list[tuple[str, dict]]:
    """The layouts whose files are not read yet, with their keys."""
    layouts = (report.get("imports") or {}).get("layouts") or {}
    return [(key, one) for key, one in layouts.items() if not one.get("done")]


_VARIABLE_WORDS = re.compile(
    r"rainfall|rain|precipitation|precip|prcp|pluie|lluvia|prec|tmax|tmin|maxt|mint|tasmax|tasmin|"
    r"maximum|minimum|max|min|temperature|temp|(?<![a-z])(pr|rr|tx|tn|pre)(?![a-z])",
)
# The Bureau of Meteorology's products: rain, maximum and minimum temperature.
_PRODUCTS = re.compile(r"idcjac00(09|10|11)")


def stem_of(name: str) -> str:
    """A file's name without the word for its variable: ``ulong_tmax.csv`` -> ``ulong``."""
    stem = _PRODUCTS.sub("", PurePosixPath(name).stem.casefold())
    return re.sub(r"[\W_]+", " ", _VARIABLE_WORDS.sub("", stem)).strip()


def _parts(files: dict[str, dict]) -> dict[str, list[str]]:
    """Files that hold a variable each, by the station they seem to be of."""

    def different(names: list[str]) -> bool:
        held = [files[n]["variables"][0] for n in names]
        return len(names) > 1 and len(set(held)) == len(held)

    single = [n for n, f in files.items() if len(f["variables"]) == 1]
    groups: dict[str, list[str]] = {}
    for name in single:
        groups.setdefault(files[name]["station"] or stem_of(name), []).append(name)
    if groups and all(map(different, groups.values())):
        return groups
    return {stem_of(single[0]): single} if different(single) else {}


def arrange(found: dict, names: list[str]) -> list[str]:
    """Put new files in layouts, by their columns. Returns the keys of the layouts that have
    changed."""
    files, layouts = found["files"], found["layouts"]
    unread = {n: files[n] for one in layouts.values() if not one.get("done") for n in one["files"]}
    unread |= {n: files[n] for n in names}
    changed = []
    parts = _parts(unread)
    joined = {n for group in parts.values() for n in group}
    if joined:
        sigs = sorted({files[n]["sig"] for n in joined})
        # Files of the same columns are taken together, whatever they hold.
        if any(files[n]["sig"] in sigs for n in unread if n not in joined):
            parts, joined = {}, set()
    if joined:
        key = hashlib.sha256("|".join(sigs).encode()).hexdigest()[:12]
        for other in [k for k, one in layouts.items() if set(one["files"]) & joined and k != key]:
            layouts[other]["files"] = [n for n in layouts[other]["files"] if n not in joined]
        one = layouts.setdefault(key, _new_layout())
        one.update(files=sorted(joined, key=list(unread).index), parts=parts, done=False)
        changed.append(key)
    for name in names:
        if name in joined:
            continue
        key = files[name]["sig"]
        one = layouts.setdefault(key, _new_layout())
        if name not in one["files"]:
            one["files"].append(name)
        one["done"] = False
        if key not in changed:
            changed.append(key)
    for key in [k for k, one in layouts.items() if not one["files"]]:
        del layouts[key]
    return changed


def _new_layout() -> dict:
    return {"files": [], "parts": None, "set": {}, "columns": {}, "skip": {}, "done": False}


def forget(run, names) -> None:
    """Take files out of the run, with the stations made from them. A layout that others
    are still in is read again."""
    found = state(run.report)
    for name in names:
        found["files"].pop(name, None)
        (folder(run) / name).unlink(missing_ok=True)
    for key, one in list(found["layouts"].items()):
        kept = [n for n in one["files"] if n in found["files"]]
        if kept == one["files"]:
            continue
        _drop_made(run, one)
        one.update(files=kept, done=False)
        if one["parts"]:
            parts = {k: [n for n in v if n in kept] for k, v in one["parts"].items()}
            one["parts"] = {k: v for k, v in parts.items() if v}
        if not kept:
            del found["layouts"][key]
    keep(run, found)


def _drop_made(run, one: dict) -> None:
    """Take the stations made from a layout off the table."""
    files = dict(run.report.get("files") or {})
    for name in one.pop("stations", []):
        files.pop(name, None)
        (run.files_dir / name).unlink(missing_ok=True)
    run.report = {**run.report, "files": files}


def reopen(run, found: dict, key: str) -> None:
    """Keep a layout whose settings have changed. If it was read, its stations go until it is
    read again: they were made with the settings before."""
    one = found["layouts"][key]
    if one["done"]:
        _drop_made(run, one)
        one["done"] = False
        one.pop("remembered", None)
    keep(run, found)


def files_with(run, found: dict, one: dict, variable: str) -> list[str]:
    """The files of a layout that have a variable."""
    out = []
    for r in evaluate(run, found, one):
        if any(variable in s.recorded for s in r.stations):
            out.append(r.name)
    return out


def carry_over(run):
    """The files whose columns are not set, in a run of their own, when the others are
    added: they are left out then, not lost. None when there are none."""
    left = dict(waiting(run.report))
    if not left:
        return None
    found = state(run.report)
    names = [n for one in left.values() for n in one["files"]]
    other = type(run)(workspace=run.workspace, owner=run.owner, workers=run.workers)
    report = {"imports": {"files": {n: found["files"][n] for n in names}, "layouts": left}}
    if run.report.get("metadata"):
        report["metadata"] = {**run.report["metadata"], "optional": True}
    other.report = report
    other.save()
    folder(other).mkdir(parents=True, exist_ok=True)
    for name in names:
        shutil.move(folder(run) / name, folder(other) / name)
        del found["files"][name]
    found["layouts"] = {k: one for k, one in found["layouts"].items() if k not in left}
    keep(run, found)
    run.save()
    return other


def carry_back(run, other) -> None:
    """Undo :func:`carry_over`: the others were refused, and the review stays as it was."""
    if other is None:
        return
    found, back = state(run.report), state(other.report)
    found["files"].update(back["files"])
    found["layouts"].update(back["layouts"])
    folder(run).mkdir(parents=True, exist_ok=True)
    for name in back["files"]:
        if (folder(other) / name).is_file():
            shutil.move(folder(other) / name, folder(run) / name)
    keep(run, found)
    run.save()
    other.delete_files()
    other.delete()


def replaced(run, names: list[str]) -> None:
    """Files of these names came again: forget the ones before, and that a station with the
    name of one was made here."""
    forget(run, [n for n in names if n in state(run.report)["files"]])
    found = state(run.report)
    for one in found["layouts"].values():
        if one.get("stations"):
            one["stations"] = [n for n in one["stations"] if n not in names]
    keep(run, found)


def take(run, uploads: dict[str, bytes]) -> dict[str, Exception]:
    """Keep files in other formats, look at each once and put them in layouts. A layout this
    workspace has read before is read at once if nothing about the files is new. Returns
    why a file isn't a table of daily data, by name; those files are not kept."""
    if not uploads:
        return {}
    with in_turn([*map(len, uploads.values()), *sizes(run)]):
        return _take(run, uploads)


def _take(run, uploads: dict[str, bytes]) -> dict[str, Exception]:
    from climpact.tabular import MappingError, TableError

    found = state(run.report)
    folder(run).mkdir(parents=True, exist_ok=True)
    refused = {}
    for name, data in uploads.items():
        path = folder(run) / name
        path.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        try:
            found["files"][name] = {"sha256": digest, "size": len(data), **sniff(path, digest)}
        except (TableError, MappingError) as exc:
            path.unlink()
            refused[name] = exc
    done = {key for key, one in found["layouts"].items() if one["done"]}
    changed = arrange(found, [n for n in uploads if n in found["files"]])
    for key in changed:
        _drop_made(run, found["layouts"][key])
    keep(run, found)
    for key in changed:
        remembered = run.workspace.imports.get(key)
        if remembered and (key in done or not found["layouts"][key]["set"]):
            _as_remembered(run, key, remembered)
    return refused


# ---- reading a file with what is set --------------------------------------------------------


@dataclass
class Found:
    """A station found in a file: what the columns page says of it."""

    name: str
    first: str  # dates
    last: str
    days: int
    missing_percent: float
    recorded: list[str]
    years: dict  # year_counts: the days with a value in each year


@dataclass
class Reading:
    """A file, read with a layout's settings."""

    name: str
    error: Exception | None = None  # nothing can be read with these settings
    guess: object = None  # climpact.tabular.Guess
    asked: dict = field(default_factory=dict)  # every question met, by field, in order
    open: list[str] = field(default_factory=list)  # those not answered
    problems: list = field(default_factory=list)
    problem_count: int = 0
    stations: list[Found] = field(default_factory=list)
    remarks: list = field(default_factory=list)
    rows: int = 0
    names: list = field(default_factory=list)  # of the sheet's columns, by position
    sheets: list[str] = field(default_factory=list)

    @property
    def mapping(self):
        return self.guess.mapping if self.guess else None

    @property
    def ready(self) -> bool:
        return self.error is None and not self.open and not self.problem_count


def _answer(question, chosen: dict, mapping) -> dict:
    """The settings that answer a question as the user has, or {}."""
    name = question.field
    if name in SHARED:
        value = chosen.get(name)
        usable = value is not None and (not question.options or value in question.options)
        return {name: value} if usable else {}
    codes = tuple(question.facts.get("codes") or ())
    if name == "missing":
        doubt = chosen.get("doubt")
        if doubt is None:
            return {}
        return {"missing": (*mapping.missing, *(codes if doubt == "missing" else ()))}
    if name == "trace":
        meaning = chosen.get("trace")
        if meaning == "missing":
            return {"missing": (*mapping.missing, *codes)}
        amount = 0.0 if meaning == "zero" else chosen.get("trace_value")
        if meaning is None or amount is None:
            return {}
        return {"trace": codes, "trace_value": float(amount)}
    return {}


def _given(entry: dict, chosen: dict, columns: dict) -> dict:
    given = {}
    if entry["workbook"]:
        sheets = entry["sheets"]
        given["sheet"] = chosen["sheet"] if chosen.get("sheet") in sheets else sheets[0]
    elif chosen.get("delimiter"):
        given["delimiter"] = chosen["delimiter"]
    if "header_row" in chosen:
        given["header_row"] = chosen["header_row"]
    if chosen.get("layout"):
        given["layout"] = chosen["layout"]
    if "missing" in chosen:
        given["missing"] = tuple(chosen["missing"])
    return given | {k: v for k, v in columns.items()}


def understand(path: Path, entry: dict, chosen: dict, columns: dict) -> tuple:
    """The table and :class:`Reading` of a file as far as the guess: the core's questions
    are answered in turn with the user's answers, since an answer can bring up the next (the
    unit, once the decimal mark is known). Returns (table, reading, settings given)."""
    from climpact.tabular import Question, guess

    given = _given(entry, chosen, columns)
    table = table_of(path, entry["sha256"], given.get("sheet"), given.get("delimiter"))
    reading = Reading(path.name, sheets=entry["sheets"])
    if len(entry["sheets"]) > 1 and chosen.get("sheet") not in entry["sheets"]:
        reading.asked["sheet"] = Question("sheet", "", tuple(entry["sheets"]))
        reading.open.append("sheet")
    rest_given = False
    while True:
        proposed = guess(table, **given)
        new: dict = {}
        for question in proposed.questions:
            reading.asked.setdefault(question.field, question)
            answer = _answer(question, chosen, proposed.mapping)
            if "missing" in new and "missing" in answer:
                answer["missing"] = tuple(dict.fromkeys((*new["missing"], *answer["missing"])))
            new |= answer
        new = {k: v for k, v in new.items() if given.get(k) != v or k not in given}
        if not new and not rest_given:
            # What was set without being asked: the unit of a file that gives none.
            rest_given = True
            new = {k: chosen[k] for k in SHARED if k in chosen and k not in given}
        if not new:
            break
        given |= new
    reading.open += [q.field for q in proposed.questions]
    # A trace that is read as missing gives the codes for missing, which leaves a doubtful
    # one of them unasked.
    doubt = "missing" in reading.asked and not {"missing", "doubt"} & set(chosen)
    if doubt and "missing" not in reading.open:
        reading.open.append("missing")
    if chosen.get("extra"):
        missing = dict.fromkeys((*proposed.mapping.missing, *chosen["extra"]))
        proposed.mapping = proposed.mapping.with_(missing=tuple(missing))
    reading.guess = proposed
    return table, reading, given


def _count(name: str, df) -> Found:
    import numpy as np

    df = df.drop_duplicates(subset="date", keep="last")
    first, last = df["date"].iloc[0], df["date"].iloc[-1]
    days = (last - first).days + 1
    present = {v: int(df[v].notna().sum()) for v in VARIABLES}
    recorded = [v for v in VARIABLES if present[v]]
    year = df["date"].dt.year.to_numpy() - first.year
    span = last.year - first.year + 1
    counts = {
        v: np.bincount(year[df[v].notna().to_numpy()], minlength=span).tolist() for v in VARIABLES
    }
    lost = sum(days - present[v] for v in recorded)
    return Found(
        name=name,
        first=str(first.date()),
        last=str(last.date()),
        days=days,
        missing_percent=round(100 * lost / (days * len(recorded)), 1) if recorded else 100.0,
        recorded=recorded,
        years={"start": int(first.year), **counts},
    )


@functools.lru_cache(maxsize=400)
def _evaluated(path: str, entry_text: str, chosen_text: str, columns_text: str) -> Reading:
    from climpact.tabular import MappingError, TableError, attempt

    entry, chosen = json.loads(entry_text), json.loads(chosen_text)
    try:
        table, reading, _ = understand(Path(path), entry, chosen, json.loads(columns_text))
    except (TableError, MappingError) as exc:
        return Reading(Path(path).name, error=exc.with_traceback(None), sheets=entry["sheets"])
    mapping = reading.guess.mapping
    reading.rows = sum(1 for row in table.rows[mapping.first_row - 1 :] if row)
    if mapping.header_row is not None:
        reading.names = [str(c or "") for c in table.rows[mapping.header_row - 1]]
    tentative = reading.guess.tentative()
    if tentative is None:
        return reading
    try:
        tried = attempt(table, tentative)
    except MappingError as exc:
        reading.error = exc.with_traceback(None)
        return reading
    if tried.error is not None:
        reading.problems, reading.problem_count = tried.error.problems, tried.error.count
    if tried.conversion is not None:
        reading.stations = [_count(n, df) for n, df in tried.conversion.stations.items()]
        reading.remarks = tried.conversion.warnings
    return reading


def _arguments(run, found: dict, one: dict, name: str) -> tuple[Path, dict, dict, dict]:
    entry = found["files"][name]
    return folder(run) / name, entry, one["set"], one["columns"].get(entry["sig"], {})


def evaluate(run, found: dict, one: dict) -> list[Reading]:
    """Every file of a layout, read with its settings. When the dates of one file settle
    the order of day and month, they settle it for those that fit both orders."""

    def read_one(name: str, chosen: dict) -> Reading:
        path, entry, _, columns = _arguments(run, found, one, name)
        texts = (json.dumps(x, sort_keys=True) for x in (entry, chosen, columns))
        return _evaluated(str(path), *texts)

    readings = [read_one(name, one["set"]) for name in one["files"]]
    settled = settled_order(readings)
    if settled is None:
        return readings
    chosen = {**one["set"], "date_order": settled[0]}
    return [read_one(r.name, chosen) if "date_order" in r.open else r for r in readings]


def settled_order(readings: list[Reading]) -> tuple[str, str, dict] | None:
    """The one order of day and month that the dates of some files settle: the order, the
    file and its facts."""
    out = {}
    for r in readings:
        why = r.guess.reasons.get("date_order") if r.guess else None
        if why is not None and why.kind == "cell":
            out.setdefault(r.mapping.date_order, (r.name, why.facts))
    return (next(iter(out)), *next(iter(out.values()))) if len(out) == 1 else None


def table_and_guess(run, found: dict, one: dict, name: str, chosen: dict | None = None):
    path, entry, own, columns = _arguments(run, found, one, name)
    table, reading, _ = understand(path, entry, chosen if chosen is not None else own, columns)
    return table, reading


# ---- the stations ---------------------------------------------------------------------------


class NotReady(Exception):
    """A layout still has a question or a problem, so nothing was read."""


@dataclass
class Made:
    """A station made from one or more files."""

    station: str  # the station column's text, or ""
    files: list[str]
    df: object
    mappings: dict[str, dict]  # by file
    remarks: list


def joined(one: dict) -> bool:
    return one["set"].get("join") == "join" and len(one["files"]) > 1


def groups(one: dict) -> list[list[str]]:
    """The files that make up a station each (or a set of stations)."""
    if not joined(one):
        return [[n] for n in one["files"]]
    return list(one["parts"].values()) if one["parts"] else [one["files"]]


def _converted(run, found: dict, one: dict, name: str):
    from climpact.tabular import convert

    order = settled_order(evaluate(run, found, one))
    # An order the file itself settles is found again.
    chosen = {"date_order": order[0], **one["set"]} if order else one["set"]
    table, reading = table_and_guess(run, found, one, name, chosen)
    return convert(table, reading.guess.mapping)


def make(run, found: dict, one: dict) -> list[Made]:
    """The stations of a layout. Raises :class:`NotReady`, or the core's ``CombineError``
    when files that are joined have a value for the same day."""
    if not all(r.ready for r in evaluate(run, found, one)):
        raise NotReady
    if one["parts"] and one["set"].get("join") is None:
        raise NotReady
    from climpact.tabular import combine

    out = []
    prefer = one["set"].get("prefer")
    for names in groups(one):
        conversions = [_converted(run, found, one, n) for n in names]
        stations = conversions[0].stations
        if len(names) > 1:
            first = names.index(prefer) if prefer in names else None
            stations = combine(conversions, prefer=first)
        skipped = {s for n in names for s in one["skip"].get(n, [])}
        for station, df in stations.items():
            if station in skipped:
                continue
            out.append(
                Made(
                    station,
                    names,
                    df,
                    {n: c.mapping.to_dict() for n, c in zip(names, conversions, strict=True)},
                    [
                        r
                        for c in conversions
                        for r in c.warnings
                        if r.facts.get("station", station) in (station, "")
                    ],
                )
            )
    return out


def _file_name(station: str, files: list[str], one: dict, taken: set[str]) -> str:
    from climpact_web.jobs.forms import safe_station_name

    part = next((k for k, v in (one["parts"] or {}).items() if v == files and len(v) > 1), "")
    base = station or part or PurePosixPath(files[0]).stem
    base = safe_station_name(base).replace(" ", "_")[:100]
    name, n = f"{base}.txt", 1
    while name.casefold() in taken:
        n += 1
        name = f"{base}_{n}.txt"
    taken.add(name.casefold())
    return name


def read(run, key: str) -> None:
    """Read a layout's files: a file in Climpact's format for each station, a row each of
    the review table, in place of what was made from them before. Raises as :func:`make`."""
    from climpact.tabular import station_file_text
    from climpact_web.stations import imports_page
    from climpact_web.stations.add_stations import read_file
    from climpact_web.stations.models import file_digest

    found = state(run.report)
    one = found["layouts"][key]
    made = make(run, found, one)
    _drop_made(run, one)
    report = dict(run.report)
    files = dict(report["files"])
    taken = {n.casefold() for n in files}
    texts = {}
    for station in made:
        name = _file_name(station.station, station.files, one, taken)
        text = station_file_text(station.df)
        texts[name] = text.encode("ascii")
        several = len(one["files"]) > 1 or len(made) > 1
        files[name] = {
            **read_file(texts[name]),
            "source": station.files,
            "from": imports_page.source_label(station.files, station.station if several else ""),
            "station": station.station,
            "converted": {
                "sha256": file_digest(text),
                "from": [
                    {
                        "file": n,
                        "sha256": found["files"][n]["sha256"],
                        "mapping": station.mappings[n],
                    }
                    for n in station.files
                ],
                "warnings": [str(r) for r in station.remarks],
            },
        }
        files[name]["warnings"] = [
            *files[name]["warnings"],
            *imports_page.remark_sentences(station.remarks),
        ]
    run.save_files(texts)
    one.update(done=True, stations=list(texts))
    one["zip_size"] = _save_zip(run, key, files, texts)
    found["layouts"][key] = one
    report["files"] = files
    run.report = {**report, "imports": found}
    remember(run, found, key, one)


def zip_path(run, key: str) -> Path:
    return run.folder / MADE / f"{key}.zip"


def _save_zip(run, key: str, files: dict, texts: dict[str, bytes]) -> int:
    """The stations' files and how each was made, as ``climpact convert`` writes them."""
    from climpact.io.output_files import software_credit

    path = zip_path(run, key)
    path.parent.mkdir(parents=True, exist_ok=True)
    now = timezone.now().strftime("%Y-%m-%dT%H:%M:%SZ")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in texts.items():
            z.writestr(name, data)
            record = files[name]["converted"]
            about = {
                "software": software_credit(),
                "created": now,
                "station_file": name,
                "days": data.count(b"\n"),
                "sources": [{**s, "warnings": record["warnings"]} for s in record["from"]],
            }
            text = json.dumps(about, indent=2, ensure_ascii=False) + "\n"
            z.writestr(f"{PurePosixPath(name).stem}.conversion.json", text)
    return path.stat().st_size


def delete_originals(run) -> None:
    """Once the stations are added, the originals are not kept."""
    shutil.rmtree(folder(run), ignore_errors=True)
    shutil.rmtree(run.folder / MADE, ignore_errors=True)


# ---- a layout read before -------------------------------------------------------------------


def _seen(run, found: dict, one: dict) -> dict:
    """What the files hold that the settings depend on: the codes, and the questions a fresh
    look asks."""
    codes, asked = set(), set()
    for name in one["files"]:
        path, entry, chosen, columns = _arguments(run, found, one, name)
        structure = {k: chosen[k] for k in ("sheet", "delimiter", "header_row", "layout")
                     if k in chosen}  # fmt: skip
        _, reading, _ = understand(path, entry, structure, columns)
        asked |= set(reading.asked)
        codes |= set(reading.guess.mapping.missing) | set(reading.guess.open_codes())
    return {"codes": sorted(codes), "asked": sorted(asked)}


def remember(run, found: dict, key: str, one: dict) -> None:
    """Keep a layout in the workspace, the latest last."""
    space = run.workspace
    kept = {k: v for k, v in (space.imports or {}).items() if k != key}
    chosen = {k: v for k, v in one["set"].items() if k not in ("prefer",)}
    kept[key] = {"set": chosen, "columns": one["columns"], **_seen(run, found, one)}
    space.imports = dict(list(kept.items())[-MAX_REMEMBERED:])
    space.save(update_fields=["imports"])


def _as_remembered(run, key: str, remembered: dict) -> None:
    """Read a layout as the workspace has before. The files stay waiting, with those
    settings, when one has something new: a code, a question, a cell that can't be read."""
    from climpact.tabular import CombineError

    found = state(run.report)
    one = found["layouts"][key]
    one["set"] = copy.deepcopy(remembered["set"])
    one["columns"] = copy.deepcopy(remembered["columns"])
    keep(run, found)
    try:
        seen = _seen(run, found, one)
        known = set(remembered["codes"]) | set(one["set"].get("extra", []))
        if set(seen["codes"]) <= known and set(seen["asked"]) <= set(remembered["asked"]):
            read(run, key)
            found = state(run.report)
            found["layouts"][key]["remembered"] = True
            keep(run, found)
    except (NotReady, CombineError, ValueError):
        pass


def read_again(space, name: str, data: bytes) -> tuple[str, bytes, dict] | None:
    """A corrected file of a station already added, on the File sheet (#465), read as the
    workspace read an earlier file with its columns: the name and the bytes of the file in
    Climpact's format, and what the report says of it (``warnings``, ``converted``). None when
    that can't be done without a question: no such file before, something new in this one, or
    several stations in it. Add stations asks."""
    from climpact_web.batch.models import BatchRun

    if not space.imports:
        return None
    run = BatchRun(workspace=space, report={"files": {}})  # not saved: a folder and a report
    try:
        if take(run, {name: data}) or len(run.report["files"]) != 1:
            return None
        ((made, entry),) = run.report["files"].items()
        return made, (run.files_dir / made).read_bytes(), entry
    finally:
        run.delete_files()
