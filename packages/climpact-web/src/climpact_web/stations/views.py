"""The single-station workspace (#179, #198): a station's setup page (the New station page
of #201, whose first visit Add stations replaced with #233 and #271) takes a new file and
the station details it needs, then checks and calculates at once;
Quality (#77), the quality checks, run as a ``qc`` job, their results (:mod:`.qc_review`,
:mod:`.qc_plots`) and what is in the file ("Your data", Data's summary before #198).
Indices and Files (#78, #79, #90, #176) add their pages to the same station
(``/w/<workspace>/<station>/...`` since #256; :mod:`.views_indices`,
:mod:`.views_downloads`). Each section's page shows the section tabs and the Inputs panel
(:mod:`.workspace`), whose Edit opens a side sheet, or without JavaScript a page, with that
input's form (:func:`edit_input`).

Confirming the details also queues the indices with the default settings (#178,
:mod:`.calculation`), so they are calculated while the user looks at the quality checks.
A later change to the file or the details keeps the results, shown as out of date, and
queues their replacement (``calculation.bring_up_to_date``). The base period, thresholds and
index settings are the workspace's (#254): their sheets change them for every station of
the workspace (``calculation.change_settings``), and "Undo the change" (:func:`undo`) puts
them back while the recalculation is on the way.

An analysis is visible only to the browser session that created it, like a job: any
other session gets 404.
"""

from __future__ import annotations

import csv
import gzip
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import translation
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, ngettext
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from climpact_web.core.limits import human_required
from climpact_web.jobs.forms import safe_station_name
from climpact_web.jobs.models import Status
from climpact_web.jobs.views import OWNER_KEY
from climpact_web.stations import breaks, calculation, imports, preview, usage, workspace
from climpact_web.stations.calculation import queue_qc
from climpact_web.stations.forms import (
    QC_DEFAULTS,
    BasePeriodForm,
    MetadataForm,
    QCParamsForm,
    StationForm,
    UploadForm,
)
from climpact_web.stations.forms_indices import IndexParamsForm
from climpact_web.stations.models import Source, Station, Step
from climpact_web.stations.station_file import (
    VARIABLES,
    Inspection,
    inspect_station_bytes,
    recorded,
    variable_label,
)

SAMPLE_DIR = Path(__file__).resolve().parent / "sample_data"
SAMPLE_NAME = "sydney_observatory_hill_1936-2015.txt"
# A year with more days missing than this, in any variable, has no annual index values
# (climdex.pcic's max.missing.days; climpact.missing.MAX_MISSING_DAYS["annual"], checked by
# a test: the web server does not import the core). The New station page's strip marks it.
MAX_MISSING_YEAR_DAYS = 15


def sample_bytes() -> bytes:
    return gzip.decompress((SAMPLE_DIR / f"{SAMPLE_NAME}.gz").read_bytes())


def get_analysis(request, workspace_id, slug) -> Station:
    """The station ``slug`` of the workspace ``workspace_id``, if it is this session's; 404
    otherwise, also for a station of another session's workspace."""
    owner = request.session.get(OWNER_KEY) or "-"
    station = get_object_or_404(
        Station.objects.select_related("workspace"),
        workspace_id=workspace_id,
        slug=slug,
        owner=owner,
        workspace__owner=owner,
    )
    return filled(station)


def filled(station: Station) -> Station:
    """The station, with how its batch's run went recorded once the run has finished
    (``batch.fill``), when it is opened before its workspace's overview (#234), which
    records it otherwise."""
    origin = station.origin or {}
    recorded = origin.get("run") or {}
    if recorded.get("state") != "waiting" or not origin.get("batch"):
        return station
    from climpact_web.batch.fill import fill_workspace
    from climpact_web.batch.models import BatchRun

    run = BatchRun.objects.filter(pk=origin["batch"], job_id=recorded.get("job")).first()
    if run is None or run.job.status != Status.SUCCEEDED:
        return station
    fill_workspace(run)
    station.refresh_from_db()
    return station


def get_station(request, station_id) -> Station:
    """The station of id ``station_id``, if it is this session's: for the old addresses
    (:func:`old_station_url`) and the charts' data (``/charts/station/<id>/``)."""
    owner = request.session.get(OWNER_KEY) or "-"
    return get_object_or_404(Station, pk=station_id, owner=owner)


def default_name(file_name: str) -> str:
    """The station name from the file name without its extension, as the command line
    and the R app do, keeping only the characters allowed in result file names."""
    return safe_station_name(Path(file_name).stem)


# ---- Step 1: the file --------------------------------------------------------------------


def apply_inspection(analysis: Station, inspection: Inspection, file_name: str):
    """Keep a new file in the analysis. Its checks and results are kept too, out of date
    (#179); what was still queued for the old file is cancelled."""
    analysis.file_name = file_name[:255]
    analysis.summary = inspection.summary
    analysis.warnings = inspection.warnings
    analysis.save_station_text(inspection.text)
    workspace.settle(analysis)
    analysis.touch()
    analysis.save()


