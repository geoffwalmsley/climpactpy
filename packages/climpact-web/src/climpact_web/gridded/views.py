"""The gridded pages (#85), replacing the R app's two gridded screens
(``griddedStep1UI.R``, indices, and ``griddedStep2UI.R``, thresholds). A run is a place
of its own, like a workspace (#289, the Grid boards):

- ``gridded:start`` (``/gridded/``): Gridded, the browser's runs in a table
  (:func:`climpact_web.gridded.runs.entries`), New gridded run, and the sample grid.
- ``gridded:new``: choose the netCDF files: on this computer from a folder listing that
  shows each file's variables and dates, or by path and pattern (local mode, read in
  place; :mod:`climpact_web.gridded.listing`), by upload (size-limited, hosted), or the
  sample grid.
- ``gridded:setup`` (``<run>/setup/``, the GridSetup board, #293): one page of sections
  (the files, each with its header; which variable is TX, TN and precipitation, their
  units and how they are read; what to calculate; the base period; the indices; the
  output files; computing) beside a summary panel that is the check, updated as the form
  changes (``gridded:checks``) and again with the core's own reader before anything runs.
  Before a run it has a breadcrumb; after, it is the run's Set-up tab, and starting again
  keeps the results until the new ones are ready.
- ``gridded:run`` (``<run>/``), the run's Map tab: while the run calculates, or after it
  failed or was cancelled, one status line and the run's stages, and on failure what to
  change (#294, :mod:`climpact_web.gridded.stages`; ``gridded:progress`` polls them and
  swaps the map in when the run finishes, ``gridded:cancel`` cancels it); then the index
  rail, the map and the cell pane (#295, :mod:`climpact_web.gridded.map_page`);
  ``gridded:map_png``, ``gridded:map_values`` and the map's and cell's CSVs serve it. The
  old ``<run>/results`` address redirects here.
- ``gridded:files`` (``<run>/files/``), the Files tab: the index files grouped by theme,
  variable needed or frequency, each group with its zip; Download all, the links for
  ``wget -i`` and the run's record (``run.json``, the log).

Gridded runs are offered in local mode, and in hosted mode only with
``CLIMPACT_WEB_GRIDDED_HOSTED`` (``settings.GRIDDED_ENABLED``); otherwise every page is
404. Paths on the server's disk are only ever accepted in local mode. A run is visible
only to the browser session that created it, like a job.
"""

from __future__ import annotations

import csv
import datetime as dt
import functools
import io
import os
import re
import tempfile
import zipfile
import zlib
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.core import signing
from django.db import transaction
from django.forms.utils import ErrorDict
from django.http import FileResponse, Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.cache import patch_vary_headers
from django.utils.http import urlencode
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.gzip import gzip_page
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from climpact_web.core import numbers
from climpact_web.core.limits import disk_required, human_required
from climpact_web.gridded import inspection, listing, map_page, maps, runs, setup_page, stages
from climpact_web.gridded.forms import (
    MAX_FILES,
    SLOW_INDICES,
    PathsForm,
    RenameForm,
    SetupForm,
    UploadForm,
    all_indices,
    default_base,
    default_template,
    default_thresholds_name,
    expand,
    expand_pattern,
    has_pattern,
    path_lines,
)
from climpact_web.gridded.models import GriddedRun, Source
from climpact_web.jobs.models import Status
from climpact_web.jobs.views import OWNER_KEY, create_job, owner_token

SAMPLE_DIR = Path(__file__).resolve().parent / "sample_data"
SAMPLE_FILE = "climpact.sampledata.gridded.3x4.1991-2010.nc"
SAMPLE_INSTITUTION = ("Climpact sample", "CPS")
SAFE_NAME = re.compile(r"[^A-Za-z0-9._+-]")


def gridded_enabled(view):
    """404 unless gridded runs are offered in this mode."""

    @functools.wraps(view)
    def wrapper(request, *args, **kwargs):
        if not settings.GRIDDED_ENABLED:
            raise Http404
        return view(request, *args, **kwargs)

    return wrapper


def get_run(request, run_id) -> GriddedRun:
    owner = request.session.get(OWNER_KEY) or "-"
    run = get_object_or_404(GriddedRun, pk=run_id, owner=owner)
    run.settle()  # a new start that has finished takes the old results' place (#293)
    return run


# ---- Gridded: the runs ----------------------------------------------------------------------


@never_cache
@gridded_enabled
@require_safe
def start(request):
    """``/gridded/``: the browser's runs (the computer's, locally), most recently changed
    first (the GridList board); with none, one line and the sample grid."""
    owner = request.session.get(OWNER_KEY) or "-"
    return render(
        request,
        "gridded/start.html",
        {
            "entries": runs.entries(owner),
            "local": not settings.IS_HOSTED,
            "sample_name": SAMPLE_FILE,
        },
    )


# ---- New run: the files ----------------------------------------------------------------------


FOLDER_KEY = "gridded_folder"  # the session's last folder listed by the chooser (#292)


def chooser_folder(request, wanted: str | None, fallback: str | None = None) -> tuple[Path, str]:
    """The folder the chooser lists: ``wanted`` when it is one, else ``fallback``, the
    folder listed last in this session or the home folder; with an error when ``wanted``
    is not a folder."""
    error = ""
    if wanted:
        path = expand(wanted)
        if path.is_absolute() and path.is_dir():
            return path.resolve(), ""
        error = _("There is no folder %(path)s.") % {"path": wanted}
    for candidate in (fallback, request.session.get(FOLDER_KEY)):
        if candidate and Path(candidate).is_absolute() and Path(candidate).is_dir():
            return Path(candidate).resolve(), error
    return Path.home().resolve(), error


def chosen_paths(ticked: list[str], text: str) -> list[str]:
    """The files chosen so far, for the line under the chooser: those ticked, then those
    typed (patterns expanded), each once; paths that are not files left out quietly (the
    form says why when the files are read)."""
    out: list[str] = []
    for line in [*ticked, *path_lines(text)]:
        found = expand_pattern(line) if has_pattern(line) else [str(expand(line))]
        for path in found:
            if len(out) > MAX_FILES:
                return out
            if os.path.isabs(path) and os.path.isfile(path) and path not in out:
                out.append(path)
    return out


