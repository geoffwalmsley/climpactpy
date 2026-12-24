"""Add stations (#233), the one way into a workspace: one file or many, reviewed in one
table (:mod:`.add_stations`), then added and checked.

- ``stations:add`` (``/add/``): starting a workspace. An empty drop zone (the drop zone
  of Get started, ``Start.dc.html``; its other parts are #242's), the file format and the
  settings every station will share; "Use the sample station" adds the Sydney sample and
  opens its Quality at once.
- ``stations:add_to`` (``/w/<id>/add/``): adding stations to a workspace.
- ``stations:add_review`` (``/w/<id>/add/<run>/``): the files dropped, reviewed
  (``AddStations.dc.html``). One form holds the drop zone, the table and the settings,
  so whatever is sent keeps what was typed: more files (``intent=files``), the sample
  (``sample``), the settings (``settings``), Cancel (``cancel``) and "Add N stations and
  check them" (``add``), the only one that adds. Enter sends the form's default button, a
  hidden "Check the table" (``check``, #318), from a cell without JavaScript or from a
  settings field: it does what Apply does, so the table is checked again with the
  settings applied. ``add_check`` checks the table as it is typed (JavaScript) and keeps
  what was typed.

The files wait in a :class:`~climpact_web.batch.models.BatchRun` of the workspace until
they are added (:mod:`.add_stations`). One station is added as a station of its own and
opens on its Quality, checked and calculated with ``station`` jobs; several become the
batch's stations (:mod:`climpact_web.batch.fill`) and the workspace's address shows them,
each with its quality checks queued beside the batch (:func:`queue_batch`). New station
(``/station/new``) and the batch's first page (``/batch/``), whose forms went with #271,
lead here.
"""

from __future__ import annotations

import re

from django.conf import settings
from django.contrib import messages
from django.core.files.base import ContentFile
from django.db import transaction
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from climpact_web.batch import check
from climpact_web.batch.fill import ADDED, JOB_METADATA, JOB_STATIONS, add_stations
from climpact_web.batch.forms import OptionsForm, cpu_count
from climpact_web.batch.models import BatchRun
from climpact_web.core.limits import Refused, check_job_quotas, disk_required, human_required
from climpact_web.jobs.forms import safe_station_name
from climpact_web.jobs.models import Job
from climpact_web.jobs.views import OWNER_KEY, create_job, owner_token, progress_context
from climpact_web.stations import add_stations as review_module
from climpact_web.stations import (
    archive_files,
    calculation,
    imports,
    imports_page,
    usage,
    workspace,
)
from climpact_web.stations.models import Source, Station, Step, Workspace
from climpact_web.stations.station_file import decode, inspect_station_bytes

FILE_FIELD = "files"
# Two lines of a station file, for the format note (Start.dc.html).
FILE_SAMPLE = "1936  1  1    0.0   24.3   15.1\n1936  1  2  -99.9   22.8   16.0"


def _owner(request) -> str:
    return request.session.get(OWNER_KEY) or "-"


def get_workspace(request, workspace_id) -> Workspace:
    return get_object_or_404(Workspace, pk=workspace_id, owner=_owner(request))


def get_staged(request, workspace_id, run_id) -> BatchRun:
    """The files waiting to be added, if they are this session's and not yet a batch."""
    owner = _owner(request)
    run = get_object_or_404(
        BatchRun, pk=run_id, workspace_id=workspace_id, owner=owner, workspace__owner=owner
    )
    if run.job_id:
        raise Http404  # added already: a batch now
    return run


def read_uploads(request) -> list[tuple[str, bytes]]:
    return [(f.name, b"".join(f.chunks())) for f in request.FILES.getlist(FILE_FIELD)]


# ---- the settings every station shares -----------------------------------------------------


def settings_rows(space: Workspace) -> list[dict]:
    """The panel "Applies to every station": the base period, the thresholds, the index
    settings and the plots, as the board lists them."""
    from climpact_web.stations.forms import QC_DEFAULTS, QCParamsForm
    from climpact_web.stations.workspace import default_settings, workspace_settings

    chosen = workspace_settings(space)
    defaults = default_settings()
    thresholds = QCParamsForm.initial_for(space.qc_params)
    changed_qc = sum(1 for k in QC_DEFAULTS if thresholds.get(k) != QC_DEFAULTS[k])
    changed_params = sum(1 for k, v in chosen["params"].items() if v != defaults["params"].get(k))

    def changed(count: int, default: str) -> str:
        if not count:
            return default
        return ngettext("%(count)d changed", "%(count)d changed", count) % {"count": count}

    return [
        {
            "label": _("Base period"),
            "value": f"{space.base_start}–{space.base_end}",
            "mono": True,
        },
        {"label": _("Quality thresholds"), "value": changed(changed_qc, _("Defaults"))},
        {"label": _("Index settings"), "value": changed(changed_params, _("ET-SCI defaults"))},
        {
            "label": _("Plots and PDF reports"),
            "value": _("On") if chosen["plots"] else _("Off"),
        },
    ]