def read_upload(uploaded) -> bytes:
    return b"".join(uploaded.chunks())


# ---- the New station page (#201) ----------------------------------------------------------

# The details a read file keeps when they were typed before it (MetadataForm's fields).
DETAIL_FIELDS = ("station_name", "latitude", "longitude", "base_start", "base_end")


def year_strip(summary: dict) -> dict:
    """The New station page's days-with-data strip: one bar a year, as tall as its
    emptiest variable's share of the year's days, amber when that variable misses more
    than :data:`MAX_MISSING_YEAR_DAYS` days; and its text alternative, which names those
    years."""
    # What the station does not measure is not a gap (#400).
    has = recorded(summary) or VARIABLES
    bars, gaps = [], []
    for year in summary.get("years", []):
        present = min(year[k] for k in has)
        percent = round(100 * present / year["days"]) if year["days"] else 0
        gap = year["days"] - present > MAX_MISSING_YEAR_DAYS
        if gap:
            gaps.append(year["year"])
        height = max(percent, 4)  # a year with almost nothing still shows
        bars.append({"year": year["year"], "percent": height, "y": 100 - height, "gap": gap})
    for x, bar in enumerate(bars):
        bar["x"] = 10 * x
    shown = ", ".join(str(y) for y in gaps[:10])
    if len(gaps) > 10:
        shown = _("%(years)s and %(count)d more") % {"years": shown, "count": len(gaps) - 10}
    if gaps:
        label = ngettext(
            "Days with data in each year: %(count)d of %(total)d years misses more than "
            "15 days (%(years)s).",
            "Days with data in each year: %(count)d of %(total)d years miss more than "
            "15 days (%(years)s).",
            len(gaps),
        ) % {"total": len(bars), "count": len(gaps), "years": shown}
    else:
        label = _("Days with data in each year: no year misses more than 15 days.")
    # Ten units a year, the bar eight of them: a gap of a fifth between bars.
    return {
        "bars": bars,
        "label": label,
        "gaps": len(gaps),
        "width": 10 * len(bars) - 2,
        "bar_width": 8,
    }


def setup_context(request, analysis, form, **extra) -> dict:
    """The station's setup page (the New station page, #201)."""
    summary = analysis.summary or {}
    context = {
        "analysis": analysis,
        "form": form,
        "upload_form": UploadForm(),
        "inspection": None,
        "file_name": "",
        "max_upload_mb": settings.MAX_UPLOAD_MB,
        "strip": year_strip(summary) if summary else None,
        # Back on this page after the file of a station in use stopped fitting its details.
        "returning": analysis.reached(Step.QC),
        "focus_file": False,
    }
    context.update(extra)
    return context


def keep_typed_details(analysis: Station, form: MetadataForm) -> None:
    """Keep the details typed beside a file that was only read ("Read the file", Replace),
    those that are valid on their own, so the page they come back to still has them."""
    form.is_valid()
    data = form.cleaned_data
    for name in ("station_name", "latitude", "longitude"):
        if data.get(name) not in (None, "") and not form[name].errors:
            setattr(analysis, name, data[name])
    if not (form["base_start"].errors or form["base_end"].errors) and None not in (
        data.get("base_start"),
        data.get("base_end"),
    ):
        if not shares_workspace(analysis):
            set_base_period(analysis, data["base_start"], data["base_end"])


def shares_workspace(analysis: Station) -> bool:
    """Whether the station's workspace has other stations (a batch's, #255)."""
    return analysis.workspace.stations.exclude(pk=analysis.pk).exists()


def set_base_period(analysis: Station, start: int, end: int) -> None:
    """Set the base period of the station's workspace from its first visit's details (the
    New station page), where the workspace is the station's own. In a workspace of several
    stations a change is made with ``calculation.change_settings`` instead
    (:func:`check_and_calculate`)."""
    space = analysis.workspace
    if (space.base_start, space.base_end) != (start, end):
        space.base_start, space.base_end = start, end
        space.touch()
        space.save()


def read_file(request, analysis: Station):
    """Read the file sent with the setup form into ``analysis``. Returns (upload form,
    inspection); the inspection is None when no file was sent."""
    upload_form = UploadForm(request.POST, request.FILES)
    if not upload_form.is_valid():
        return upload_form, None
    uploaded = upload_form.cleaned_data["station_file"]
    inspection = inspect_station_bytes(read_upload(uploaded))
    if not inspection.ok:
        return upload_form, inspection
    with transaction.atomic():
        # Replace: a name that is still the old file's follows the new file.
        old_default = default_name(analysis.file_name)
        if not analysis.station_name or analysis.station_name == old_default:
            analysis.station_name = default_name(uploaded.name)
        analysis.source = Source.UPLOAD
        apply_inspection(analysis, inspection, uploaded.name)
    return upload_form, inspection


