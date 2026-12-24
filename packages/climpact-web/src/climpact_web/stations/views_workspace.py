"""The workspace's own pages (#234): its overview at ``/w/<id>/``, the overview's
progress fragment, Compare an index (#238) and its overlay of an index's series (#276),
Rename, Workspace settings and Undo.

A workspace of one station opens that station straight away (the Flow board: no
overview); one of two or more opens its overview (:mod:`.overview`), which replaced the
batch results page. Workspace settings are the base period, the quality thresholds and the
index settings every station shares (#254): each is edited on its own page here (the
Inputs panel's sheets as pages), and a change recalculates every station, with Undo on the
overview's run status line until it has finished. Break detection (#367,
:mod:`.break_settings`) is the fourth: applying it reruns the checks' jobs alone, and returns
to Workspace settings, which shows that change's progress with Undo.
"""

from __future__ import annotations

from django import forms
from django.contrib import messages
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import urlencode
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, ngettext
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from climpact_web.core import seasons
from climpact_web.core.limits import human_required
from climpact_web.jobs.views import OWNER_KEY, poll_delay
from climpact_web.stations import (
    break_settings,
    breaks,
    calculation,
    overlay,
    overview,
    trend_grid,
    trend_map,
    workspace,
    workspace_files,
)
from climpact_web.stations.forms import BasePeriodForm, QCParamsForm
from climpact_web.stations.forms_indices import IndexParamsForm, initial_from_params
from climpact_web.stations.models import Workspace

HIDDEN_POLL_SECONDS = 30


def get_workspace(request, workspace_id) -> Workspace:
    """The workspace ``workspace_id``, if it is this session's; 404 otherwise (the page
    then says workspaces are deleted after a while, 404.html, without saying whether
    another session's exists)."""
    owner = request.session.get(OWNER_KEY) or "-"
    return get_object_or_404(Workspace, pk=workspace_id, owner=owner)


def _owner(request) -> str:
    return request.session.get(OWNER_KEY) or "-"


def _ran(space: Workspace, owner: str):
    """The workspace's batch that ran (files waiting on Add stations, #233, are a batch
    with no job), or None."""
    from climpact_web.batch.models import BatchRun

    return BatchRun.objects.filter(workspace=space, owner=owner).exclude(job=None).first()


# ---- the context bar ---------------------------------------------------------------------


class Tab:
    """One of the workspace's tabs: Overview, Compare an index (#238) and Files (#239)."""

    def __init__(self, key, label, url, current=False):
        self.key, self.label, self.url, self.current = key, label, url, current


def bar_context(request, space: Workspace, current: str = "overview") -> dict:
    """The workspace's context bar (the Workspace board): "Workspace", its name as the
    h1, the provenance line (stations, base period, settings, version, deletion date) with
    Workspace settings and Rename, Add stations, and the tabs."""
    from django.utils import timezone
    from django.utils.formats import date_format

    count = space.stations.filter(owner=_owner(request)).count()
    parts = [
        ngettext("%(count)s station", "%(count)s stations", count) % {"count": count},
        _("base %(start)s–%(end)s") % {"start": space.base_start, "end": space.base_end},
        workspace_files.settings_text(space),
    ]
    if found := workspace.core_version():
        parts.append(f"climpact {found}")
    if space.expires_at:
        when = date_format(timezone.localtime(space.expires_at), "j M Y")
        parts.append(_("kept until %(date)s") % {"date": when})
    return {
        "space": space,
        "space_name": space.display_name,
        "space_provenance": [{"text": p, "phone": i == 0} for i, p in enumerate(parts)],
        "space_tabs": [
            Tab(
                "overview",
                _("Overview"),
                reverse("stations:workspace", args=[space.pk]),
                current == "overview",
            ),
            Tab(
                "compare",
                _("Compare an index"),
                reverse("stations:workspace_compare", args=[space.pk]),
                current == "compare",
            ),
            Tab(
                "files",
                _("Files"),
                reverse("stations:workspace_files", args=[space.pk]),
                current == "files",
            ),
        ],
        "space_current": current,
        "data_page": True,
    }


# ---- trends across stations ----------------------------------------------------------------


def chosen_columns(request, space: Workspace) -> list[str] | None:
    """The indices the user chose for the trend grid: ``?cols=`` (remembered for the
    workspace in the session), else the ones chosen before, else None (the defaults).
    ``?cols=default`` forgets the choice."""
    key = trend_grid.SESSION_KEY.format(space.pk)
    wanted = [c for c in request.GET.getlist("cols") if c]
    if wanted == ["default"]:
        request.session.pop(key, None)
        return None
    if wanted:
        request.session[key] = wanted[:200]
        return wanted
    return request.session.get(key)


