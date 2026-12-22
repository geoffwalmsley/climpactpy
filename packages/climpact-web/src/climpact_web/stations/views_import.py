"""The columns page of Add stations (#396, board ``ImportFiles.dc.html``): how files that are
not in Climpact's format are read.

- ``stations:columns_start`` (``/w/<id>/add/<run>/columns``) opens the first layout whose
  files are not read yet, or the review table when there is none.
- ``stations:columns`` (``…/columns/<key>``) shows a layout, on the file ``?file=`` names. It
  is one form. Every control has a hidden ``was-<name>`` beside it with the value the page was
  made with, and only what differs is recorded (:func:`record`): what the user has not chosen
  is guessed again. A change is sent as it is made (htmx) and the body of the page comes back;
  without JavaScript "Show how it reads" (``intent=show``) does it. ``read`` reads the files
  and goes on to the next layout or the table, ``leave`` leaves them out and
  ``missing:<text>`` reads a text as missing. A corrected file in place of the one shown is an
  upload, so it goes to the review's address (:func:`corrected`), which asks for the human
  check. The addresses have no slash at the end: the hosted site's rate limit counts those
  under ``/add/`` that do, and a change to a setting is no upload.
- ``stations:columns_zip`` (``…/columns/<key>/files.zip``) is what was made from them, in
  Climpact's format, with how it was made.

The state is :mod:`.imports`'s, in the run's report; the words are :mod:`.imports_page`'s.
"""

from __future__ import annotations

import re

from django.db import transaction
from django.http import FileResponse, Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from climpact_web.batch.models import BatchRun
from climpact_web.stations import imports, imports_page
from climpact_web.stations.station_file import VARIABLES
from climpact_web.stations.views_add import get_staged, read_uploads, review_url, take

STRUCTURE = ("sheet", "delimiter", "header_row", "layout")  # which columns there are
DATE_PARTS = ("year", "month", "day")


def columns_url(run: BatchRun, key: str) -> str:
    return reverse("stations:columns", args=[run.workspace_id, run.pk, key])


def next_url(run: BatchRun) -> str:
    """The first layout to set, or the review table."""
    left = imports.waiting(run.report)
    return columns_url(run, left[0][0]) if left else review_url(run)


@require_GET
def start(request, workspace_id, run_id):
    return redirect(next_url(get_staged(request, workspace_id, run_id)))


def _get_layout(run: BatchRun, key: str) -> tuple[dict, dict]:
    found = imports.state(run.report)
    if key not in found["layouts"]:
        raise Http404
    return found, found["layouts"][key]


@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def columns(request, workspace_id, run_id, key):
    run = get_staged(request, workspace_id, run_id)
    if key not in imports.state(run.report)["layouts"]:
        return redirect(next_url(run))  # left out, or read as another: an old address
    with imports.in_turn(imports.sizes(run)):
        return _columns(request, run, key)


def _columns(request, run: BatchRun, key: str):
    if request.method != "POST":
        return show(request, run, key, request.GET.get("file", ""))
    intent = request.POST.get("intent", "")
    if intent == "leave":
        imports.forget(run, imports.state(run.report)["layouts"][key]["files"])
        _keep(run)
        return redirect(next_url(run))
    with transaction.atomic():
        # One change at a time: a change sent while another is recorded waits for it.
        run = BatchRun.objects.select_for_update().get(pk=run.pk)
        found, one = _get_layout(run, key)
        if record(request.POST, run, found, one, intent):
            imports.reopen(run, found, key)
            _keep(run)
    shown = request.POST.get("file", "")
    if intent == "read":
        return read(request, run, key, shown)
    if request.headers.get("HX-Request"):
        return show(request, run, key, shown, part=True)
    return redirect(f"{columns_url(run, key)}?{_query(shown)}")


def _query(shown: str) -> str:
    from urllib.parse import urlencode

    return urlencode({"file": shown})


def _keep(run: BatchRun) -> None:
    run.touch()
    run.save()


def show(request, run, key, shown="", part=False, error="", status=200):
    page = imports_page.page(run, key, shown)
    context = {
        "data_page": True,
        "run": run,
        "space": run.workspace if run.workspace.stations.exists() else None,
        "page": page,
        "steps": imports_page.steps(run, key),
        "error": error,
        "action": columns_url(run, key),
        "review_url": review_url(run),
        "accept": imports.ACCEPT,
    }
    template = "stations/_import_body.html" if part else "stations/import.html"
    return render(request, template, context, status=status)