def check_and_calculate(request, analysis: Station, form: MetadataForm):
    """Save valid details and start the checks and the speculative run together (#178);
    then to Quality, or to Results when only they are affected (a station already in use
    whose new file needed new details)."""
    data = dict(form.cleaned_data)
    start, end = data.pop("base_start"), data.pop("base_end")
    for name, value in data.items():
        setattr(analysis, name, value)
    analysis.advance_to(Step.QC)
    space = analysis.workspace
    if (space.base_start, space.base_end) != (start, end) and shares_workspace(analysis):
        # A station of a batch's workspace given a file that needs another base period:
        # the base period is every station's, so it is a change to the workspace (#255).
        calculation.change_settings(request, analysis, base_start=start, base_end=end)
        queued_qc = True  # the new file's checks, among the change's
    else:
        set_base_period(analysis, start, end)
        queued_qc, _run = calculation.bring_up_to_date(request, analysis)
    if workspace.committed(analysis) and not queued_qc:
        return redirect(analysis.url("results"))
    return redirect(analysis.url("qc"))


@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
@human_required
def new_station(request, workspace_id, slug):
    """A station's setup page, ``/w/<id>/<station>/setup`` (the New station page, #201):
    its file, then the station details, and one button, "Check and calculate", that runs
    the checks and the indices and opens Quality. A station comes here while its details
    are not done (#198): a new file that needs new details, or a station of a batch whose
    file was missing. Add stations (#233) starts every station; ``/station/new`` leads
    there.

    With JavaScript a chosen or dropped file is sent at once (``intent=read``, a redirect
    back here) and the details typed beside it are kept; without, the file and the details
    can go together, or the file first with "Read the file". The details are checked
    against the file. A station already set up has no setup page: its address leads to
    Quality's "Your data", and later changes are made in the Inputs panel (#198)."""
    analysis = get_analysis(request, workspace_id, slug)
    if request.method != "POST" and workspace.set_up(analysis):
        return redirect(analysis.url("qc") + "#your-data")
    if request.method != "POST":
        if analysis.metadata_complete and analysis.reached(Step.QC):
            # Back after a new file: bound, to show why the details no longer fit.
            form = MetadataForm(initial_metadata(analysis), summary=analysis.summary)
            form.is_valid()
        else:
            form = MetadataForm(initial=initial_metadata(analysis), summary=analysis.summary)
        focus = request.session.pop("setup_read", None) == str(analysis.pk)
        context = setup_context(request, analysis, form, focus_file=focus)
        return render(request, "stations/new.html", context)

    intent = request.POST.get("intent", "go")
    inspection, upload_form = None, None
    if "station_file" in request.FILES:
        upload_form, inspection = read_file(request, analysis)
        if inspection is None or not inspection.ok:
            # The file's problems, in its step; the details stay as typed.
            data = request.POST
            form = MetadataForm(
                initial={k: data.get(k) for k in DETAIL_FIELDS if data.get(k)}
                or initial_metadata(analysis),
                summary=analysis.summary,
            )
            context = setup_context(
                request,
                analysis,
                form,
                upload_form=upload_form,
                inspection=inspection,
                file_name=request.FILES["station_file"].name,
            )
            return render(request, "stations/new.html", context)
        if intent == "read":
            keep_typed_details(analysis, MetadataForm(request.POST, summary=analysis.summary))
            analysis.save()
            if workspace.set_up(analysis):
                # In use already (a new file from the setup page of a station whose old one
                # needed new details): the checks and the run of the new file (#179).
                calculation.bring_up_to_date(request, analysis)
            request.session["setup_read"] = str(analysis.pk)
            return redirect(analysis.url("setup"))

    if intent == "read" and inspection is None:
        # "Read the file" with no file chosen (without JavaScript): nothing to read.
        keep_typed_details(analysis, MetadataForm(request.POST, summary=analysis.summary))
        analysis.save()
        return redirect(analysis.url("setup"))
    data = request.POST.copy()
    if not data.get("station_name") and analysis.station_name:
        data["station_name"] = analysis.station_name  # the file's name, as R does
    form = MetadataForm(data, summary=analysis.summary)
    if form.is_valid():
        return check_and_calculate(request, analysis, form)
    keep_typed_details(analysis, MetadataForm(data, summary=analysis.summary))
    analysis.save()
    if inspection is not None and workspace.set_up(analysis):
        calculation.bring_up_to_date(request, analysis)  # a new file, as for "read"
    return render(request, "stations/new.html", setup_context(request, analysis, form))


@require_http_methods(["GET", "HEAD", "POST"])
def upload(request):
    """The old addresses of the upload page (``/station/``, before #201), New station
    (``/station/new``, #201) and its sample (``/station/sample``): to Add stations (#233),
    which replaced them; their forms went with #271."""
    return redirect("stations:add")


@require_http_methods(["GET", "HEAD", "POST"])
def load(request, workspace_id, slug):
    """The first visit's details' old address (Data before #198, Load before #201): the
    station's setup page, or once it is set up Quality's "Your data"."""
    analysis = get_analysis(request, workspace_id, slug)
    if workspace.set_up(analysis):
        return redirect(analysis.url("qc") + "#your-data")
    return redirect(analysis.url("setup"))