def trends_context(request, space: Workspace, table: list, page: str) -> dict:
    """The trend grid and the selected column's interval plot (the Workspace board's
    "Trends across stations"); none while a station is still being calculated."""
    if any(r.indices.state in overview.RUNNING for r in table):
        return {"trends": None, "trends_waiting": True}
    items = workspace_files.entries(space, _owner(request), table)
    index = request.GET.get("index")
    found = trend_grid.grid(
        items, chosen_columns(request, space), index, seasonal=seasons.asked(request)
    )
    csv_url = reverse("stations:workspace_compare_csv", args=[space.pk])
    # The season's (#408) links keep to it: "&period=season".
    kept = f"&{urlencode(seasons.kept(True))}" if found.season else ""
    query = "&".join(f"cols={c.code}" for c in found.columns)
    for plot in found.plots:
        plot.csv_url = f"{csv_url}?cols={plot.choice.code}{kept}"
        plot.overlay_url = reverse("stations:workspace_overlay", args=[space.pk, plot.choice.code])
        figure_url = reverse("stations:workspace_figure", args=[space.pk])
        plot.figure_url = f"{figure_url}?{urlencode({'cols': plot.choice.code})}{kept}"
        if kept:
            plot.overlay_url += f"?{kept[1:]}"
    for layer in found.map.layers if found.map else []:
        layer.png_url, layer.svg_url = (
            reverse("stations:workspace_trend_map", args=[space.pk, layer.code, kind])
            + (f"?{kept[1:]}" if kept else "")
            for kind in ("png", "svg")
        )
    periods = []
    if found.offered is not None:
        chosen = {"index": index} if index else {}
        periods = seasons.switch(
            seasons.label(found.offered),
            bool(found.season),
            f"{page}?{urlencode(chosen)}#trends" if chosen else f"{page}#trends",
            f"{page}?{urlencode({**seasons.kept(True), **chosen})}#trends",
        )
    return {
        "trends": found,
        "trends_page": page,
        "trends_csv": f"{csv_url}?{query}{kept}",
        "trends_table": f"{reverse('stations:workspace_table', args=[space.pk])}?{query}{kept}",
        "trends_kept": kept,
        "trends_season": seasons.description(found.offered) if found.season else "",
        "periods": periods,
        "trends_waiting": False,
    }


# ---- the overview ------------------------------------------------------------------------


def overview_context(request, space: Workspace) -> dict:
    owner = _owner(request)
    run = _ran(space, owner)
    page = reverse("stations:workspace", args=[space.pk])
    table = overview.rows(space, owner)
    active = overview.active(table)
    delay = 2
    if run is not None and run.job is not None and not run.job.is_finished:
        delay = poll_delay(run.job, request.GET.get("hidden") == "true")
    elif request.GET.get("hidden") == "true":
        delay = HIDDEN_POLL_SECONDS
    return {
        "space": space,
        "rows": table,
        "status": overview.status_line(space, table, run, page),
        # Export ▾ (#239): the workspace files, once every station has finished.
        "space_export": not any(r.indices.state in overview.RUNNING for r in table)
        and any(r.indices.state == overview.DONE for r in table),
        "polling": active,
        "delay": delay,
        "page": page,
        "breaks_on": breaks.settings_of(space)["on"],  # the Possible breaks column (#367)
        **trends_context(request, space, table, page),
    }


@never_cache
@require_safe
def workspace_page(request, workspace_id):
    """``/w/<id>/`` (#256). A workspace of one station opens it straight away (the Flow
    board: no overview), at its furthest section: Quality while it waits, Indices once
    calculated or failed (which say why), the New station page when the batch had no file
    for it. A workspace of two or more opens its overview (#234), after recording how a
    finished batch went (``batch.fill``). Without stations: files waiting on Add stations
    (#233) open their review; a batch the old batch page checked and never ran (its page
    went with #271), Add stations."""
    from climpact_web.batch.fill import fill_workspace
    from climpact_web.batch.models import BatchRun

    owner = _owner(request)
    space = get_workspace(request, workspace_id)
    run = _ran(space, owner)
    if run is not None:
        fill_workspace(run)
    stations = list(space.stations.filter(owner=owner)[:2])
    if len(stations) == 1:
        return redirect(workspace.home_url(stations[0]))
    if stations:
        context = {**bar_context(request, space), **overview_context(request, space)}
        return render(request, "stations/workspace.html", context)
    waiting = BatchRun.objects.filter(workspace=space, owner=owner, job=None).first()
    if waiting is None:
        raise Http404
    if waiting.report.get("files") is not None:  # files waiting on Add stations
        return redirect("stations:add_review", space.pk, waiting.pk)
    return redirect("stations:add")