def new_context(
    request, data=None, paths_form=None, upload_form=None, folder=None, folder_error="", typed=None
) -> dict:
    """New gridded run (#292, the GridNew board). Locally: the folder listing (``folder``),
    the files ticked so far (``data``, the form posted, kept across folders), the paths box
    and what is chosen; ``paths_form`` with its errors once the files have been read."""
    local = not settings.IS_HOSTED
    context = {
        "upload_form": upload_form or UploadForm(),
        "max_upload_mb": settings.GRIDDED_MAX_UPLOAD_MB,
        "max_upload_bytes": settings.GRIDDED_MAX_UPLOAD_MB * 1024 * 1024,
        "max_files": MAX_FILES,
        "sample_name": SAMPLE_FILE,
        "sample_size": (SAMPLE_DIR / SAMPLE_FILE).stat().st_size,
        "local": local,
    }
    if not local:
        return context
    ticked = [p for p in data.getlist("file") if p] if data else []
    text = data.get("paths", "") if data else ""
    if folder is None:
        folder, folder_error = chooser_folder(request, None)
    request.session[FOLDER_KEY] = str(folder)
    context.update(
        paths_form=paths_form or PathsForm(),
        paths_value=text,
        browse=listing.listing(folder, ticked),
        folder_value=typed if folder_error and typed else str(folder),
        folder_error=folder_error,
        chosen=listing.summary(chosen_paths(ticked, text)),
        listing_url=reverse("gridded:new"),
        browse_action="browse:",
        listing_target="#file-listing",
        listing_swap="outerHTML",
    )
    return context


@gridded_enabled
@require_http_methods(["GET", "HEAD", "POST"])
def new(request):
    """New gridded run: choose the files. Hosted: an upload (posted to ``gridded:upload``).
    Locally: a folder listing, each netCDF file with a checkbox and what its header says,
    and a box for paths and patterns. The listing's folder links post the same form
    (``action=browse:<folder>``; the folder field, ``action=open``), so it works without
    JavaScript and keeps what is ticked; htmx swaps only the listing, and puts what is
    chosen in the line under it as files are ticked (``?tick=1``)."""
    if request.method != "POST" or settings.IS_HOSTED:
        if request.method == "POST":
            return redirect("gridded:new")
        folder = folder_error = None
        if not settings.IS_HOSTED and request.GET.get("dir"):
            folder, folder_error = chooser_folder(request, request.GET["dir"])
        context = new_context(request, folder=folder, folder_error=folder_error or "")
        return render(request, "gridded/new.html", context)
    # htmx asks for what is chosen with ?tick=1 (an hx-vals would reach the listing's
    # buttons too: htmx merges them from every ancestor).
    action = "tick" if request.GET.get("tick") else request.POST.get("action", "use")
    current = request.POST.get("current")
    typed = None
    if action.startswith("browse:"):
        folder, error = chooser_folder(request, action[7:], current)
    elif action == "open":
        typed = request.POST.get("folder", "").strip()
        folder, error = chooser_folder(request, typed, current)
    else:
        folder, error = chooser_folder(request, None, current)
    htmx = request.headers.get("HX-Request")
    form = None
    if action == "use":
        form = PathsForm(request.POST)
        if form.is_valid():
            run = create_run(request, Source.PATH, form.cleaned_data["paths"])
            return redirect("gridded:setup", run_id=run.pk)
        htmx = False  # the errors are shown with the whole page
    context = new_context(
        request, request.POST, form, folder=folder, folder_error=error, typed=typed
    )
    if htmx and action == "tick":
        return render(request, "gridded/_chosen.html", context)
    if htmx:
        return render(request, "gridded/_listing.html", context)
    return render(request, "gridded/new.html", context)


def create_run(request, source: str, paths: list[str]) -> GriddedRun:
    infos = [inspection.inspect_file(p) for p in paths]
    run = GriddedRun(owner=owner_token(request), source=source)
    run.files = [i.to_json() for i in infos]
    run.names = inspection.guess_names(infos)
    run.save()
    return run


@gridded_enabled
@require_POST
@human_required
def upload(request):
    """Uploaded netCDF files, kept in the run's own folder."""
    form = UploadForm(request.POST, request.FILES)
    if not form.is_valid():
        return render(request, "gridded/new.html", new_context(request, upload_form=form))
    with transaction.atomic():
        run = GriddedRun(owner=owner_token(request), source=Source.UPLOAD)
        run.save()
        run.uploads_dir.mkdir(parents=True, exist_ok=True)
        paths = []
        for uploaded in form.cleaned_data["files"]:
            name = SAFE_NAME.sub("_", Path(uploaded.name).name).lstrip(".") or "input.nc"
            target = run.uploads_dir / name
            n = 1
            while target.exists():
                n += 1
                target = run.uploads_dir / f"{Path(name).stem}_{n}{Path(name).suffix}"
            with target.open("wb") as out:
                for chunk in uploaded.chunks():
                    out.write(chunk)
            paths.append(str(target))
        infos = [inspection.inspect_file(p) for p in paths]
        for info, uploaded in zip(infos, form.cleaned_data["files"], strict=True):
            info.name = Path(uploaded.name).name
        run.files = [i.to_json() for i in infos]
        run.names = inspection.guess_names(infos)
        run.save()
    return redirect("gridded:setup", run_id=run.pk)


@gridded_enabled
@require_http_methods(["GET", "HEAD", "POST"])
@disk_required
def sample(request):
    """One click: a 3 x 4 cut of Climpact's sample grid (south-eastern Australia,
    1991-2010), read in place from the package."""
    if request.method != "POST":
        return redirect("gridded:new")
    run = create_run(request, Source.SAMPLE, [str(SAMPLE_DIR / SAMPLE_FILE)])
    run.files[0]["name"] = SAMPLE_FILE
    run.save()
    return redirect("gridded:setup", run_id=run.pk)


@gridded_enabled
@require_safe
def sample_file(request):
    path = SAMPLE_DIR / SAMPLE_FILE
    return FileResponse(path.open("rb"), as_attachment=True, filename=SAMPLE_FILE)


# ---- Set-up ----------------------------------------------------------------------------------


def base_days(summary: inspection.Summary, start: int, end: int) -> int:
    """Days of the files' time axis in the base period's years, assuming every day from
    the first to the last date is present (the core counts the actual days; the final
    check before a run uses its reader)."""
    if not summary.first or start > end:
        return 0
    calendar = (summary.calendar or "standard").lower()

    def ordinal(year: int, month: int, day: int) -> int:
        if calendar == "360_day":
            return year * 360 + (month - 1) * 30 + min(day, 30)
        if calendar in ("noleap", "365_day"):
            return (
                year * 365
                + dt.date(2001, month, min(day, 28) if month == 2 else day).timetuple().tm_yday
            )
        return dt.date(year, month, day).toordinal()

    first = ordinal(*(int(p) for p in summary.first.split("-")))
    last = ordinal(*(int(p) for p in summary.last.split("-")))
    lo = max(first, ordinal(start, 1, 1))
    hi = min(last, ordinal(end, 12, 30 if calendar == "360_day" else 31))
    return max(0, hi - lo + 1)