def read(request, run, key, shown):
    """Read the layout's files, or say what is left to settle."""
    from climpact.tabular import CombineError

    error = ""
    try:
        imports.read(run, key)
    except imports.NotReady:
        page = imports_page.page(run, key, shown)
        error = page.foot
    except CombineError as exc:
        if exc.kind == "clash":
            found, one = _get_layout(run, key)
            one["set"].pop("prefer", None)
            one["clash"] = {
                "station": exc.station,
                "day": str(exc.day),
                "variable": exc.variable,
                "files": imports.files_with(run, found, one, exc.variable),
            }
            imports.keep(run, found)
        else:
            error = imports_page.combine_sentence(exc)
    else:
        _keep(run)
        return redirect(next_url(run))
    _keep(run)
    return show(request, run, key, shown, error=error, status=400)


def corrected(request, run):
    """A corrected file in place of the one shown, read with the same settings (sent to
    ``views_add.review_page``)."""
    key = request.POST.get("layout", "")
    if key not in imports.state(run.report)["layouts"]:
        return redirect(next_url(run))
    shown = request.POST.get("file", "")
    uploads = read_uploads(request)
    found, one = _get_layout(run, key)
    if not uploads or shown not in one["files"]:
        error = _("Choose the corrected file.") if not uploads else ""
        return show(request, run, key, shown, error=error, status=400)
    settings = {k: one[k] for k in ("set", "columns", "skip")}
    imports.forget(run, [shown])
    take(run, uploads)
    found = imports.state(run.report)
    if key in found["layouts"] and not found["layouts"][key]["done"]:
        found["layouts"][key].update(settings)
        imports.keep(run, found)
        _keep(run)
        name = uploads[-1][0]
        return redirect(f"{columns_url(run, key)}?{_query(name)}")
    return redirect(next_url(run))


# ---- what the form says --------------------------------------------------------------------


def changed(data) -> dict[str, str]:
    """The controls whose value differs from the one the page was made with."""
    return {
        name: value
        for name, value in data.items()
        if f"was-{name}" in data and value != data[f"was-{name}"]
    }


def record(data, run, found: dict, one: dict, intent: str) -> bool:
    """Keep what the user changed in a layout. Returns whether anything is new."""
    from climpact.tabular.mapping import PRCP_UNITS, TEMP_UNITS

    before = repr((one["set"], one["columns"], one["skip"]))
    chosen = one["set"]
    given = changed(data)
    name = data.get("file", "")
    if name not in one["files"]:
        name = one["files"][0]
    sig = found["files"][name]["sig"]
    columns = one["columns"].setdefault(sig, {})
    entry = found["files"][name]

    def setting(field: str) -> str | None:
        """A setting's new value: from the panel, or from the question about it."""
        return given.get(f"set-{field}") or given.get(f"answer-{field}")

    structure = {
        "sheet": entry["sheets"],
        "delimiter": tuple(imports_page.delimiter_names()),
        "layout": ("daily", "monthly"),
    }
    for field, allowed in structure.items():
        if (value := setting(field)) in allowed and value != chosen.get(field):
            chosen[field] = value
            one["columns"].clear()
            if field != "layout":
                chosen.pop("header_row", None)
    if value := setting("header_row"):
        if value == "none" or re.fullmatch(r"[1-9]\d{0,3}", value):
            chosen["header_row"] = None if value == "none" else int(value)
            one["columns"].clear()
    if not one["columns"]:
        columns = one["columns"].setdefault(sig, {})
        given = {k: v for k, v in given.items() if not re.match(r"col-|word-", k)}
    choices = {
        "date_order": ("dmy", "mdy", "ymd"),
        "decimal": (".", ","),
        "prcp_unit": PRCP_UNITS,
        "temp_unit": TEMP_UNITS,
        "variable": VARIABLES,
        "join": ("join", "apart"),
    }
    for field, allowed in choices.items():
        if (value := setting(field)) in allowed:
            chosen[field] = value
            if field == "join":
                chosen.pop("prefer", None)
                one.pop("clash", None)
    _record_answers(given, one)
    _record_missing(given, one, run, found, name)
    if intent.startswith("missing:") and (text := intent.removeprefix("missing:").strip()):
        chosen["extra"] = list(dict.fromkeys([*chosen.get("extra", []), text[:100]]))
    _record_columns(given, one, columns, run, found, name)
    if data.get("stations-shown") == name:
        listed, kept = data.getlist("station-listed"), set(data.getlist("station"))
        one["skip"][name] = [s for s in listed if s not in kept]
    if not columns:
        one["columns"].pop(sig, None)
    if not one["skip"].get(name):
        one["skip"].pop(name, None)
    return repr((one["set"], one["columns"], one["skip"])) != before