@never_cache
@require_safe
def workspace_progress(request, workspace_id):
    """The run status line and the Stations table, polled by htmx while stations are
    checked or calculated (``stations/_overview.html``)."""
    from climpact_web.batch.fill import fill_workspace

    space = get_workspace(request, workspace_id)
    run = _ran(space, _owner(request))
    if run is not None:
        if run.job is not None and run.job.status == "running":
            from climpact_web.jobs.worker import reap_stale

            if reap_stale():
                run.job.refresh_from_db()
        fill_workspace(run)
    if space.stations.filter(owner=_owner(request)).count() < 2:
        response = HttpResponse(status=204)
        response["HX-Refresh"] = "true"
        return response
    return render(request, "stations/_overview.html", overview_context(request, space))


# ---- Compare an index ----------------------------------------------------------------------


@never_cache
@require_safe
def compare_page(request, workspace_id):
    """Compare an index (#238): the trend grid and the selected index's interval plot on a
    page of their own, the overview's "Trends across stations" without the Stations table.
    A workspace of one station has nothing to compare: its Indices."""
    from climpact_web.stations.views_files import items_of

    space = get_workspace(request, workspace_id)
    items = items_of(request, space)
    if len(items) == 1:
        return redirect(items[0].station.url("results"))
    if not items:
        raise Http404
    page = reverse("stations:workspace_compare", args=[space.pk])
    table = [e.row for e in items]
    context = {
        **bar_context(request, space, "compare"),
        **trends_context(request, space, table, page),
        "space": space,
        # Export ▾ (#239), as on the overview: once every station has finished.
        "space_export": not workspace_files.busy(items)
        and any(e.source is not None for e in items),
    }
    return render(request, "stations/workspace_compare.html", context)


def _season_code(request, items) -> str:
    """The code of the season whose rows a CSV link asks for (``?period=season``): the one
    the page it is on shows; "" for the annual ones."""
    if not seasons.asked(request):
        return ""
    season = trend_grid.read(items, seasonal=True).season
    return season.code if season is not None else ""


@never_cache
@require_safe
def compare_csv(request, workspace_id):
    """The trend grid as CSV (``?cols=`` the grid's indices, in its order; one for the
    interval plot's "CSV, all stations"): the rows of the workspace's Trends file
    (``workspace_files.trends_csv``) for those indices."""
    from climpact_web.stations.views_files import count_download, items_of

    space = get_workspace(request, workspace_id)
    items = items_of(request, space)
    codes = [c for c in request.GET.getlist("cols") if c][:200]
    season = _season_code(request, items)
    if not codes:
        grid = trend_grid.grid(items, None, None, seasonal=bool(season))
        codes = [c.code for c in grid.columns]
    response = HttpResponse(
        trend_grid.grid_csv(items, codes, season), content_type="text/csv; charset=utf-8"
    )
    base = workspace_files.download_name(space, "trends").removesuffix("_trends.csv")
    code = workspace_files._UNSAFE.sub("_", workspace_files.season_index(codes[0], season))
    if len(codes) == 1:
        name = f"{base}_{code}_trend.csv"
    else:
        name = f"{base}_{workspace_files.season_index('trend_grid', season)}.csv"
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    count_download(request, items)
    return response


@never_cache
@require_safe
def trend_map_file(request, workspace_id, code, kind):
    """The trend grid's map of one index as a file (#412): ``map.png`` or ``map.svg``, over
    the season with ``?period=season``."""
    import climpact
    from climpact.io.output_files import SOFTWARE_NAME
    from climpact_web.stations.views_files import count_download, items_of

    space = get_workspace(request, workspace_id)
    items = items_of(request, space)
    if kind not in trend_map.FORMATS or workspace_files.busy(items):
        raise Http404
    software = f"{SOFTWARE_NAME} {climpact.__version__}"
    made = trend_grid.map_file(items, code, kind, software, seasons.asked(request))
    if made is None:
        raise Http404
    response = HttpResponse(made, content_type=trend_map.FORMATS[kind])
    base = workspace_files.download_name(space, "trends").removesuffix("_trends.csv")
    name = workspace_files.season_index(code, _season_code(request, items))
    safe = workspace_files._UNSAFE.sub("_", name)
    response["Content-Disposition"] = f'attachment; filename="{base}_{safe}_trend_map.{kind}"'
    count_download(request, items)
    return response