def settings_form(space: Workspace, run: BatchRun | None, data=None) -> OptionsForm:
    from climpact_web.stations.workspace import workspace_settings

    initial = {
        "base_start": space.base_start,
        "base_end": space.base_end,
        "plots": workspace_settings(space)["plots"],
        "workers": run.workers if run is not None else default_workers(2),
    }
    form = OptionsForm(data, initial=initial) if data is not None else OptionsForm(initial=initial)
    for field in form.fields.values():
        field.widget.attrs["form"] = "add-form"  # the panel's fields, outside the form
    return form


def default_workers(stations: int) -> int:
    if settings.IS_HOSTED:
        return 1
    return max(1, min(4, cpu_count() - 1, stations))


def settings_editable(space: Workspace) -> bool:
    """The settings change here only before anything is calculated: while the workspace
    has no station. Afterwards a change recalculates every station, from a station's
    Inputs (the workspace's own settings sheet is #234's)."""
    return not space.stations.exists()


def apply_settings(space: Workspace, run: BatchRun | None, form: OptionsForm) -> bool:
    """Keep the settings of a workspace with no station yet. Returns whether they
    changed."""
    from climpact_web.stations.workspace import default_settings, workspace_settings

    data = form.cleaned_data
    chosen = workspace_settings(space)
    before = (space.base_start, space.base_end, chosen["plots"])
    chosen["plots"] = chosen["report"] = bool(data["plots"])
    space.base_start, space.base_end = data["base_start"], data["base_end"]
    space.index_settings = {} if chosen == default_settings() else chosen
    space.touch()
    space.save()
    if run is not None and data.get("workers"):
        run.workers = data["workers"]
        run.save()
    return before != (space.base_start, space.base_end, chosen["plots"])


# ---- the pages ------------------------------------------------------------------------------


def page_context(request, space: Workspace | None, run: BatchRun | None, **extra) -> dict:
    review = review_module.review(run.report, space) if run is not None else None
    fetching = archive_files.fetching(run) if run is not None else None
    editable = space is None or settings_editable(space)
    existing = space is not None and space.stations.exists()
    context = {
        "data_page": run is not None or space is not None,  # the review uses the width
        "space": space if existing else None,
        "run": run,
        "review": review,
        "rows": review.rows if review else [],
        "ready_count": len(review.addable) if review else 0,
        "button_label": review_module.button_label(len(review.addable) if review else 0),
        "summary": review.summary() if review else "",
        "settings_rows": settings_rows(space or Workspace()),
        "settings_form": settings_form(space or Workspace(), run) if editable else None,
        "settings_editable": editable,
        "max_upload_mb": settings.MAX_UPLOAD_MB,
        "accept": check_accept(),
        "sample_file": review_module.SAMPLE_FILE,
        "file_sample": FILE_SAMPLE,
        "action": review_url(run) if run is not None else add_url(space if existing else None),
        "how_read": imports_page.describe(run) if run is not None else [],
        "columns_url": reverse("stations:columns_start", args=[run.workspace_id, run.pk])
        if run is not None and review.waiting
        else "",
        "waiting": waiting_text(run) if run is not None and review.waiting else ("", ""),
        "find_url": find_url(space, run),
        "fetching": progress_context(request, fetching) if fetching else None,
        "fetching_title": archive_files.progress_title(fetching) if fetching else "",
        "fetched_line": archive_files.fetched_line(run.report.get("files") or {}) if run else "",
        "labels": {
            "one": review_module.button_label(1),
            "many": review_module.button_label(2).replace("2", "{n}"),
            "none": review_module.button_label(0),
        },
    }
    context.update(extra)
    return context


def check_accept() -> str:
    return f"{imports.ACCEPT},.zip,application/zip"