def run_summary(run: GriddedRun, names: dict | None = None):
    infos = run.file_infos()
    problems, summary = inspection.check_names(infos, names or run.names)
    return infos, problems, summary


def initial_setup(run: GriddedRun, summary: inspection.Summary) -> dict:
    from climpact.gridded.indices import WRAPPER_PARAMS
    from climpact.gridded.io import DEFAULT_MAX_VALUES
    from climpact_web.batch.forms import cpu_count

    offered = inspection.in_data(run.names)
    names = {r: inspection.NOT_IN_DATA if n is None else n for r, n in run.names.items()}
    if run.options.get("task"):  # not those of an upload kept from a start refused
        initial = {**run.options, **names}
        if set(initial.get("indices") or []) >= set(all_indices(offered)):
            # Every index the variables allow: those left out are ticked too (hidden), so
            # that choosing the missing variable later brings its indices with it (#447).
            initial["indices"] = all_indices()
        return initial
    start, end = default_base(summary.first_year, summary.last_year)
    institution, institution_id = SAMPLE_INSTITUTION if run.source == Source.SAMPLE else ("", "")
    return {
        **names,
        "task": "indices",
        "thresholds_source": "compute",
        "base_start": start,
        "base_end": end,
        "template": default_template(summary.first_year, summary.last_year),
        "thresholds_name": default_thresholds_name(run.files, start, end),
        "institution": institution,
        "institution_id": institution_id,
        "indices": all_indices(),
        **{k: getattr(WRAPPER_PARAMS, k) for k in SetupForm.PARAMS},
        "workers": max(1, min(4, cpu_count() - 1)),
        "max_values": default_max_values(summary, DEFAULT_MAX_VALUES, len(offered)),
        "rechunk": "auto",
    }


PROGRESS_BLOCKS = 20  # aim for about this many blocks, so progress moves in small steps


def default_max_values(summary: inspection.Summary, core_default: int, variables: int = 3) -> float:
    """Values read at once, in millions: the core's default (5 million), or less for a
    small grid, so that it is read in about :data:`PROGRESS_BLOCKS` blocks. Progress is
    reported after each block, so a grid of one or two blocks would show none for most
    of the run."""
    total = summary.days * summary.cells * variables
    value = min(core_default, total / PROGRESS_BLOCKS) if total else core_default
    return max(0.1, round(value / 1e6, 1))


def setup_form(run: GriddedRun, data=None, files=None) -> SetupForm:
    infos, _problems, summary = run_summary(run, _names_from(data) if data else None)
    uploaded = run.options.get("thresholds_uploaded", "")
    return SetupForm(
        data,
        files,
        choices=inspection.variable_choices(infos),
        summary=summary,
        initial=None if data else initial_setup(run, summary),
        thresholds_uploaded=uploaded,
        thresholds_folder=run.thresholds_dir if uploaded else None,
    )


def _names_from(data) -> dict:
    """The variables chosen in a posted form, as a run's names: None for one that is not
    in the data (#447), "" for one still to be chosen."""
    posted = {role: (data.get(role) or "") for role in inspection.ROLES}
    return {r: None if name == inspection.NOT_IN_DATA else name for r, name in posted.items()}


def outputs_preview(form: SetupForm, summary: inspection.Summary, names: dict) -> dict:
    """What the run will write: the number of index files and a few of their names, of
    the indices the variables in the data allow (#447)."""
    from dataclasses import replace

    from climpact.gridded.indices import WRAPPER_PARAMS, index_files

    data = form.cleaned_data if form.is_bound and hasattr(form, "cleaned_data") else form.initial
    values = {}
    for key in SetupForm.PARAMS:
        value = data.get(key) if data else None
        if value is not None:
            values[key] = value
    try:
        params = replace(WRAPPER_PARAMS, **values)
        specs = index_files(params, inspection.in_data(names))
    except (TypeError, ValueError):
        return {}
    chosen = set(data.get("indices") or []) if data else set()
    if chosen or form.is_bound:
        specs = [s for s in specs if s.index in chosen]
    template = (data.get("template") if data else "") or default_template(
        summary.first_year, summary.last_year
    )
    try:
        examples = [s.filename(template) for s in specs[:3]]
    except ValueError:
        examples = []
    slow = sorted({s.index for s in specs if s.index in SLOW_INDICES})
    return {"count": len(specs), "examples": examples, "slow": slow, "specs": specs}


def setup_context(request, run: GriddedRun, form: SetupForm, preflight_error: str = "") -> dict:
    """The set-up page (the GridSetup board, #293): the Files table, the form's sections
    and the summary panel (setup_page.build)."""
    from climpact_web.batch.forms import cpu_count

    names = _names_from(form.data) if form.is_bound else run.names
    infos, problems, summary = run_summary(run, names)
    local = not settings.IS_HOSTED
    outputs = outputs_preview(form, summary, names)
    page = setup_page.build(
        run,
        form,
        infos,
        names,
        problems,
        summary,
        outputs,
        local=local,
        folder=Path(settings.RUNS_DIR),
        cores=cpu_count() if local else None,
        preflight_error=preflight_error,
    )
    groups = inspection.group_files(infos)
    paths = [f.path for f in infos]
    for group in groups:  # each row's Header opens its first file's
        group.number = paths.index(group.head.path)
    breadcrumb = [
        {"label": _("Gridded"), "url": reverse("gridded:start")},
        {"label": _("New run"), "url": reverse("gridded:new")},
        {"label": _("set-up")},
    ]
    return {
        "run": run,
        "form": form,
        "files": infos,
        "file_groups": groups,
        "setup_breadcrumb": breadcrumb,
        "names": names,
        "problems": problems,
        "summary": summary,
        "outputs": outputs,
        "preflight_error": preflight_error,
        "local": local,
        "job_active": run.job_active,
        "max_upload_mb": settings.GRIDDED_MAX_UPLOAD_MB,
        **page,
        **(bar_context(run, "setup") if run.jobs else {"run_name": run.display_name}),
        "data_page": True,  # the sections and the summary panel use the whole window
    }


# ---- Set-up: Browse for the thresholds file and the copy folder (#320) -------------------