@require_safe
def sample_file(request):
    """The sample station file, to look at or to use as a template (R links to it)."""
    response = HttpResponse(sample_bytes(), content_type="text/plain; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{SAMPLE_NAME}"'
    return response


def initial_metadata(analysis: Station) -> dict:
    """The station's details, with its workspace's base period."""
    return {
        "station_name": analysis.station_name,
        "latitude": analysis.latitude,
        "longitude": analysis.longitude,
        "base_start": analysis.workspace.base_start,
        "base_end": analysis.workspace.base_end,
    }


def percent_text(variable: dict) -> str:
    if variable["missing"] and variable["percent_missing"] < 0.1:
        return _("under 0.1%")
    return _("%(value)s%%") % {"value": f"{variable['percent_missing']:.1f}"}


def summary_context(analysis: Station) -> dict:
    summary = analysis.summary or {}
    if not summary:
        return {}
    has = recorded(summary)  # what the station does not measure is not missing (#400)
    variables = [
        {
            **v,
            "label": variable_label(v["key"]),
            "percent_text": percent_text(v),
            "token": f"--chart-{v['key']}",
        }
        for v in summary["variables"]
        if v["key"] in has
    ]
    years = [
        {
            **y,
            "cells": [{"value": y[k], "percent": round(100 * y[k] / y["days"])} for k in has],
        }
        for y in summary["years"]
    ]
    return {
        "summary": summary,
        "variables": variables,
        "years": years,
        "year_count": summary["last_year"] - summary["first_year"] + 1,
        "panels": preview.panels(summary.get("preview", {})),
    }


@require_POST
def validate(request, workspace_id=None, slug=None):
    """htmx: one group of fields checked as it changes, returned on its own; against the
    station's file on its setup page, without one (``/station/validate``) on the
    workspace's base period sheet."""
    analysis = get_analysis(request, workspace_id, slug) if workspace_id else None
    unit = request.POST.get("group", "")
    if unit not in MetadataForm.UNITS:
        return HttpResponseBadRequest()
    form = MetadataForm(request.POST, summary=analysis.summary if analysis else None)
    form.is_valid()
    context = {"form": form, "group": unit, "analysis": analysis}
    return render(request, "stations/_unit.html", context)


@require_safe
def series(request, workspace_id, slug):
    """The daily series as CSV (date, prcp, tmax, tmin; empty when missing): the CSV
    download of the preview, and the data for the interactive chart (#75)."""
    analysis = get_analysis(request, workspace_id, slug)
    from climpact.io.station import merged_rows, read_station_file

    if not analysis.station_file.is_file():
        raise Http404
    rows = merged_rows(read_station_file(analysis.station_file))
    rows = rows.drop_duplicates(subset="date", keep="last")
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    name = analysis.station_name or "station"
    response["Content-Disposition"] = f'attachment; filename="{name}_daily.csv"'
    writer = csv.writer(response)
    writer.writerow(["date", "prcp", "tmax", "tmin"])
    for date, *values in rows[["date", "prcp", "tmax", "tmin"]].itertuples(index=False):
        writer.writerow([date.date().isoformat(), *("" if v != v else f"{v:g}" for v in values)])
    return response


@require_POST
def delete(request, workspace_id, slug):
    """Delete the analysis and its file now, rather than at the end of the retention."""
    analysis = get_analysis(request, workspace_id, slug)
    analysis.delete_files()
    analysis.delete()
    messages.success(request, _("The station data were deleted."))
    return redirect("stations:add")


# ---- Step 2: quality control (#77) ----------------------------------------------------


def step_two_ready(analysis: Station) -> bool:
    return (
        analysis.reached(Step.QC) and analysis.metadata_complete and analysis.station_file.is_file()
    )


def _number(text: str | None, default: int = 1) -> int:
    try:
        return int(text or default)
    except ValueError:
        return default


def check_detail(review, group, number: int, sort: str, date: str) -> dict:
    """What a check's detail shows (#264): a page of its values table, sorted largest
    first or by date, the selected value (``date`` when it is on that page, else the
    page's first row) with the days around it, and its two charts."""
    from climpact_web.stations import qc_review

    check = group.check
    page = check.page(number, sort)
    row = check.row_of(date) if date else None
    if row is None or row not in page.rows:
        row = page.rows[0] if page.rows else None
    months = qc_review.months_chart(group.by_month)
    months["readout"] = qc_review.months_readout(group, months)
    return {
        "page": page,
        "value": review.value(check, row),
        "when": review.when(group, row),
        "months": months,
        "selected_date": row.date if row else "",
    }


def check_state(request, check) -> tuple[int, str, str]:
    """A check's page, order and selected value from the address, without JavaScript:
    ``?<table_id>_page=``, ``_sort=`` (size or date) and ``_value=`` (a date; its page
    when no page is given)."""
    prefix = check.table_id
    sort = request.GET.get(f"{prefix}_sort", "size")
    date = request.GET.get(f"{prefix}_value", "")
    if f"{prefix}_page" in request.GET:
        number = _number(request.GET.get(f"{prefix}_page"))
    else:
        number = check.page_of(date, sort) if date else 1
    return number, sort, date


def selected_item(request, review) -> str:
    """The check shown in detail (#202, #264): ``?show=``, or without it the check whose
    page, order or value the address asks for (a link in its detail), or none (the
    first)."""
    show = request.GET.get("show", "")
    if show:
        return show
    for table in review.tables:
        if any(f"{table.table_id}_{k}" in request.GET for k in ("page", "sort", "value")):
            return table.table_id
    return ""


def qc_context(request, analysis: Station, **extra) -> dict:
    from climpact_web.jobs.views import progress_context

    job, shown = analysis.qc_job, workspace.shown_qc(analysis)
    changes = workspace.qc_changes(analysis, shown)
    # A new job for new break detection settings alone leaves the checks as they are
    # (#365): only their breaks are out of date until it has finished.
    replacing = workspace.checks_replaced(analysis, shown, job)
    from climpact_web.stations import qc_review

    review = None
    if shown is not None:
        try:
            review = qc_review.review(shown)
        except FileNotFoundError:
            pass
        if review is not None:
            # Before the tabs, so that Quality's shows this verdict (#222).
            workspace.remember_verdict(shown, review.verdict.level, review.verdict.wrong)
    context = {
        "analysis": analysis,
        **workspace.context(analysis, "quality", request.path),
        **summary_context(analysis),  # "Your data", Data's summary before #198
        "thresholds_changed": workspace.thresholds_changed(analysis),
        "job": job,
        "shown": shown,
        # Checks queued for break detection alone (#367): no progress panel, as the checks
        # stay; only their breaks say they are out of date, and the page polls for them.
        "breaks_only": shown is not None
        and job is not None
        and not job.is_finished
        and not replacing,
        # The checks shown are not of the current inputs, or newer ones are on the way
        # (#179): the banner says so, and the decision waits for the new checks.
        "stale": {
            "changes": workspace.change_sentences(analysis, shown, changes),
            "replacing": replacing,
        }
        if shown is not None and (changes or replacing)
        else None,
    }
    if job is not None:
        context.update(progress_context(request, job))
    if review is not None:
        from climpact_web.stations import qc_plots

        # The possible breaks (#365): a third section of the rail, each series a detail
        # as a check is.
        found = breaks.review(
            analysis.workspace, shown, job, bool(workspace.breaks_changes(analysis, shown))
        )
        show = selected_item(request, review)
        series = found.get(show)
        selected = None if series else review.item(show)
        if selected is None and series is None and found.items:
            series = found.items[0]
        items = [
            {
                "item": item,
                "selected": selected is not None and item.id == selected.id,
                **check_detail(review, item.group, *check_state(request, item.check)),
            }
            for item in review.items
        ]
        break_entries = [
            {
                "series": s,
                "selected": s is series,
                "chart": found.chart(s),
                "timeline": s.timeline(found.first, found.last),
                "lede": s.lede(found.has_history),
                "note": s.table_note(found.min_years),
            }
            for s in found.items
        ]

        def measured(plots: list[dict]) -> list[dict]:
            return [p for p in plots if p["key"] in review.has]

        target = found.first_with_breaks or next(iter(found.items), None)
        context.update(
            review=review,
            breaks=found,
            break_entries=break_entries,
            breaks_link={
                "text": found.counts_text,
                "url": f"?show={target.id}#{target.anchor}" if target else "#possible-breaks",
            }
            if found.counts_text
            else None,
            items=items,
            # The rail (#264): "Look wrong", then "Worth a look", each check a row.
            wrong_items=[i for i in items if i["item"].wrong],
            worth_items=[i for i in items if not i["item"].wrong],
            selected=selected,
            month_names=qc_review.month_names(),
            charts=[
                {
                    "variable": v,
                    "id": qc_review.chart_id(v),
                    "label": qc_review.variable_labels()[v],
                }
                for v in qc_review.CHART_VARIABLES
                if v in review.has
            ],
            monthly=measured(qc_plots.monthly_boxes(review.rows, review.params)),
            annual=measured(qc_plots.annual_boxes(review.rows)),
            decimals=measured(qc_plots.decimals(review.rows)),
            histogram=qc_plots.precipitation_histogram(review.rows)
            if "prcp" in review.has
            else None,
        )
    context.update(extra)
    return context


@never_cache
@require_safe
def qc(request, workspace_id, slug):
    """Quality: the checks run as a job and their results. The thresholds are in the
    Inputs panel (#199)."""
    analysis = get_analysis(request, workspace_id, slug)
    if not step_two_ready(analysis):
        return redirect(analysis.url("setup"))
    return render(request, "stations/qc.html", qc_context(request, analysis))


@never_cache
@require_safe
def qc_progress(request, workspace_id, slug):
    """The checks' progress, polled by htmx; once they have finished the page reloads to
    show the results."""
    analysis = get_analysis(request, workspace_id, slug)
    job = analysis.qc_job
    if job is None:
        raise Http404
    if job.status == Status.RUNNING:
        from climpact_web.jobs.worker import reap_stale

        if reap_stale():
            job.refresh_from_db()
    if job.is_finished:
        if request.headers.get("HX-Request"):
            response = HttpResponse(status=204)
            response["HX-Refresh"] = "true"
            return response
        return redirect(analysis.url("qc"))
    context = qc_context(request, analysis)
    return render(
        request, "stations/_qc_progress.html", {**context, "quiet": context["breaks_only"]}
    )


@never_cache
@require_safe
def qc_table(request, workspace_id, slug, check):
    """A check's values table and selected value (htmx, #264): a check's, or with
    ``?group=`` one of its groups; ``?page=`` and ``?sort=`` (size or date), and
    ``?date=`` for the value selected, on the page holding it when no page is given. A
    date the check did not find, asked for with htmx (a flag picked on a daily chart),
    gets no content, so the detail stays as it was."""
    from climpact_web.stations import qc_review

    analysis = get_analysis(request, workspace_id, slug)
    job = workspace.shown_qc(analysis)
    if check not in qc_review.CHECK_KEYS or job is None:
        raise Http404
    try:
        review = qc_review.review(job)
    except FileNotFoundError as exc:
        raise Http404 from exc
    table = review.table(check, request.GET.get("group", ""))
    if table is None:
        raise Http404
    sort, date = request.GET.get("sort", "size"), request.GET.get("date", "")
    if date and table.row_of(date) is None and request.headers.get("HX-Request"):
        return HttpResponse(status=204)
    if "page" in request.GET or not date:
        number = _number(request.GET.get("page"))
    else:
        number = table.page_of(date, sort)
    group = review.group_of(table)
    context = {"analysis": analysis, "group": group, "check": table}
    context.update(check_detail(review, group, number, sort, date))
    return render(request, "stations/_qc_values.html", context)


@never_cache
@require_safe
def qc_flagged(request, workspace_id, slug):
    """Every value the checks shown flagged, as one CSV (#235): the verdict strip's
    "Flagged values (CSV)" (``qc_review.flagged_rows``)."""
    from climpact_web.stations import qc_review

    analysis = get_analysis(request, workspace_id, slug)
    job = workspace.shown_qc(analysis)
    if job is None:
        raise Http404
    # One check's values (#264): ?check= and, for an outliers group, &group=.
    key, group = request.GET.get("check", ""), request.GET.get("group", "")
    # A file for other programs: in English, with a decimal point, in every language (#385).
    with translation.override(settings.LANGUAGE_CODE):
        try:
            review = qc_review.review(job)
        except FileNotFoundError as exc:
            raise Http404 from exc
        if key and review.table(key, group) is None:
            raise Http404
        rows = qc_review.flagged_rows(review, key, group)
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    name = safe_station_name(analysis.station_name or "station") or "station"
    part = f"{key}-{group}" if group else key
    file_name = f"{name}_{part}_values.csv" if key else f"{name}_flagged_values.csv"
    response["Content-Disposition"] = f'attachment; filename="{file_name}"'
    writer = csv.writer(response)
    writer.writerow(qc_review.FLAGGED_COLUMNS)
    writer.writerows(rows)
    if request.method == "GET":
        usage.downloaded([analysis])
    return response


@require_POST
def qc_continue(request, workspace_id, slug):
    """ "See results", whatever the checks found (the user decides): straight to the
    results, calculated with the default settings while the user looked at the checks
    (#178), or their progress. Without a speculative run, one is queued now."""
    analysis = get_analysis(request, workspace_id, slug)
    job = analysis.qc_job
    if (
        job is None
        or job.status != Status.SUCCEEDED
        or not step_two_ready(analysis)
        or workspace.qc_changes(analysis, job)  # out of date: the new checks come first
    ):
        return redirect(analysis.url("qc"))
    calculation.commit(request, analysis)
    analysis.advance_to(Step.RESULTS)
    analysis.touch()
    analysis.save()
    return redirect(analysis.url("results"))


@require_safe
def station_home(request, workspace_id, slug):
    """``/w/<id>/<station>/``: the furthest section the station has reached (#179)."""
    return redirect(workspace.home_url(get_analysis(request, workspace_id, slug)))


# Sections renamed by #256 in the old ``/station/<id>/`` addresses: Results is ``indices``,
# and the old Calculate step (Recalculate) ``recalculate``.
OLD_PATHS = (("results", "indices"), ("indices", "recalculate"))


@require_safe
def old_station_url(request, station_id, rest=""):
    """An address from before #256, ``/station/<id>/<rest>``: a temporary (302) redirect to
    the station's own, with the query string, while the station is kept; 404 after that,
    or for another session's station. Temporary, as the new address follows the station's
    slug, which follows its name until its details are confirmed."""
    analysis = get_station(request, station_id)
    for old, new in OLD_PATHS:
        if rest == old or rest.startswith(old + "/"):
            rest = new + rest[len(old) :]
            break
    target = analysis.url() + rest
    query = request.META.get("QUERY_STRING", "")
    return redirect(f"{target}?{query}" if query else target)


# ---- the Inputs panel's sheets (#198) ----------------------------------------------------

# Each sheet's title and the line under it (stations/_input_form.html).
INPUT_SHEETS = {
    "file": (
        gettext_lazy("Replace the file"),
        gettext_lazy("Load a corrected or longer file of this station."),
    ),
    "station": (
        gettext_lazy("Station"),
        gettext_lazy(
            "The name titles the results and names their files. The latitude decides the "
            "seasons of the growing season length and heatwaves."
        ),
    ),
    "base-period": (
        gettext_lazy("Base period"),
        gettext_lazy("The years the percentile indices are compared with."),
    ),
    "thresholds": (
        gettext_lazy("Quality thresholds"),
        gettext_lazy(
            "The limits the quality checks flag values beyond. R's defaults suit most data."
        ),
    ),
    "settings": (
        gettext_lazy("Index settings"),
        gettext_lazy("The choices some indices depend on, and the files a run writes."),
    ),
}


def next_url(request, analysis: Station) -> str:
    """Where an edit returns: the page it was opened from (``next``), one of this station's,
    else the workspace's home."""
    from django.utils.http import url_has_allowed_host_and_scheme

    target = request.POST.get("next") or request.GET.get("next") or ""
    own = analysis.url()
    if (
        target.startswith(own)
        and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()})
        and not target.startswith(own + "inputs/")
    ):
        return target
    return workspace.home_url(analysis)