def waiting_text(run: BatchRun) -> tuple[str, str]:
    """ "4 files need their columns." and what that is."""
    layouts = [len(one["files"]) for _key, one in imports.waiting(run.report)]
    total = sum(layouts)
    lead = ngettext(
        "%(count)d file needs its columns.", "%(count)d files need their columns.", total
    ) % {"count": total}
    rest = ngettext(
        "It is not in Climpact's own format, so say which column is which.",
        "They are not in Climpact's own format, so say which column is which.",
        total,
    )
    same = max(layouts)
    if 1 < same < total:
        rest += " " + _("%(count)d of them have the same columns.") % {"count": same}
    elif same == total > 1:
        rest += " " + _("You say it once for all of them.")
    return lead, rest


def add_url(space: Workspace | None) -> str:
    if space is None:
        return reverse("stations:add")
    return reverse("stations:add_to", args=[space.pk])


def find_url(space: Workspace | None, run: BatchRun | None) -> str:
    """Find a station (#399), whose stations join these files."""
    if run is not None:
        return reverse("stations:find_run", args=[run.workspace_id, run.pk])
    if space is not None:
        return reverse("stations:find_to", args=[space.pk])
    return reverse("stations:find")


def review_url(run: BatchRun) -> str:
    return reverse("stations:add_review", args=[run.workspace_id, run.pk])


def stage(request, space: Workspace | None, uploads, sample: bool = False) -> BatchRun:
    """A new set of files waiting to be added to ``space`` (a new workspace when None)."""
    with transaction.atomic():
        if space is None:
            space = Workspace.objects.create(owner=owner_token(request))
        run = BatchRun(workspace=space, owner=owner_token(request))
        run.workers = default_workers(2)
        run.save()
    take(run, uploads, sample=sample)
    return run


def take(run: BatchRun, uploads, sample: bool = False) -> None:
    """Add uploaded files (or the sample) to those waiting, read once."""
    if sample:
        from climpact_web.stations.views import sample_bytes

        uploads = [(review_module.SAMPLE_FILE, sample_bytes())]
    report, files, metadata, others = review_module.read_files(run.report, uploads)
    if sample:
        report["sample"] = True
    if metadata is not None:
        run.metadata_name = metadata[0][:255]
        run.save_metadata(metadata[1])
    run.report = report
    # A file that was in another format and is not any more, or the other way round.
    imports.replaced(run, [*files, *others])
    run.save_files(files)
    refused = imports.take(run, others)
    run.report = review_module.refuse(run.report, refused, others)
    run.save_files({name: others[name] for name in refused})
    run.touch()
    run.save()
    usage.not_read(review_module.unread_kinds(run.report, [*files, *refused]))


def after_files(run: BatchRun) -> str:
    """Where to go once files came: the columns of those in another format (#396), or the
    review table."""
    if imports.waiting(run.report):
        return reverse("stations:columns_start", args=[run.workspace_id, run.pk])
    return review_url(run)


@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
@human_required
def start(request):
    """``/add/``: start a workspace with files."""
    if request.method == "POST":
        uploads = read_uploads(request)
        if uploads:
            run = stage(request, None, uploads)
            return redirect(after_files(run))
        context = start_context(request, upload_error=_("Choose the station files."))
        return render(request, "stations/add.html", context, status=400)
    return render(request, "stations/add.html", start_context(request))


# Get started's "Or continue a workspace": the workspaces changed last (the Start board).
RECENT = 3


def start_context(request, **extra) -> dict:
    """``/add/`` before any file: Get started, with the workspaces changed last for a
    returning visitor."""
    from climpact_web.stations import workspace_list

    context = page_context(request, None, None, **extra)
    context["recent"] = workspace_list.entries(_owner(request), limit=RECENT)
    return context


@require_http_methods(["GET", "HEAD", "POST"])
@disk_required
def sample(request):
    """ "Use the sample station" on an empty Add stations: the Sydney sample with its
    details, added to a new workspace and checked at once; its Quality opens. The landing
    page's "See an example" (``show=indices``, #242) opens its Indices instead: the run
    is the user's at once, as "Go to indices" would make it, and the Indices show its
    progress until it has finished."""
    if request.method != "POST":
        return redirect("stations:add")
    from climpact_web.stations.views import SAMPLE_NAME as FILE
    from climpact_web.stations.views import sample_bytes

    inspection = inspect_station_bytes(sample_bytes())
    lat, lon = review_module.SAMPLE_COORDINATES
    with transaction.atomic():
        station = Station(
            owner=owner_token(request),
            source=Source.SAMPLE,
            station_name=review_module.SAMPLE_NAME,
            latitude=lat,
            longitude=lon,
        )
        _keep_file(station, inspection, FILE)
        station.advance_to(Step.QC)
        station.save()
        calculation.bring_up_to_date(request, station)
        if request.POST.get("show") == "indices":
            try:
                calculation.commit(request, station)
            except Refused:
                pass  # the Indices then offer to calculate it
            station.advance_to(Step.RESULTS)
            station.touch()
            station.save()
            return redirect(station.url("results"))
    return redirect(station.url("qc"))