# ---- the trend table (#415) -----------------------------------------------------------------


def _trend_table(request, space: Workspace, items: list):
    """The table asked for: ``?cols=`` the indices (else those of the grid), and
    ``?intervals=no`` without the intervals, ``?period=season`` over the season (#408)."""
    from climpact_web.stations import trend_table

    wanted = [c for c in request.GET.getlist("cols") if c][:200]
    if not wanted:
        wanted = request.session.get(trend_grid.SESSION_KEY.format(space.pk))
    base = (space.base_start, space.base_end)
    shown = request.GET.get("intervals") != "no"
    return trend_table.table(
        items, wanted, base, workspace.core_version(), shown, seasons.asked(request)
    )


@never_cache
@require_safe
def table_page(request, workspace_id):
    """The trend table (#415): the grid's indices as a table to paste into a paper, with
    Copy and its files. It waits, as the trends do, while a station is calculated."""
    from climpact_web.stations import trend_table
    from climpact_web.stations.views_files import items_of

    space = get_workspace(request, workspace_id)
    items = items_of(request, space)
    if len(items) == 1:
        return redirect(items[0].station.url("results"))
    if not items:
        raise Http404
    waiting = workspace_files.busy(items)
    found = None if waiting else _trend_table(request, space, items)
    page = reverse("stations:workspace_table", args=[space.pk])
    cols = [("cols", c.code) for c in found.columns] if found else []
    period = list(seasons.kept(bool(found and found.season)).items())  # the season's (#408)
    cols += period
    without = [("intervals", "no")]
    asked = urlencode(cols + ([] if found is None or found.intervals else without))
    context = {
        **bar_context(request, space, "compare"),
        "space": space,
        "space_export": not waiting and any(e.source is not None for e in items),
        "table": found,
        "waiting": waiting,
        "compare_url": reverse("stations:workspace_compare", args=[space.pk])
        + (f"?{urlencode(period)}" if period else "")
        + "#trends",
        "toggle_url": f"{page}?{urlencode(cols + (without if found and found.intervals else []))}",
        "files": [
            {
                "label": label,
                "url": f"{reverse('stations:workspace_table_file', args=[space.pk, kind])}?{asked}",
            }
            for kind, label in zip(
                trend_table.FILES, (_("Word"), _("Excel"), "LaTeX", "CSV"), strict=True
            )
        ],
    }
    return render(request, "stations/workspace_table.html", context)


@never_cache
@require_safe
def table_file(request, workspace_id, kind):
    """The trend table as a file, in English as the workspace's other files are."""
    from django.conf import settings
    from django.utils import translation

    from climpact_web.stations import trend_table
    from climpact_web.stations.views_files import count_download, items_of

    space = get_workspace(request, workspace_id)
    items = items_of(request, space)
    if kind not in trend_table.FILES or workspace_files.busy(items):
        raise Http404
    write, content_type = trend_table.FILES[kind]
    with translation.override(settings.LANGUAGE_CODE):
        found = _trend_table(request, space, items)
        if found is None:
            raise Http404
        response = HttpResponse(write(found), content_type=content_type)
    base = workspace_files.download_name(space, "trends").removesuffix(".csv")
    name = workspace_files.season_index(f"{base}_table", _season_code(request, items))
    response["Content-Disposition"] = f'attachment; filename="{name}.{kind}"'
    count_download(request, items)
    return response


# ---- a figure for a paper (#413) -------------------------------------------------------------


def _figure(request, items: list):
    """The figure asked for: ``?cols=`` the indices, ``?stations=`` the stations and
    ``?width=`` 1 or 2 columns, over the season with ``?period=season`` (#408)."""
    from climpact_web.stations import figure

    wanted = [c for c in request.GET.getlist("cols") if c][:200]
    slugs = [s for s in request.GET.getlist("stations") if s][:200]
    width = request.GET.get("width", "2")
    return figure.figure(items, wanted, slugs, width, seasons.asked(request))