def input_form(analysis: Station, key: str, data=None, files=None):
    """The form of the sheet ``key``: unbound with the saved values, or bound to ``data``."""
    if key == "file":
        # Its own ids, apart from the first visit's file field.
        form = UploadForm(data, files, auto_id="sheet_%s")
        if analysis.workspace.imports:  # it has read other formats: so does the sheet (#465)
            form.fields["station_file"].widget.attrs["accept"] = imports.ACCEPT
        return form
    if key == "thresholds":
        if data is not None:
            return QCParamsForm(data)
        return QCParamsForm(initial=QCParamsForm.initial_for(analysis.workspace.qc_params))
    if key == "settings":
        if data is not None:
            return IndexParamsForm(data, station_title=calculation.station_title(analysis))
        return calculation.settings_form(analysis)
    form_class = StationForm if key == "station" else BasePeriodForm
    if data is not None:
        return form_class(data, summary=analysis.summary)
    values = {k: v for k, v in initial_metadata(analysis).items() if k in form_class.FIELDS}
    form = form_class(values, summary=analysis.summary)
    form.is_valid()  # bound, to show the saved values' warnings
    return form


def sheet_context(analysis: Station, key: str, form=None) -> dict:
    """One sheet's context: its key, title, form and what applying it will update; for the
    index settings, where they come from (``settings_source``: a batch's line, say)."""
    context = {
        "key": key,
        "title": INPUT_SHEETS[key][0],
        "intro": INPUT_SHEETS[key][1],
        "form": form if form is not None else input_form(analysis, key),
        "impact": workspace.impact(key, analysis),
    }
    if key == "settings":
        context["settings_source"] = calculation.previous_params(analysis)[5]
    if key == "file" and analysis.workspace.imports:
        context["intro"] = _(
            "Load a corrected or longer file of this station. A spreadsheet or CSV export "
            "with the same columns as before is read the same way."
        )
    return context