@require_http_methods(["GET", "HEAD", "POST"])
@disk_required
def sample_batch(request):
    """The sample batch (the help's "Use the sample batch"): Climpact for R's, two copies of
    the Sydney file and their metadata file, waiting on Add stations to be reviewed."""
    if request.method != "POST":
        return redirect("stations:add")
    from climpact_web.batch.views import SAMPLE_METADATA, sample_files, sample_metadata

    uploads = [(SAMPLE_METADATA, sample_metadata()), *sample_files().items()]
    run = stage(request, None, uploads)
    return redirect(review_url(run))


@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
@human_required
def add_to(request, workspace_id):
    """``/w/<id>/add/``: add stations to a workspace."""
    space = get_workspace(request, workspace_id)
    if request.method == "POST":
        sample = request.POST.get("intent") == "sample"
        uploads = read_uploads(request)
        if uploads or sample:
            run = stage(request, space, uploads, sample=sample)
            return redirect(after_files(run))
        context = page_context(request, space, None, upload_error=_("Choose the station files."))
        return render(request, "stations/add.html", context, status=400)
    return render(request, "stations/add.html", page_context(request, space, None))


def typed(request, run: BatchRun) -> dict:
    """What was typed in the table, by file (``file-<i>``, ``name-<i>``, ``lat-<i>``,
    ``lon-<i>``), kept in the report: the review starts from it next time."""
    edits = dict(run.report.get("edits") or {})
    files = run.report.get("files") or {}
    for key, value in request.POST.items():
        match = re.fullmatch(r"file-(\d+)", key)
        if not match or value not in files:
            continue
        i = match[1]
        entry = dict(edits.get(value) or {})
        for field, name in (("name", "name"), ("latitude", "lat"), ("longitude", "lon")):
            if f"{name}-{i}" in request.POST:
                entry[field] = request.POST[f"{name}-{i}"].strip()[:100]
        edits[value] = entry
    return edits


def keep_typed(request, run: BatchRun) -> None:
    with transaction.atomic():
        # Records from NOAA can come in while the table is typed in (archive_files.take).
        run.report = BatchRun.objects.select_for_update().get(pk=run.pk).report
        run.report = {**run.report, "edits": typed(request, run)}
        run.touch()
        run.save()


@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
@human_required
def review_page(request, workspace_id, run_id):
    """The review table, and what its form sends."""
    run = get_staged(request, workspace_id, run_id)
    space = run.workspace
    if request.method != "POST":
        archive_files.take(run)
        context = page_context(request, space, run)
        if request.headers.get("HX-Target") == "add-fetching" and not context["fetching"]:
            response = HttpResponse()  # the records have come: show them in the table
            response["HX-Refresh"] = "true"
            return response
        return render(request, "stations/add.html", context)
    intent = request.POST.get("intent", "")
    if intent == "cancel":
        return cancel(request, run)
    if intent == "corrected":  # from the columns page (#396)
        from climpact_web.stations.views_import import corrected

        return corrected(request, run)
    keep_typed(request, run)
    form = None
    if settings_editable(space) and "base_start" in request.POST:
        form = settings_form(space, run, request.POST)
        if form.is_valid():
            if apply_settings(space, run, form):
                messages.success(request, _("The settings are changed for every station."))
        elif intent not in ("files", "sample"):
            context = page_context(request, space, run, settings_form=form, settings_open=True)
            return render(request, "stations/add.html", context, status=400)
    if intent in ("files", "sample"):
        uploads = read_uploads(request)
        if uploads or intent == "sample":
            take(run, uploads, sample=intent == "sample")
            if uploads:
                return redirect(after_files(run))
        return redirect(review_url(run))
    if intent != "add":
        # Apply ("settings"), Enter ("check": a settings field, or a cell without
        # JavaScript) and anything else: back to the table, checked again. Only "Add N
        # stations and check them" adds (#318).
        return redirect(review_url(run))
    if archive_files.fetching(run):
        messages.error(request, _("Wait for the records from NOAA, then add the stations."))
        return redirect(review_url(run))
    archive_files.take(run)
    review = review_module.review(run.report, space)
    rows = review.addable
    if not rows:
        context = page_context(
            request,
            space,
            run,
            add_error=_("Nothing can be added yet. Fix the problems in the table first."),
        )
        return render(request, "stations/add.html", context, status=400)
    left = imports.carry_over(run)
    if len(rows) == 1:
        try:
            station = add_one(request, run, rows[0])
        except Refused:
            imports.carry_back(run, left)
            raise
        if left:
            return _to_left(request, left)
        if space.stations.count() == 1:
            return redirect(station.url("qc"))
        messages.success(request, _("%(name)s was added and is being checked.") % {"name": station})
        return redirect(space.get_absolute_url())
    try:
        add_many(request, run, rows)
    except Refused:
        imports.carry_back(run, left)
        raise
    if left:
        return _to_left(request, left)
    return redirect(space.get_absolute_url())