@never_cache
@require_safe
def figure_page(request, workspace_id):
    """A figure for a paper (#413): the chosen indices at the chosen stations as panels at
    a journal's width, drawn by the core (:mod:`climpact.figures`), its caption and its
    files. It waits, as the trends do, while a station is calculated."""
    from climpact_web.stations.views_files import items_of

    space = get_workspace(request, workspace_id)
    items = items_of(request, space)
    if len(items) == 1:
        return redirect(items[0].station.url("results"))
    if not items:
        raise Http404
    waiting = workspace_files.busy(items)
    found = None if waiting else _figure(request, items)
    files, image = [], ""
    period = seasons.kept(bool(found and found.season))
    if found is not None and found.panels:
        asked = [
            *(("cols", c) for c in found.codes),
            *(("stations", s) for s in found.slugs),
            ("width", found.width),
            *period.items(),
        ]
        for kind, label in (("pdf", "PDF"), ("svg", "SVG"), ("png", _("PNG, 600 dpi"))):
            url = reverse("stations:workspace_figure_file", args=[space.pk, kind])
            files.append({"label": label, "url": f"{url}?{urlencode(asked)}"})
        image = f"{files[1]['url']}&shown"
    compare = reverse("stations:workspace_compare", args=[space.pk])
    context = {
        **bar_context(request, space, "compare"),
        "space": space,
        "space_export": not waiting and any(e.source is not None for e in items),
        "figure": found,
        "files": files,
        "image": image,
        "waiting": waiting,
        "figure_page": reverse("stations:workspace_figure", args=[space.pk]),
        "compare_url": f"{compare}{f'?{urlencode(period)}' if period else ''}#trends",
    }
    return render(request, "stations/workspace_figure.html", context)


@never_cache
@require_safe
def figure_file(request, workspace_id, kind):
    """The figure as ``pdf``, ``svg`` or ``png`` (600 dpi). The page shows the SVG."""
    from climpact.figures import FORMATS, figure_bytes
    from climpact_web.stations.views_files import count_download, items_of

    space = get_workspace(request, workspace_id)
    items = items_of(request, space)
    if kind not in FORMATS or workspace_files.busy(items):
        raise Http404
    found = _figure(request, items)
    if found is None or not found.panels:
        raise Http404
    data = figure_bytes(found.panels, kind, found.mm)
    content_type = {"pdf": "application/pdf", "svg": "image/svg+xml", "png": "image/png"}[kind]
    response = HttpResponse(data, content_type=content_type)
    base = workspace_files.download_name(space, "trends").removesuffix("_trends.csv")
    if "shown" not in request.GET:  # the page's own picture is not a download
        name = workspace_files.season_index("figure", _season_code(request, items))
        response["Content-Disposition"] = f'attachment; filename="{base}_{name}.{kind}"'
        count_download(request, items)
    return response


# ---- Overlay the series (#276) -------------------------------------------------------------


@never_cache
@require_safe
def overlay_page(request, workspace_id, code):
    """Overlay the series (#276): the index ``code``'s series at every station with
    values, on shared axes, from the interval plot's "Overlay the series"; its legend, text
    summary, table view and CSV. ``?stations=`` chooses which eight are drawn when there
    are more (the chart's categorical slots). It waits, as the trends do, while a station
    is calculated."""
    from climpact_web.stations.views_files import items_of

    space = get_workspace(request, workspace_id)
    items = items_of(request, space)
    if len(items) == 1:
        return redirect(items[0].station.url("results"))
    if not items:
        raise Http404
    compare = reverse("stations:workspace_compare", args=[space.pk])
    context = {
        **bar_context(request, space, "compare"),
        "space": space,
        "space_export": not workspace_files.busy(items)
        and any(e.source is not None for e in items),
        "code": code,
        "compare_url": f"{compare}?{urlencode({'index': code})}#trends",
        "waiting": workspace_files.busy(items),
    }
    if not context["waiting"]:
        wanted = [s for s in request.GET.getlist("stations") if s][:200]
        found = overlay.for_index(items, code, wanted, seasonal=seasons.asked(request))
        if found is None:
            raise Http404
        page = reverse("stations:workspace_overlay", args=[space.pk, code])
        kept = f"?{urlencode(seasons.kept(True))}" if found.season else ""
        periods = []
        if found.offered is not None:
            chosen = [("stations", s) for s in wanted]
            annual = f"{page}?{urlencode(chosen)}" if chosen else page
            season = f"{page}?{urlencode([*seasons.kept(True).items(), *chosen])}"
            periods = seasons.switch(
                seasons.label(found.offered), bool(found.season), annual, season
            )
        context.update(
            overlay=found,
            chart_data=overlay.payload(found) if found.chart else None,
            overlay_url=page,
            overlay_kept=kept,
            csv_url=reverse("stations:workspace_overlay_csv", args=[space.pk, code]) + kept,
            compare_url=f"{compare}?"
            f"{urlencode({**seasons.kept(bool(found.season)), 'index': code})}#trends",
            periods=periods,
        )
    return render(request, "stations/workspace_overlay.html", context)