def _record_answers(given: dict, one: dict) -> None:
    from climpact_web.core import numbers

    chosen = one["set"]
    if (value := given.get("answer-missing")) in ("missing", "value"):
        chosen["doubt"] = value
    if (value := given.get("answer-trace")) in ("zero", "value", "missing"):
        chosen["trace"] = value
    if "trace-value" in given:
        amount = numbers.parse(given["trace-value"].replace(",", "."))
        chosen.pop("trace_value", None)
        if amount is not None and 0 <= amount < 1:
            chosen["trace_value"] = amount
    if "answer-first_year" in given:
        text = given["answer-first_year"].strip()
        chosen.pop("first_year", None)
        if re.fullmatch(r"1[6-9]\d\d|20\d\d", text):
            chosen["first_year"] = int(text)
    if (value := given.get("answer-prefer")) in one["files"]:
        chosen["prefer"] = value


def _record_missing(given: dict, one: dict, run, found: dict, name: str) -> None:
    chosen = one["set"]
    value = given.get("set-missing")
    if value == "found":
        chosen.pop("missing", None)
        chosen.pop("other", None)
    elif value == "blank":
        chosen["missing"] = []
        chosen.pop("other", None)
    elif value == "other" and not chosen.get("other"):
        # The field starts with the codes there are now.
        now = chosen.get("missing")
        if now is None:
            _table, reading = imports.table_and_guess(run, found, one, name)
            now = [c for c in reading.guess.mapping.missing if " " not in c]
        chosen["missing"], chosen["other"] = list(now), True
    if "codes" in given and chosen.get("other"):
        chosen["missing"] = list(dict.fromkeys(given["codes"].split()))[:50]


def _record_columns(given: dict, one: dict, columns: dict, run, found: dict, name: str) -> None:
    """What the columns are: a role chosen above a column, or as the answer to which of
    several columns has it. A role is one column's: the one that had it is not used then."""
    from climpact.tabular import MappingError, TableError
    from climpact.tabular.guess import column_ref

    roles = {int(k[4:]): v for k, v in given.items() if re.fullmatch(r"col-\d{1,4}", k)}
    asked = {
        k.removeprefix("answer-"): v
        for k, v in given.items()
        if k.removeprefix("answer-") in imports.ROLES
    }
    words = {k[5:]: v for k, v in given.items() if k[:5] == "word-" and k[5:] in VARIABLES}
    station = given.get("set-station")
    if not (roles or asked or words or station):
        return
    try:
        table, reading = imports.table_and_guess(run, found, one, name)
    except (TableError, MappingError):
        return
    mapping = reading.guess.mapping
    now = imports_page._roles_at(table, mapping)

    def give(role: str, column) -> None:
        for other in [r for r, c in columns.items() if c is not None and c == column]:
            columns[other] = None
        columns[role] = column
        # A date is one column or three.
        for other in DATE_PARTS if role == "date" else ("date",) if role in DATE_PARTS else ():
            if getattr(mapping, other) is not None or columns.get(other) is not None:
                columns[other] = None

    taken = {v for v in roles.values() if v in imports.ROLES}
    for index in roles:  # first, so that two columns can change places
        if (had := now.get(index)) and had not in taken:
            columns[had] = None
    for index, role in roles.items():
        if role in imports.ROLES and index < table.width:
            give(role, column_ref(table, mapping.header_row, index))
    for role, value in asked.items():
        question = reading.asked.get(role)
        options = question.facts.get("columns", ()) if question else ()
        if value.isdigit() and int(value) < len(options):
            give(role, options[int(value)])
    if words and mapping.element is not None:
        held = {**mapping.elements, **words}
        columns["element"] = mapping.element
        columns["elements"] = {v: w for v, w in held.items() if w}
    if station == "one":
        columns["station"] = None
    elif station == "column":
        columns.pop("station", None)


# ---- what was made ---------------------------------------------------------------------------


@require_GET
def columns_zip(request, workspace_id, run_id, key):
    run = get_staged(request, workspace_id, run_id)
    _found, one = _get_layout(run, key)
    path = imports.zip_path(run, key)
    if not one["done"] or not path.is_file():
        raise Http404
    name = one["files"][0].rsplit(".", 1)[0] + "_climpact.zip"
    return FileResponse(path.open("rb"), as_attachment=True, filename=name)