def apply_thresholds(request, analysis: Station, form: QCParamsForm) -> None:
    """Apply the Quality thresholds sheet: the workspace's thresholds (#254). New ones
    replace every station's checks and run (the run's QC files use them too), whose
    results stay, out of date, until then (#179). The same thresholds run this station's
    checks again when the shown ones failed, were stopped or never ran: Apply is how the
    user runs them again since the form left Quality (#199)."""
    values = {k: form.cleaned_data[k] for k in QC_DEFAULTS}
    if values != QCParamsForm.initial_for(analysis.workspace.qc_params):
        calculation.change_settings(request, analysis, qc_params=values)
        return
    job = analysis.qc_job
    if job is None or job.status in (Status.FAILED, Status.CANCELLED):
        queue_qc(request, analysis)


def apply_settings(request, analysis: Station, form) -> None:
    """Apply the Index settings sheet: the workspace's index settings and output options
    (#254), except the index values that are the station's own (a batch's metadata line),
    which change for this station only. A change recalculates every station of the
    workspace; the results shown are replaced when their runs have finished (#178). The
    same settings queue this station's run again ("Adjust and recalculate" on Results until
    #199)."""
    chosen = workspace.settings_of(calculation.station_params(analysis, form))
    own = workspace.own_params(analysis)
    shared = workspace.workspace_settings(analysis.workspace)["params"]
    # The station's own values change for it alone: the workspace's stay as they were.
    chosen["params"].update({name: shared[name] for name in own})
    index_settings = {} if chosen == workspace.default_settings() else chosen
    new_own = {name: form.job_params()[name] for name in own}
    workspace.restore_if_cancelled(analysis)
    if not calculation.change_settings(
        request, analysis, own=new_own, index_settings=index_settings
    ):
        calculation.queue_station_run(request, analysis, form)
    analysis.advance_to(Step.RESULTS)
    analysis.touch()
    analysis.save()