@never_cache
@require_safe
def overlay_csv(request, workspace_id, code):
    """The overlay's CSV: the workspace's Indices file (station, index, year, month, value)
    cut to the index ``code``'s rows, every station's."""
    from climpact_web.stations.views_files import count_download, items_of

    space = get_workspace(request, workspace_id)
    items = items_of(request, space)
    if workspace_files.busy(items):
        raise Http404
    season = _season_code(request, items)
    response = HttpResponse(
        overlay.index_csv(items, code, season), content_type="text/csv; charset=utf-8"
    )
    base = workspace_files.download_name(space, "indices").removesuffix("_indices.csv")
    safe = workspace_files._UNSAFE.sub("_", workspace_files.season_index(code, season))
    response["Content-Disposition"] = f'attachment; filename="{base}_{safe}_indices.csv"'
    count_download(request, items)
    return response


# ---- Rename ------------------------------------------------------------------------------


class RenameForm(forms.Form):
    name = forms.CharField(
        label=gettext_lazy("Workspace name"),
        max_length=100,
        required=False,
        help_text=gettext_lazy("Leave it empty for the default name."),
    )


@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def rename(request, workspace_id):
    """Rename the workspace (the Flow board: "Rename in the header at any time"). An empty
    name gives back the default ("6 stations, 17 Nov", or the station's name)."""
    space = get_workspace(request, workspace_id)
    if request.method == "POST":
        form = RenameForm(request.POST)
        if form.is_valid():
            space.name = form.cleaned_data["name"].strip()
            space.touch()
            space.save(update_fields=["name", "updated_at"])
            messages.success(
                request, _("The workspace is now called %(name)s.") % {"name": space.display_name}
            )
            return redirect(space.get_absolute_url())
    else:
        form = RenameForm(initial={"name": space.name or space.display_name})
    context = {**bar_context(request, space, current=""), "form": form}
    return render(request, "stations/workspace_rename.html", context)


# ---- Workspace settings ------------------------------------------------------------------

SETTINGS = workspace.WORKSPACE_SHEETS  # base-period, thresholds, settings


def _anchor(request, space: Workspace):
    """A station of the workspace for what the settings' forms need of one (their htmx
    checks, the change's record): the first one added. A change applies to them all."""
    station = overview.ordered(space, _owner(request)).first()
    if station is None:
        raise Http404
    return station


def setting_form(space: Workspace, key: str, data=None):
    if key == "base-period":
        values = {"base_start": space.base_start, "base_end": space.base_end}
        return BasePeriodForm(data if data is not None else values)
    if key == "thresholds":
        if data is not None:
            return QCParamsForm(data)
        return QCParamsForm(initial=QCParamsForm.initial_for(space.qc_params))
    if data is not None:
        return IndexParamsForm(data)
    chosen = workspace.workspace_settings(space)
    values = initial_from_params(
        chosen["params"], chosen["plot_title"], chosen["plots"], chosen["zip"], chosen["report"]
    )
    return IndexParamsForm(initial=values)


def settings_items(space: Workspace) -> list[workspace.PanelInput]:
    """The settings Workspace settings lists, each summed up in one line with its Edit:
    the base period, the quality thresholds, the index settings and break detection."""
    labels = {key: str(label) for key, label, _names in workspace.PANEL_INPUTS}
    values = {
        "base-period": workspace.base_period_text(space),
        "thresholds": workspace.changed_text(
            workspace.thresholds_count(QCParamsForm.initial_for(space.qc_params))
        ),
        "settings": workspace.changed_text(
            workspace.settings_count(workspace.workspace_settings(space))
        ),
    }
    labels["breaks"] = _("Break detection")
    values["breaks"] = break_settings.summary(space)
    return [
        workspace.PanelInput(
            key=key,
            label=labels[key],
            value=values[key],
            edit_url=reverse("stations:workspace_setting", args=[space.pk, key]),
            edit_label=_("Edit"),
            changed=False,
        )
        for key in (*SETTINGS, "breaks")
    ]