def _to_left(request, left: BatchRun):
    """The files whose columns were not set, once the others are added."""
    messages.success(
        request,
        _("The stations that were ready are added and being checked. These files are left."),
    )
    return redirect(review_url(left))


@require_POST
def add_check(request, workspace_id, run_id):
    """The table checked as it is typed (JavaScript): what was typed is kept, and each
    row's state, the line under the table and the button's label come back as JSON."""
    run = get_staged(request, workspace_id, run_id)
    keep_typed(request, run)
    review = review_module.review(run.report, run.workspace)
    return JsonResponse(
        {
            "rows": [
                {
                    "file": r.file,
                    "state": r.state,
                    "status": r.status,
                    "status_kind": r.status_kind,
                    "name_error": r.name_error,
                    "latitude_error": r.latitude_error,
                    "longitude_error": r.longitude_error,
                }
                for r in review.rows
            ],
            "count": len(review.addable),
            "button": review_module.button_label(len(review.addable)),
            "summary": review.summary(),
        }
    )


def cancel(request, run: BatchRun):
    """Cancel: the files waiting are deleted, with a workspace that holds nothing else."""
    space = run.workspace
    existing = space.stations.exists()
    if job := archive_files.fetching(run):
        job.request_cancel()
    run.delete_files()
    run.delete()
    if existing:
        return redirect(space.get_absolute_url())
    return redirect("stations:add")


# ---- adding ---------------------------------------------------------------------------------


def _keep_file(station: Station, inspection, file_name: str) -> None:
    station.file_name = file_name[:255]
    station.summary = inspection.summary
    station.warnings = inspection.warnings
    station.save_station_text(inspection.text)


def add_one(request, run: BatchRun, row) -> Station:
    """One station: a station of the workspace, checked and calculated with its own jobs
    (Quality opens), as New station did (#201). The waiting files go. The hosted limits
    are checked first, as for several stations (:func:`queue_batch`): a refusal makes no
    station and the review stays, with its files and what was typed (#351)."""
    check_job_quotas(request)  # one change for the hosted limits: refused now, nothing made
    space = run.workspace
    inspection = inspect_station_bytes((run.files_dir / row.file).read_bytes())
    sample = row.file == review_module.SAMPLE_FILE and run.report.get("sample")
    with transaction.atomic():
        station = Station(
            workspace=space,
            owner=run.owner,
            source=Source.SAMPLE if sample else Source.UPLOAD,
            station_name=row.values["station_name"],
            latitude=row.values["latitude"],
            longitude=row.values["longitude"],
        )
        if row.params:
            station.origin = {"params": row.params}  # the metadata line's own values
        for key in ("converted", "archive"):  # how its file was made (#396), or got (#399)
            if made := run.report["files"][row.file].get(key):
                station.origin = {**(station.origin or {}), key: made}
        _keep_file(station, inspection, row.file)
        station.advance_to(Step.QC)
        several = space.stations.exists()
        if several:
            # A workspace of several stations has chosen to calculate (#277): the run is
            # the user's own at once, as a batch's stations are, not speculative.
            station.advance_to(Step.INDICES)
        station.save()
    try:
        calculation.bring_up_to_date(request, station)
    except Refused:
        # Refused after all (two requests at once: the checks are a brake, not a lock).
        station.delete_files()
        station.delete()
        raise
    run.delete_files()
    run.delete()
    if several:
        calculation.commit_workspace(request, space)  # the first station, if not yet
    usage.stations_added([station])
    return station