def apply_file(request, analysis: Station, form: UploadForm):
    """Replace the file from the File sheet. Returns (inspection, response): a redirect
    when the file was loaded, else the inspection whose problems the page shows."""
    uploaded = form.cleaned_data["station_file"]
    data, name = read_upload(uploaded), uploaded.name
    inspection = inspect_station_bytes(data)
    if imports.is_other(data, inspection.ok) and (
        again := imports.read_again(analysis.workspace, name, data)
    ):
        # A spreadsheet or CSV export with the columns of an earlier one (#465).
        name, made, entry = again
        inspection = inspect_station_bytes(made)
        inspection.warnings = entry["warnings"]
        analysis.origin = {**(analysis.origin or {}), "converted": entry["converted"]}
    if not inspection.ok:
        return inspection, None
    analysis.source = Source.UPLOAD  # the station details are kept, its name too
    apply_inspection(analysis, inspection, name)
    if not workspace.details_valid(analysis):
        # The base period no longer fits the data: the details page asks for a new one.
        messages.warning(
            request,
            _(
                "The new file is loaded, but the station details need a change before the "
                "checks can run."
            ),
        )
        return inspection, redirect(analysis.url("setup"))
    calculation.bring_up_to_date(request, analysis)
    messages.success(request, _("The new file is loaded. The checks and results are updated."))
    return inspection, redirect(next_url(request, analysis))