@never_cache
@require_safe
def settings_page(request, workspace_id):
    """Workspace settings: the base period, the quality thresholds and the index settings
    every station shares, each with Edit."""
    space = get_workspace(request, workspace_id)
    _anchor(request, space)
    line = break_settings.change_line(space)
    context = {
        **bar_context(request, space, current=""),
        "inputs": settings_items(space),
        "count": space.stations.count(),
        # A change to break detection shows its progress and Undo here (#367); another
        # change, on the overview's run status line.
        "change": line if line is not None and line.tone == "running" else None,
        "can_undo": workspace.undo_available(space) and line is None,
        "delay": 2,
    }
    return render(request, "stations/workspace_settings.html", context)


@never_cache
@require_safe
def settings_progress(request, workspace_id):
    """Workspace settings' line of a change to break detection, polled while it runs."""
    space = get_workspace(request, workspace_id)
    context = {"space": space, "change": break_settings.change_line(space), "delay": 2}
    return render(request, "stations/_settings_change.html", context)


@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
@human_required
def setting(request, workspace_id, key):
    """One of the workspace's settings on its own page (the Inputs panel's sheet, #198):
    applying changes it for every station (``calculation.change_settings``: one change,
    which can be undone while its recalculation is on the way), then back to the
    overview."""
    from climpact_web.stations.views import INPUT_SHEETS

    space = get_workspace(request, workspace_id)
    if key == "breaks":
        return break_detection(request, space)
    if key not in SETTINGS:
        raise Http404
    anchor = _anchor(request, space)
    form = None
    if request.method == "POST":
        form = setting_form(space, key, request.POST)
        if form.is_valid():
            data = form.cleaned_data
            if key == "base-period":
                changed = calculation.change_settings(
                    request, anchor, base_start=data["base_start"], base_end=data["base_end"]
                )
            elif key == "thresholds":
                values = {k: data[k] for k in QCParamsForm.base_fields}
                changed = calculation.change_settings(request, anchor, qc_params=values)
            else:
                chosen = workspace.settings_of(
                    {
                        "params": form.job_params(),
                        "plot_title": data["plot_title"],
                        "plots": data["plots"],
                        "zip": data["zip"],
                        "report": data["report"],
                    }
                )
                index_settings = {} if chosen == workspace.default_settings() else chosen
                changed = calculation.change_settings(
                    request, anchor, index_settings=index_settings
                )
            if changed:
                messages.success(
                    request, _("The settings are changed. Every station is being recalculated.")
                )
            return redirect(space.get_absolute_url())
    title, intro = INPUT_SHEETS[key]
    impact = workspace.impact(key, anchor)
    context = {
        **bar_context(request, space, current=""),
        "analysis": anchor,
        "sheet": {
            "key": key,
            "title": title,
            "intro": intro,
            "form": form if form is not None else setting_form(space, key),
            "impact": impact,
            "settings_source": "workspace" if space.index_settings else "default",
        },
        "action": reverse("stations:workspace_setting", args=[space.pk, key]),
        "next": reverse("stations:workspace_settings", args=[space.pk]),
        "workspace_level": True,
    }
    return render(request, "stations/workspace_setting.html", context)


def break_detection(request, space: Workspace):
    """Break detection's form on its own page (#367, the BreakSettings board): applying
    it changes the settings as one change, which reruns each station's checks' job alone
    (``calculation.change_settings``), then back to Workspace settings, which shows its
    progress and Undo."""
    from climpact_web.stations.break_settings import BreakDetectionForm

    anchor = _anchor(request, space)
    if request.method == "POST":
        form = BreakDetectionForm(request.POST, request.FILES, space=space)
        if form.is_valid():
            changed = calculation.change_settings(request, anchor, break_detection=form.settings())
            break_settings.prune_history(anchor.workspace)
            if not changed:
                messages.info(request, _("Break detection is unchanged."))
            elif not anchor.workspace.undo:  # each station's checks were of these already
                messages.success(
                    request,
                    _(
                        "Break detection changed. Each station has its breaks for these "
                        "settings already: they are shown again."
                    ),
                )
            return redirect("stations:workspace_settings", space.pk)
        history = break_settings.history_state(space, form.history_read, form.history_sha)
    else:
        form = BreakDetectionForm(space=space)
        history = break_settings.history_state(space)
    context = {
        **bar_context(request, space, current=""),
        "form": form,
        "history": history,
        "impact": break_settings.impact(space),
        "tests": [(c, break_settings.TEST_NOTES[c.data["value"]]) for c in form["methods"]],
        "seconds": break_settings.SECONDS_PER_STATION,
        "settings_url": reverse("stations:workspace_settings", args=[space.pk]),
    }
    return render(request, "stations/workspace_breaks.html", context)