BROWSE_FIELDS = {"thresholds_path": "file", "copy_to": "folder"}  # the field: what it holds
BROWSE_VERBS = ("browse", "open", "pick", "close")


def browse_start(request, run: GriddedRun, typed: str) -> Path:
    """Where Browse opens: the folder of the path in the field (or the nearest folder
    above it, for a folder still to be made), else the folder of the run's files, else
    the folder New run listed last or the home folder."""
    path = expand(typed.strip()) if typed.strip() else None
    if path is not None and path.is_absolute():
        for folder in (path, *path.parents):
            if folder.is_dir():
                return folder.resolve()
    files = str(Path(run.paths[0]).parent) if run.source == Source.PATH and run.paths else None
    return chooser_folder(request, None, files)[0]


def browse_context(
    run: GriddedRun, field: str, folder: Path, names: dict, error="", typed=None
) -> dict:
    """The folder listing (gridded/_listing.html) under the field Browse fills; ``names``
    are the variables chosen, whose thresholds a thresholds file must have (#447)."""
    pick = BROWSE_FIELDS[field]
    return {
        "browsing": field,
        "browse": listing.picking(folder, pick, inspection.in_data(names)),
        "pick": pick,
        "pick_field": field,
        "folder_value": typed if error and typed else str(folder),
        "folder_error": error,
        "listing_url": reverse("gridded:setup", args=[run.pk]),
        "browse_action": f"browse:{field}:",
        "listing_target": f"#browse-{field}",
        "listing_swap": "innerHTML",
    }


def setup_browse(request, run: GriddedRun, action: str):
    """The set-up form posted by Browse or by its listing (locally): ``browse:<field>``
    opens the listing under the field, ``browse:<field>:<folder>`` and ``open:<field>``
    (the folder typed) move it, ``pick:<field>:<path>`` puts a path in the field and
    ``close`` shuts the listing. htmx gets the listing alone (js/gridded.js fills the
    field in place); without JavaScript the page is drawn again from the form posted,
    with the summary panel checking it but no errors under the fields, as with htmx
    before Start."""
    verb, _sep, rest = action.partition(":")
    field, _sep, target = rest.partition(":")
    if settings.IS_HOSTED or (verb != "close" and field not in BROWSE_FIELDS):
        return HttpResponseBadRequest()
    data = request.POST.copy()
    browse = {}
    if verb == "pick":
        data[field] = target
        if field == "thresholds_path":
            data["thresholds_source"] = "file"
    elif verb in ("browse", "open"):
        typed, error = None, ""
        if verb == "open":
            typed = data.get("folder", "").strip()
            folder, error = chooser_folder(request, typed, data.get("current"))
        elif target:
            folder, error = chooser_folder(request, target, data.get("current"))
        else:
            folder = browse_start(request, run, data.get(field, ""))
        browse = browse_context(run, field, folder, _names_from(data), error, typed)
        if request.headers.get("HX-Request"):
            return render(request, "gridded/_listing.html", browse)
    form = setup_form(run, data)
    form.is_valid()
    context = setup_context(request, run, form)
    form._errors = ErrorDict()  # the panel has listed them; the fields stay quiet
    return render(request, "gridded/setup.html", {**context, **browse})


@never_cache
@gridded_enabled
@require_http_methods(["GET", "HEAD", "POST"])
@human_required
def setup(request, run_id):
    run = get_run(request, run_id)
    if request.method != "POST":
        return render(request, "gridded/setup.html", setup_context(request, run, setup_form(run)))
    action = request.POST.get("action", "start")
    if action == "default":  # Enter in a field: opens the folder typed while browsing
        browsing = request.POST.get("browsing")
        action = f"open:{browsing}" if browsing in BROWSE_FIELDS else "start"
    if action.partition(":")[0] in BROWSE_VERBS:
        return setup_browse(request, run, action)
    form = setup_form(run, request.POST, request.FILES)
    valid = form.is_valid()
    names = _names_from(request.POST)
    _infos, problems, _summary = run_summary(run, names)
    for role, message in problems.items():
        if role in form.fields and not form.errors.get(role):
            form.add_error(role, message)
    if not valid or problems:
        save_thresholds_upload(run, form)
        return render(request, "gridded/setup.html", setup_context(request, run, form))
    data = form.cleaned_data
    save_thresholds_upload(run, form)
    try:
        checked = inspection.preflight(run.paths, names, int(data["max_values"] * 1e6))
    except (ValueError, NotImplementedError, OSError) as exc:
        message = _("The files cannot be read together: %(error)s") % {"error": exc}
        return render(request, "gridded/setup.html", setup_context(request, run, form, message))
    if run.job_active:
        return redirect(run)
    options = {**options_json(run, data, checked), **_kept(run.options)}
    if runs.all_done(run):
        # Starting a finished run again (#293): the results stay until the new ones are
        # ready (GriddedRun.settle), so the new jobs and settings wait beside them.
        queue_jobs(request, run, options, names, pending=True)
        return redirect("gridded:setup", run.pk)
    run.names, run.options = names, options
    queue_jobs(request, run, options, names)
    return redirect(run)


def _kept(options: dict) -> dict:
    """What the run worked out once and keeps across a new start: the inputs' checksums
    (the cells with data belong to the old results, so they go)."""
    return {k: options[k] for k in ("checksums",) if k in options}


def save_thresholds_upload(run: GriddedRun, form: SetupForm) -> None:
    """Hosted mode: keep an uploaded thresholds file, so it survives a form error."""
    uploaded = form.files.get("thresholds_upload") if form.files else None
    if not uploaded:
        return
    run.thresholds_dir.mkdir(parents=True, exist_ok=True)
    for old in run.thresholds_dir.iterdir():
        old.unlink()
    name = SAFE_NAME.sub("_", Path(uploaded.name).name).lstrip(".") or "thresholds.nc"
    with (run.thresholds_dir / name).open("wb") as out:
        for chunk in uploaded.chunks():
            out.write(chunk)
    run.options = {**run.options, "thresholds_uploaded": name}
    form.thresholds_uploaded = name
    run.save(update_fields=["options"])


def options_json(run: GriddedRun, data: dict, checked: dict) -> dict:
    out = {k: v for k, v in data.items() if k != "thresholds_upload"}
    out["indices"] = list(data.get("indices") or [])
    if out.get("task") == "indices" and out.get("thresholds_source") == "file":
        if settings.IS_HOSTED:
            out["thresholds_file"] = str(run.thresholds_dir / run.options["thresholds_uploaded"])
            out["thresholds_uploaded"] = run.options["thresholds_uploaded"]
        else:
            out["thresholds_file"] = data["thresholds_path"]
    out["checked"] = checked
    return out