@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
@human_required
def edit_input(request, workspace_id, slug, key):
    """An input of the Inputs panel (#198, #199): the file, the station, the base period,
    the quality thresholds or the index settings. The panel's Edit opens this form in a
    side sheet; without JavaScript, or when the sheet's form has errors, it is this page.
    Applying keeps what depends on the input, marked out of date, and queues its
    replacement (#179); then back to the page it was opened from. The index settings only
    once the data is in use ("See results"): before, only the results use them."""
    analysis = get_analysis(request, workspace_id, slug)
    if key not in INPUT_SHEETS:
        raise Http404
    if not workspace.set_up(analysis):
        return redirect(analysis.url("setup"))
    if key not in workspace.sheet_keys(analysis):
        return redirect(analysis.url("qc"))
    inspection = None
    if request.method == "POST":
        form = input_form(analysis, key, request.POST, request.FILES)
        if form.is_valid():
            if key == "file":
                inspection, response = apply_file(request, analysis, form)
                if response is not None:
                    return response
            elif key == "thresholds":
                apply_thresholds(request, analysis, form)
                return redirect(next_url(request, analysis))
            elif key == "settings":
                apply_settings(request, analysis, form)
                return redirect(next_url(request, analysis))
            elif key == "base-period":
                data = form.cleaned_data
                calculation.change_settings(
                    request, analysis, base_start=data["base_start"], base_end=data["base_end"]
                )
                return redirect(next_url(request, analysis))
            else:
                for name, value in form.cleaned_data.items():
                    setattr(analysis, name, value)
                calculation.bring_up_to_date(request, analysis)
                return redirect(next_url(request, analysis))
    else:
        form = None
    context = {
        "analysis": analysis,
        **workspace.context(analysis, "setup"),
        "sheet": sheet_context(analysis, key, form),
        "next": next_url(request, analysis),
        "inspection": inspection,
        "file_name": request.FILES["station_file"].name if "station_file" in request.FILES else "",
    }
    return render(request, "stations/input_edit.html", context)


@require_POST
def undo(request, workspace_id, slug):
    """ "Undo the change" (#254): put back the workspace's settings as they were before its
    last change, while the recalculation it started is still on the way, and show the
    earlier checks and results again (``calculation.undo``). A plain form, so it works
    without JavaScript; then back to the page it was sent from."""
    analysis = get_analysis(request, workspace_id, slug)
    if calculation.undo(analysis.workspace):
        messages.success(
            request, _("The change was undone. The earlier settings and results are back.")
        )
    else:
        messages.warning(
            request,
            _(
                "The recalculation has finished, so the change can no longer be undone. "
                "Change the settings back instead."
            ),
        )
    return redirect(next_url(request, analysis))


@never_cache
@require_safe
def inputs_progress(request, workspace_id, slug):
    """The Inputs panel's runs (#198), polled by htmx while the checks or a run of new
    inputs are under way; once they have all finished the page reloads to show them."""
    analysis = get_analysis(request, workspace_id, slug)
    if not workspace.set_up(analysis):
        raise Http404
    # The page polling, where "Undo the change" returns (htmx sends its address).
    from urllib.parse import urlsplit

    page = urlsplit(request.headers.get("HX-Current-URL", "")).path
    panel = workspace.inputs_panel(analysis, page)
    if not panel["input_runs"]:
        response = HttpResponse(status=204)
        response["HX-Refresh"] = "true"
        return response
    return render(request, "stations/_input_runs.html", {"analysis": analysis, **panel})