@never_cache
@require_POST
def break_history(request, workspace_id):
    """The station history file just chosen on Break detection's form, read (htmx, #367):
    its events and stations, or the line that is wrong. Nothing is kept: the form sends
    the file again when it is applied."""
    space = get_workspace(request, workspace_id)
    upload = request.FILES.get("history")
    chosen = None
    if upload is not None:
        data = upload.read(break_settings.MAX_HISTORY_BYTES + 1)
        chosen = break_settings.read_history(data, break_settings.safe_name(upload.name))
    context = {"history": break_settings.history_state(space, chosen)}
    return render(request, "stations/_breaks_history.html", context)


@require_POST
def undo(request, workspace_id):
    """ "Undo the change" on the overview's run status line (#254, #234), or on Workspace
    settings for a change to break detection (#367): as a station's
    (``stations.views.undo``), then back to the page it was asked from (``next``)."""
    from django.utils.http import url_has_allowed_host_and_scheme

    space = get_workspace(request, workspace_id)
    after = request.POST.get("next", "")
    if not url_has_allowed_host_and_scheme(after, {request.get_host()}, request.is_secure()):
        after = space.get_absolute_url()
    if calculation.undo(space):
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
    return redirect(after or space.get_absolute_url())


# ---- Workspaces (#242) -------------------------------------------------------------------


@never_cache
@require_safe
def workspaces_page(request):
    """``/w/``: every workspace of this browser (hosted) or computer (local), which
    replaced "Your calculations" (the WorkspaceList board)."""
    from climpact_web.stations import workspace_list

    owner = _owner(request)
    return render(
        request,
        "stations/workspaces.html",
        {
            "entries": workspace_list.entries(owner),
            "gridded_runs": _gridded_runs(owner),
        },
    )


def _gridded_runs(owner: str) -> bool:
    """Whether the session has gridded runs, which Gridded lists (#289; gridded runs are
    not workspaces)."""
    from django.conf import settings

    if not settings.GRIDDED_ENABLED:
        return False
    from climpact_web.gridded.models import GriddedRun

    return GriddedRun.objects.filter(owner=owner).exists()


@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def delete_workspace(request, workspace_id):
    """Delete a workspace now, with its stations, files and results (the WorkspaceList
    board's Delete; #274 shares it on the workspace's Files): a page that names the
    stations and says the files can't be recovered, then the POST. Calculations still
    queued or running for it are cancelled first."""
    from climpact_web.jobs.models import Job

    owner = _owner(request)
    space = get_workspace(request, workspace_id)
    stations = list(overview.ordered(space, owner))
    if request.method == "POST":
        name = space.display_name
        jobs = [
            pk
            for s in stations
            for pk in (s.qc_job_id, s.indices_job_id, s.sector_job_id)
            if pk is not None
        ]
        jobs += [pk for pk in space.batches.values_list("job_id", flat=True) if pk is not None]
        for job in Job.objects.filter(pk__in=jobs, owner=owner):
            if job.can_cancel:
                job.request_cancel()
        space.delete_files()
        Workspace.objects.filter(pk=space.pk).delete()
        messages.success(request, _("%(name)s was deleted.") % {"name": name})
        return redirect("stations:workspaces")
    # Cancel goes back where Delete was chosen: the workspace's Files (#274), or Workspaces.
    back = "stations:workspace_files" if request.GET.get("from") == "files" else None
    return render(
        request,
        "stations/workspace_delete.html",
        {
            "space": space,
            "space_name": space.display_name,
            "station_names": [str(s) for s in stations],
            "back_url": reverse(back, args=[space.pk]) if back else reverse("stations:workspaces"),
        },
    )


@require_POST
def keep(request, workspace_id):
    """ "Keep 7 more days" on the workspace's Files (#274): where workspaces expire, counts
    the workspace as changed now (``Workspace.touch``), so it is deleted
    ``JOB_RETENTION_DAYS`` from now; then back to Files, with the new date."""
    from django.utils import timezone
    from django.utils.formats import date_format

    space = get_workspace(request, workspace_id)
    if not space.expires_at:  # a local install: workspaces stay until deleted
        raise Http404
    space.touch()
    space.save(update_fields=["updated_at"])
    when = date_format(timezone.localtime(space.expires_at), "j M Y")
    messages.success(
        request,
        _("%(name)s is now kept until %(date)s.") % {"name": space.display_name, "date": when},
    )
    return redirect("stations:workspace_files", space.pk)