# Job parameters that change how a job computes, not what it writes: a finished job whose
# other parameters are those of a new start is kept rather than run again (#294).
COMPUTING_PARAMS = {"workers", "max_values", "rechunk", "tmp_dir"}


def _same_job(job, kind: str, params: dict) -> bool:
    if job is None or job.kind != kind or job.status != Status.SUCCEEDED:
        return False

    def what(values: dict) -> dict:
        return {k: v for k, v in (values or {}).items() if k not in COMPUTING_PARAMS}

    return what(job.params) == what(params)


def _kept_job(candidates, kind: str, params: dict):
    """A finished job of ``kind`` among ``candidates`` with the same parameters."""
    return next((j for j in candidates if _same_job(j, kind, params)), None)


def queue_jobs(request, run: GriddedRun, options: dict, names: dict, pending: bool = False) -> None:
    """The thresholds job, the indices job, or both (thresholds first: the worker runs
    the oldest queued job first). Both read the input files in place. ``pending``: a new
    start of a finished run, whose jobs and settings wait beside the results shown until
    they have finished (#293). A job of the last start that finished, with the same
    parameters but for the computing ones, is kept instead of queued again, so starting
    again after a failure resumes at the stage that failed (#294)."""
    o = options
    common = {
        "input_files": run.paths,
        "names": names,
        "base_start": o["base_start"],
        "base_end": o["base_end"],
        "institution": o["institution"],
        "institution_id": o["institution_id"],
        "workers": o.get("workers") or 1,
        "max_values": int(o["max_values"] * 1e6),
        "rechunk": o.get("rechunk", "auto"),
        "tmp_dir": o.get("tmp_dir") or "",
        "copy_to": o.get("copy_to") or "",
    }
    label = str(run)
    task = o["task"]
    thresholds_job = indices_job = None
    candidates = run.next_jobs + run.jobs if pending else run.jobs
    with transaction.atomic():
        if task in ("thresholds", "both"):
            name = o.get("thresholds_name") or default_thresholds_name(
                run.files, o["base_start"], o["base_end"]
            )
            params = {**common, "out_file": name}
            thresholds_job = _kept_job(candidates, "gridded-thresholds", params) or create_job(
                request,
                "gridded-thresholds",
                params,
                title=_("Gridded thresholds: %(files)s") % {"files": label},
            )
        if task in ("indices", "both"):
            chosen = o.get("indices") or []
            offered = inspection.in_data(names)
            params = {
                **common,
                "template": o.get("template") or "",
                "indices": None if set(chosen) >= set(all_indices(offered)) else chosen,
                "thresholds_file": o.get("thresholds_file") or None,
                "params": {k: o[k] for k in SetupForm.PARAMS},
            }
            indices_job = _kept_job(candidates, "gridded-indices", params) or create_job(
                request,
                "gridded-indices",
                params,
                title=_("Gridded indices: %(files)s") % {"files": label},
            )
        if pending:
            kept = {j.pk for j in (thresholds_job, indices_job) if j is not None}
            current = {j.pk for j in run.jobs}
            for job in run.next_jobs:  # an earlier new start that failed or was cancelled
                if job.is_finished and job.pk not in kept | current:
                    job.delete()
            run.next_thresholds_job, run.next_indices_job = thresholds_job, indices_job
            run.next_settings = {"options": options, "names": names}
        else:
            run.thresholds_job, run.indices_job = thresholds_job, indices_job
            run.next_thresholds_job = run.next_indices_job = None
            run.next_settings = {}
        run.touch()
        run.save()


@gridded_enabled
@require_POST
def checks(request, run_id):
    """htmx: the summary panel as the set-up form changes (#293), with the parts of the
    form that follow it swapped out of band (the variables' units and checks, the
    Together line, the base period's timeline and coverage, the indices' count, the file
    names and the Computing line)."""
    run = get_run(request, run_id)
    if not request.headers.get("HX-Request"):
        return HttpResponseBadRequest()
    form = setup_form(run, request.POST)
    form.is_valid()
    return render(
        request, "gridded/_summary.html", {**setup_context(request, run, form), "oob": True}
    )


@never_cache
@gridded_enabled
@require_safe
def file_header(request, run_id, number):
    """A file's header as ``ncdump -h`` prints it (#293, the Files table's Header): a page
    of its own, or the text alone (``?format=text``) for the dialog that opens it."""
    run = get_run(request, run_id)
    infos = run.file_infos()
    if not 0 <= number < len(infos) or not infos[number].ok:
        raise Http404
    info = infos[number]
    try:
        text = setup_page.header_text(info.path)
    except OSError as exc:
        raise Http404 from exc
    if request.GET.get("format") == "text":
        return HttpResponse(text, content_type="text/plain; charset=utf-8")
    context = {
        "run": run,
        "run_name": run.display_name,
        "info": info,
        "header": text,
        "setup_url": reverse("gridded:setup", args=[run.pk]),
    }
    return render(request, "gridded/header.html", context)


@gridded_enabled
@require_http_methods(["GET", "HEAD", "POST"])
def delete(request, run_id):
    """Forget this run: GET asks first, POST deletes the run, its results and its uploaded
    files (never a file read in place)."""
    run = get_run(request, run_id)
    if request.method != "POST":
        return render(request, "gridded/delete.html", {"run": run, "run_name": run.display_name})
    run.delete_files()
    run.delete()
    messages.success(
        request,
        _("The gridded run was deleted.")
        if run.source == Source.PATH
        else _("The gridded run and its uploaded files were deleted."),
    )
    return redirect("gridded:start")


@never_cache
@gridded_enabled
@require_http_methods(["GET", "HEAD", "POST"])
def rename(request, run_id):
    """Rename the run: a name of its own, or empty for the one made from its files."""
    run = get_run(request, run_id)
    form = RenameForm(request.POST or None, initial={"name": run.display_name})
    if request.method == "POST" and form.is_valid():
        name = form.cleaned_data["name"].strip()
        run.name = "" if name == runs.default_name(run) else name
        run.touch()
        run.save(update_fields=["name", "updated_at"])
        messages.success(request, _("The run is now called %(name)s.") % {"name": run.display_name})
        return redirect(run)
    context = {**bar_context(run, "rename", heading=False), "form": form}
    return render(request, "gridded/rename.html", context)