def batch_names(rows) -> dict[str, str]:
    """Each file's name in the batch: its stem, as Climpact for R names a batch's stations
    and their folders, made safe (letters, digits and ``.()-_``, no spaces, as the metadata
    file separates its columns with them) and unique."""
    from climpact.batch import strip_file_extension

    names, taken = {}, set()
    for row in rows:
        base = safe_station_name(strip_file_extension(row.file)).replace(" ", "_")
        name, n = base, 1
        while name.casefold() in taken:
            n += 1
            name = f"{base}_{n}"
        taken.add(name.casefold())
        names[row.file] = name
    return names


def queue_batch(
    request, run: BatchRun, title: str, change: str = "", names: dict | None = None
) -> Job:
    """Queue one ``batch`` job for the stations of ``run.report["stations"]``, with the
    workspace's base period and custom index and the run's workers and plots, and add
    each to the workspace, waiting (``batch.fill.add_stations``). Add stations reports
    only stations it can run (#311). A station's file is ``station_file`` among the run's
    files and ``job_file`` (``station_file`` without one) in the job; ``names`` gives the
    stations' own names by their batch name."""
    from climpact_web.stations.workspace import workspace_settings

    space = run.workspace
    shared = workspace_settings(space)["params"]
    stations = run.report.get("stations", [])

    def job_file(station: dict) -> str:
        return station.get("job_file") or station["station_file"]

    metadata = check.metadata_text([{**s, "station_file": job_file(s)} for s in stations])
    files = {JOB_METADATA: ContentFile(metadata.encode("utf-8"))}
    for s in stations:
        # Stored as uploaded and read as text once already. Into the job as the station
        # step stores files: UTF-8 without a byte-order mark.
        text = decode((run.files_dir / s["station_file"]).read_bytes())
        files[f"{JOB_STATIONS}/{job_file(s)}"] = ContentFile(text.encode("utf-8"))
    params = {
        "metadata_file": JOB_METADATA,
        "data_dir": JOB_STATIONS,
        "base_start": space.base_start,
        "base_end": space.base_end,
        "custom": shared["custom"],
        "workers": run.workers,
        "plots": run.plots,
        "zip": True,
        "station_zips": True,
        "report": run.plots,  # each station's PDF report, with the plots (#79)
        "folder": run.folder_name,
        ADDED: True,  # the workspace's stations are added now (batch/fill.py)
    }
    for name in ("season", "trend_method"):  # there only when they are on (#408, #474)
        if shared.get(name):
            params[name] = shared[name]
    if names:
        params["names"] = names
    job = create_job(request, "batch", params, files, title=title, change=change)
    run.job = job
    run.touch()
    run.save()
    add_stations(run, job)
    return job


def add_many(request, run: BatchRun, rows) -> str:
    """Several stations: one batch job runs them (the workspace's base period, custom index
    and plots), each a station of the workspace from now on (``batch.fill``), and each
    station's quality checks are queued beside it, as one change for the hosted limits.
    Returns the change's id (opening a workspace file adds to it, ``workspace_file``)."""
    from climpact_web.stations.workspace import workspace_settings

    space = run.workspace
    chosen = workspace_settings(space)
    shared = {k: chosen["params"][k] for k in check.PARAM_FIELDS.values()}
    names = batch_names(rows)
    stations = []
    for i, row in enumerate(rows, start=1):
        summary = (run.report["files"][row.file].get("summary")) or None
        stations.append(
            {
                "name": names[row.file],
                "station_file": row.file,
                "job_file": f"{names[row.file]}.txt",
                "station_name": row.values["station_name"],
                "line": i,
                "latitude": row.values["latitude"],
                "longitude": row.values["longitude"],
                "params": {**shared, **row.params},
                "own_params": row.params,
                "warnings": row.warnings,
                "summary": summary,
                "converted": run.report["files"][row.file].get("converted"),
                "archive": run.report["files"][row.file].get("archive"),
            }
        )
    report = dict(run.report)
    report["stations"] = stations
    run.report = report
    run.plots = bool(chosen["plots"])
    change = calculation.new_change()
    title = ngettext(
        "Add stations: %(name)s (%(count)d station)",
        "Add stations: %(name)s (%(count)d stations)",
        len(stations),
    ) % {"name": space.display_name, "count": len(stations)}
    queue_batch(request, run, title, change, names={s["name"]: s["station_name"] for s in stations})
    imports.delete_originals(run)
    added = list(Station.objects.filter(workspace=space, origin__batch=str(run.pk)))
    for station in added:
        if workspace.set_up(station):
            calculation.queue_qc(request, station, change)
    calculation.commit_workspace(request, space)  # a station there before, if not yet (#277)
    usage.stations_added(added)
    return change