# ---- The run's context bar -------------------------------------------------------------------


def bar_context(run: GriddedRun, current: str, heading: bool = True) -> dict:
    """The run's context bar (gridded/_run_bar.html; the GridFiles board): "Gridded / run",
    the name, the provenance line with Rename and Forget this run, the actions, then the
    tabs Map, Files and Set-up."""
    tabs = [
        ("map", _("Map"), reverse("gridded:run", args=[run.pk])),
        ("files", _("Files"), reverse("gridded:files", args=[run.pk])),
        ("setup", _("Set-up"), reverse("gridded:setup", args=[run.pk])),
    ]
    state = runs.state(run)
    done = runs.all_done(run)
    return {
        "run": run,
        "run_name": run.display_name,
        "run_heading": heading,
        "run_breadcrumb": [
            {"label": _("Gridded"), "url": reverse("gridded:start")},
            {"label": _("run")},
        ],
        "run_provenance": runs.provenance(run),
        "run_tabs": [
            {"key": key, "label": label, "url": url, "current": key == current}
            for key, label, url in tabs
        ],
        "run_state": state,
        "run_done": done,
        "run_size": runs.total_size(run) if done else 0,
        "data_page": True,  # base.html: the page uses the whole window
    }


# ---- Map: the stages, then the results ---------------------------------------------------


def map_context(request, run: GriddedRun) -> dict:
    """The Map tab's rail, map and cell pane (gridded.map_page), once the indices job has
    finished; {} before, or when it wrote no index file."""
    job = run.indices_job
    if job is None or job.status != Status.SUCCEEDED:
        return {}
    try:
        return map_page.context(request, run, job)
    except (OSError, ValueError, KeyError, IndexError):
        return {"map_error": _("This file could not be read.")}


# The parts of the Map tab a script asks for (js/gridded-map.js, X-Climpact-Part): the
# rail, map and pane, or the pane alone.
MAP_PARTS = {"map": "gridded/_map.html", "pane": "gridded/_cell_pane.html"}


def stages_context(request, run: GriddedRun) -> dict:
    """The status line and the stages (gridded/_stages.html, #294), or {} when the run has
    finished and no new start waits."""
    progress = stages.view(run, hidden=request.GET.get("hidden") == "true")
    return {"progress": progress} if progress is not None else {}


@never_cache
@gridded_enabled
@require_safe
def run_page(request, run_id):
    """The run's Map tab: the status line and the stages while it calculates, or after it
    failed or was cancelled (#294), then the index rail, the map and the cell pane (#295),
    below the stages of a new start (#293). A run not started yet opens its set-up."""
    run = get_run(request, run_id)
    if not run.jobs:
        return redirect("gridded:setup", run_id=run.pk)
    part = MAP_PARTS.get(request.headers.get("X-Climpact-Part", ""))
    if part:
        context = map_context(request, run)
        if not context or "map_error" in context:
            raise Http404
        context["run"] = run
        response = render(request, part, context)
    else:
        context = stages_context(request, run)
        context.update(map_context(request, run))
        context.update(bar_context(run, "map"))
        response = render(request, "gridded/run.html", context)
    patch_vary_headers(response, ["X-Climpact-Part"])
    return response


@gridded_enabled
@require_safe
def results(request, run_id):
    """The results page's old address: the run, with the explorer's query string."""
    run = get_run(request, run_id)
    query = request.META.get("QUERY_STRING", "")
    return redirect(run.get_absolute_url() + (f"?{query}" if query else ""), permanent=True)


@never_cache
@gridded_enabled
@require_safe
def progress(request, run_id):
    """htmx: the status line and the stages, polled while the run calculates (#294). Once
    it stops, the run's bar is updated out of band (its provenance line and actions); once
    it has finished, the map (an empty one the map's script fills) or the thresholds file's
    note takes the stages' place, with no reload, and a new start's map replaces the one
    shown."""
    run = get_run(request, run_id)
    if not run.jobs:
        raise Http404
    if any(j.status == Status.RUNNING for j in run.jobs + run.next_jobs):
        from climpact_web.jobs.worker import reap_stale

        if reap_stale():
            run = get_run(request, run_id)
    context = {"run": run, **stages_context(request, run)}
    progress_ = context.get("progress")
    if progress_ is None or not progress_.active:
        context.update(bar_context(run, "map"))
        context["bar_update"] = request.GET.get("was_active") == "1"
    if progress_ is None:
        job = run.indices_job
        context["has_map"] = job is not None and job.status == Status.SUCCEEDED
        context["replace_map"] = request.GET.get("again", "")
        return render(request, "gridded/_run_finished.html", context)
    return render(request, "gridded/_stages.html", context)


@gridded_enabled
@require_POST
def cancel(request, run_id):
    """Cancel the run's calculation (#294): every job of it still queued or running, or
    of the new start that is (#293). A queued job is cancelled at once, a running one at
    its next step."""
    run = get_run(request, run_id)
    for job in run.next_jobs if run.restarting else run.jobs:
        if job.can_cancel:
            job.request_cancel()
    return redirect(run)


def _csv_response(rows: list[list], filename: str) -> HttpResponse:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerows(rows)
    response = HttpResponse(buffer.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def _map_state(request, run: GriddedRun):
    """The Map tab's state for a download or image, with the file's path; 404 without."""
    job = run.indices_job
    if job is None or job.status != Status.SUCCEEDED:
        raise Http404
    try:
        state = map_page.resolve(request, job, map_page.base_period(run))
    except (OSError, ValueError, KeyError, IndexError) as e:
        raise Http404 from e
    if state is None:
        raise Http404
    return state, job.output_dir / state.file.path


def _when_name(state) -> str:
    """A download's name after its variable: the time step (``2019``, ``2019-12``), or the
    view's years (``base_mean_1971-2000``, ``anomaly_2019``, ``trend_1961-2020``; with the
    month first for a monthly file's, ``05_trend_1961-2020``)."""
    layer = state.layer
    when = layer.times[state.t] if layer.times else ""
    trends = state.trends
    if state.view == "base" and trends is not None and trends.base:
        when = f"base_mean_{trends.base[0]}-{trends.base[1]}"
        if trends.month is not None:  # a monthly file's month, as the series' names
            when = f"{trends.month:02d}_{when}"
    elif state.view == "anomaly":
        when = f"anomaly_{when}"
    elif state.view == "trend" and trends is not None and trends.period:
        when = f"trend_{trends.period[0]}-{trends.period[1]}"
        if trends.month is not None:
            when = f"{trends.month:02d}_{when}"
    suffix = f"_{layer.scales[state.scale]}months" if layer.scales else ""
    return f"{when}{suffix}"


def _etag(path: Path, request) -> str:
    """An image's or data's version: its file's (and the trends file's, #296) and its
    query string's."""
    from climpact_web.gridded.map_views import TRENDS_FILE

    query = zlib.crc32(request.GET.urlencode().encode())
    trends = path.parent / TRENDS_FILE
    mtime = path.stat().st_mtime_ns ^ (trends.stat().st_mtime_ns if trends.is_file() else 0)
    return f'"{mtime:x}-{query:x}"'


def _cached(response: HttpResponse, path: Path, request) -> HttpResponse:
    """An image or data that changes only with its file: kept by the browser, private."""
    response["Cache-Control"] = "private, max-age=86400"
    response["ETag"] = _etag(path, request)
    return response


@gridded_enabled
@require_safe
def map_png(request, run_id):
    """The map's field (of the view, #296) as a PNG with one pixel per cell, in the
    ``theme``'s colours (the page shows the one of its theme); on Trend each cell several
    pixels a side, with a dot where its 95% interval excludes zero. With ``download``,
    the map drawn for a report."""
    from climpact_web.core import tokens
    from climpact_web.gridded import map_image, map_views

    run = get_run(request, run_id)
    state, path = _map_state(request, run)
    layer, entry = state.layer, state.entry
    theme = "dark" if request.GET.get("theme") == "dark" else "light"
    if request.GET.get("download"):
        theme = "light"
    shown = map_page.view_field(state, path)
    edges = shown.edges
    f = maps.frame(layer)
    bins = maps.classify(maps.display_order(shown.values, f), edges or [0.0, 1.0])
    colours = key = shown.colours(theme)
    t = tokens.theme_tokens()[theme]
    if shown.significant is not None:
        bins, colours = map_views.with_dots(
            bins, maps.display_order(shown.significant, f), colours, t["color-text"],
            t["color-surface"], f.cell_w,
        )  # fmt: skip
    if request.GET.get("download"):
        units = maps.units_of(layer.units)
        units = map_page.per_decade_units(units) if state.view == "trend" else (
            numbers.unit_label(units))  # fmt: skip
        what = {
            "base": _("base mean"), "anomaly": _("anomaly"), "trend": _("trend"),
        }.get(state.view, "")  # fmt: skip
        when = map_page.time_label(layer, state.t)
        if state.view == "base" and state.trends.base:
            when = "{}–{}".format(*state.trends.base)
            if state.trends.month is not None:
                when = f"{map_page.month_name(state.trends.month)} {when}"
        elif state.view == "trend" and state.trends.period:
            when = "{}–{}".format(*state.trends.period)
            if state.trends.month is not None:
                when = f"{map_page.month_name(state.trends.month)} {when}"
        title = f"{entry.code} {entry.name}, " + " ".join(filter(None, [what, when])) + (
            f" ({units})" if units else "")  # fmt: skip
        legend = run.display_name
        if shown.significant is not None:
            legend += " · " + _("Dot: the 95% interval excludes zero")
        image = map_image.figure_png(
            bins, colours, maps.legend_ticks(edges) if edges else [], f, title, legend,
            _("No value"), t["color-surface-sunken"], t["color-text"], key=key,
        )  # fmt: skip
        response = HttpResponse(image, content_type="image/png")
        name = SAFE_NAME.sub("_", f"{layer.variable}_{_when_name(state)}.png")
        response["Content-Disposition"] = f'attachment; filename="{name}"'
        return response
    if request.headers.get("If-None-Match") == _etag(path, request):
        return HttpResponse(status=304)
    image = map_image.raster_png(bins, colours)
    return _cached(HttpResponse(image, content_type="image/png"), path, request)


@gzip_page
@gridded_enabled
@require_safe
def map_values(request, run_id):
    """The map's values (of the view, #296) for the read-out under the pointer
    (js/gridded-map.js): float32, little-endian, row by row in the map's order (north
    first, west first), NaN where a cell has no value. On Trend a second grid follows:
    1 where the cell's 95% interval excludes zero, 0 where it does not."""
    import numpy as np

    run = get_run(request, run_id)
    state, path = _map_state(request, run)
    f = maps.frame(state.layer)
    shown = map_page.view_field(state, path)
    if request.headers.get("If-None-Match") == _etag(path, request):
        return HttpResponse(status=304)
    grids = [maps.display_order(shown.values, f)]
    if shown.significant is not None:
        grids.append(maps.display_order(shown.significant, f))
    data = b"".join(np.ascontiguousarray(g, dtype="<f4").tobytes() for g in grids)
    return _cached(HttpResponse(data, content_type="application/octet-stream"), path, request)


@gridded_enabled
@require_safe
def map_csv(request, run_id):
    """The map's values as CSV: latitude, longitude and the value of every cell in the
    view (#296): the year's value, the base mean, the anomaly, or the slope per decade
    with its 95% interval."""
    run = get_run(request, run_id)
    state, path = _map_state(request, run)
    layer = state.layer
    var = layer.variable
    shown = map_page.view_field(state, path)
    if state.view == "trend":
        trends = state.trends
        columns = [(f"{var}_slope", trends.slope), (f"{var}_lower", trends.lower),
                   (f"{var}_upper", trends.upper)]  # fmt: skip
    else:
        name = {"base": f"{var}_base_mean", "anomaly": f"{var}_anomaly"}.get(state.view, var)
        columns = [(name, shown.values)]
    rows = [["latitude", "longitude", *(name for name, _values in columns)]]
    for y, lat in enumerate(layer.lat):
        for x, lon in enumerate(layer.lon):
            rows.append([lat, lon, *(maps.format_value(float(v[y, x]), 6) for _name, v in columns)])
    name = f"{layer.variable}_{_when_name(state)}.csv"
    return _csv_response(rows, SAFE_NAME.sub("_", name))


@gridded_enabled
@require_safe
def series_csv(request, run_id):
    """The cell pane's series as CSV: by year (of the chosen month for a monthly file); or
    the mean over the grid (#296)."""
    import numpy as np

    run = get_run(request, run_id)
    state, path = _map_state(request, run)
    layer = state.layer
    if state.series == "grid":
        values = np.asarray(state.trends.grid_mean, dtype=float)
        x = state.trends.years
        rows = [["year", f"{layer.variable}_grid_mean"]]
        rows += [[int(v), maps.format_value(float(value), 6)] for v, value in zip(x, values,
                 strict=True)]  # fmt: skip
        scale = f"_{layer.scales[state.scale]}months" if layer.scales else ""
        month = f"_{state.trends.month:02d}" if state.trends.month is not None else ""
        name = f"{layer.variable}{month}{scale}_grid_mean.csv"
        return _csv_response(rows, SAFE_NAME.sub("_", name))
    values, x, step = map_page._series(path, state)
    head = "day_of_year" if step == "day" else "year"
    rows = [[head, layer.variable]]
    rows += [
        [int(v), maps.format_value(float(value), 6)] for v, value in zip(x, values, strict=True)
    ]
    y, xi = state.cell
    month = f"_{state.month:02d}" if state.month else ""
    scale = f"_{layer.scales[state.scale]}months" if layer.scales else ""
    name = f"{layer.variable}{month}{scale}_{layer.lat[y]}_{layer.lon[xi]}.csv"
    return _csv_response(rows, SAFE_NAME.sub("_", name))


def _zip_response(run: GriddedRun, files: list, suffix: str = "") -> FileResponse:
    """The files in one zip (stored: netCDF is compressed already), built in a temporary
    file."""
    spool = tempfile.TemporaryFile()
    with zipfile.ZipFile(spool, "w", zipfile.ZIP_STORED, allowZip64=True) as archive:
        for path, name in files:
            archive.write(path, f"climpact_gridded/{name}")
    spool.seek(0)
    institution = SAFE_NAME.sub("_", run.options.get("institution_id") or "climpact")
    return FileResponse(spool, as_attachment=True, filename=f"{institution}_gridded{suffix}.zip")


@gridded_enabled
@require_safe
def download_all(request, run_id):
    """Every file the run's jobs wrote, in one zip."""
    run = get_run(request, run_id)
    files = [(job.output_dir / f.path, f.name) for job, f in runs.output_files(run)]
    if not files:
        raise Http404
    return _zip_response(run, files)


# ---- Files: the index files and the run's record ----------------------------------------------


def files_context(request, run: GriddedRun) -> dict:
    by = request.GET.get("by")
    if by not in runs.GROUPS:
        by = "theme"
    rows = runs.file_rows(run) if runs.all_done(run) else []
    thresholds = runs.thresholds_file(run)
    copied = next((j.result.get("copied_to") for j in run.jobs if j.result.get("copied_to")), "")
    outputs = runs.output_files(run)
    trends = next((f for _job, f in outputs if f.name == "trends.nc"), None)
    return {
        "by": by,
        "groupings": runs.GROUPINGS,
        "groups": runs.file_groups(run, by, rows),
        "index_count": len(rows),
        "index_size": sum(r.file.size for r in rows),
        "file_count": len(outputs),
        "trends_file": trends,
        "thresholds_path": thresholds,
        "thresholds_size": thresholds.stat().st_size if thresholds and thresholds.exists() else 0,
        "copied_to": copied if not settings.IS_HOSTED else "",
        "thresholds_read": Path(str(run.options.get("thresholds_file") or "")).name,
        "local": not settings.IS_HOSTED,
    }


@never_cache
@gridded_enabled
@require_safe
def files(request, run_id):
    """The run's Files tab (the GridFiles board)."""
    run = get_run(request, run_id)
    if not run.jobs:
        return redirect("gridded:setup", run_id=run.pk)
    context = {**bar_context(run, "files"), **files_context(request, run)}
    return render(request, "gridded/files.html", context)


@gridded_enabled
@require_safe
def download_group(request, run_id, by, group):
    """One group of the Files tab (a theme, a variable or a frequency) in one zip."""
    run = get_run(request, run_id)
    if by not in runs.GROUPS or not runs.all_done(run):
        raise Http404
    found = next((g for g in runs.file_groups(run, by) if g.key == group), None)
    if found is None:
        raise Http404
    job = run.indices_job
    files = [(job.output_dir / r.file.path, r.file.name) for r in found.rows]
    return _zip_response(run, files, f"_{SAFE_NAME.sub('_', group)}")


FILE_LINK_SALT = "climpact_web.gridded.file"


def file_key(run: GriddedRun) -> str:
    """The key in the links for ``wget -i``: it lets a download tool without this
    browser's session fetch the run's files (and nothing else) while the run is kept."""
    return signing.dumps(str(run.pk), salt=FILE_LINK_SALT, compress=True)


def _key_allows(key: str | None, run_id) -> bool:
    if not key:
        return False
    max_age = dt.timedelta(days=settings.JOB_RETENTION_DAYS + 1)
    try:
        return signing.loads(key, salt=FILE_LINK_SALT, max_age=max_age) == str(run_id)
    except signing.BadSignature:
        return False


@gridded_enabled
@require_safe
def run_file(request, run_id, relative):
    """One file a run's job wrote: for this browser's session, or with the key of the
    run's link list (:func:`file_key`)."""
    if _key_allows(request.GET.get("k"), run_id):
        run = get_object_or_404(GriddedRun, pk=run_id)
    else:
        run = get_run(request, run_id)
    for job, f in runs.output_files(run):
        if f.path == relative:
            path = job.output_dir / f.path
            return FileResponse(path.open("rb"), as_attachment=True, filename=f.name)
    raise Http404


@gridded_enabled
@require_safe
def links(request, run_id):
    """Every file of the run as a link, one per line, for ``wget -i`` (big runs: a
    download tool can resume where a zip in the browser cannot)."""
    run = get_run(request, run_id)
    files = runs.output_files(run)
    if not files:
        raise Http404
    key = file_key(run)
    lines = [
        request.build_absolute_uri(reverse("gridded:file", args=[run.pk, f.path]))
        + "?"
        + urlencode({"k": key})
        for _job, f in files
    ]
    response = HttpResponse("\n".join(lines) + "\n", content_type="text/plain; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="climpact_gridded_links.txt"'
    return response


@gridded_enabled
@require_safe
def run_record(request, run_id):
    """``run.json``: the settings, versions and the inputs' checksums."""
    run = get_run(request, run_id)
    response = HttpResponse(runs.record_text(run), content_type="application/json")
    response["Content-Disposition"] = 'attachment; filename="run.json"'
    return response


@gridded_enabled
@require_safe
def run_log(request, run_id):
    """``climpact.log``: when each job started and finished, and why one failed."""
    run = get_run(request, run_id)
    if not run.jobs:
        raise Http404
    response = HttpResponse(runs.log_text(run), content_type="text/plain; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="climpact.log"'
    return response
