from django.urls import include, path

from climpact_web.stations import (
    views,
    views_add,
    views_copy,
    views_downloads,
    views_files,
    views_find,
    views_import,
    views_indices,
    views_sector,
    views_workspace,
    views_workspace_file,
)

app_name = "stations"

# A station's pages (#256): ``/w/<workspace>/<station slug>/…``. Its sections are Quality
# ``quality``, Indices ``indices`` (``indices/<key>`` an index's page) and Files
# ``downloads``; ``setup`` is the station's setup page (the New station page of #201), for
# a new file that needs new details, and ``load`` the first visit's details' old address.
# ``inputs/<key>`` is a sheet of the Inputs panel as a page: the file, the station, the
# base period, the thresholds and the index settings (#198, #199); ``copy`` is Copy to
# workspace… (#241). The station's own address opens the furthest section reached;
# ``recalculate`` is "Recalculate" on out-of-date results (and on GET the Index settings
# sheet over Indices). The URL names keep the names they had under ``/station/<id>/``:
# ``results`` is Indices and ``result`` an index's page.
station_patterns = [
    path("", views.station_home, name="station"),
    path("setup", views.new_station, name="setup"),
    path("setup/validate", views.validate, name="validate"),
    path("load", views.load, name="load"),
    path("inputs/progress", views.inputs_progress, name="inputs_progress"),
    path("undo", views.undo, name="undo"),
    path("inputs/<slug:key>", views.edit_input, name="edit_input"),
    path("series.csv", views.series, name="series"),
    path("delete", views.delete, name="delete"),
    path("copy", views_copy.copy, name="copy"),
    path("quality", views.qc, name="qc"),
    path("quality/progress", views.qc_progress, name="qc_progress"),
    path("quality/checks/<slug:check>", views.qc_table, name="qc_table"),
    path("quality/continue", views.qc_continue, name="qc_continue"),
    path("quality/flagged.csv", views.qc_flagged, name="qc_flagged"),
    # Indices and the index pages (#78, #236): stations/views_indices.py. ``progress`` comes
    # before ``<key>``; no index has that name.
    path("indices", views_indices.results, name="results"),
    path("indices/progress", views_indices.results_progress, name="results_progress"),
    path("indices/<str:key>", views_indices.result, name="result"),
    path("recalculate", views_indices.indices, name="recalculate"),
    path("settings/validate", views_indices.indices_validate, name="indices_validate"),
    # Sector data (#90): stations/views_sector.py.
    path("sector", views_sector.sector, name="sector"),
    path("sector/progress", views_sector.sector_progress, name="sector_progress"),
    # Files (#79): stations/views_downloads.py.
    path("downloads", views_downloads.downloads, name="downloads"),
    # The station's folder as a zip with its provenance file (#239): stations/views_files.py.
    path("zip", views_files.station_zip, name="station_zip"),
    # Its methods text and references (#414): stations/methods.py.
    *[
        path(f"downloads/{name}", views_files.station_methods, {"what": what}, f"station_{what}")
        for what, (name, _type) in views_files.METHODS_FILES.items()
    ],
]

# ``/station/`` (the upload page before #201), ``/station/new`` (New station, #201) and
# ``/station/sample`` lead to Add stations (#233), which replaced them; their forms went
# with #271. The sample files keep their ``/station/`` addresses, and ``validate_new``
# checks the workspace's base period sheet as it is typed. Any other
# ``/station/<id>/…`` address, from before #256, redirects to the station's new one while
# the station is kept (``views.old_station_url``).
urlpatterns = [
    # Add stations (#233): start a workspace, or add stations to one; the files dropped
    # wait under ``/w/<id>/add/<files>/`` to be reviewed and added (stations/views_add.py).
    path("add/", views_add.start, name="add"),
    path("add/sample", views_add.sample, name="add_sample"),
    path("add/sample-batch", views_add.sample_batch, name="add_sample_batch"),
    path("w/<uuid:workspace_id>/add/", views_add.add_to, name="add_to"),
    path("w/<uuid:workspace_id>/add/<uuid:run_id>/", views_add.review_page, name="add_review"),
    path("w/<uuid:workspace_id>/add/<uuid:run_id>/check", views_add.add_check, name="add_check"),
    # Find a station (#399): stations/views_find.py. ``…/get`` is what downloads.
    path("add/find", views_find.find, name="find"),
    path("add/find/get", views_find.get, name="find_get"),
    path("w/<uuid:workspace_id>/add/find", views_find.find, name="find_to"),
    path("w/<uuid:workspace_id>/add/find/get", views_find.get, name="find_get_to"),
    path("w/<uuid:workspace_id>/add/<uuid:run_id>/find", views_find.find, name="find_run"),
    path("w/<uuid:workspace_id>/add/<uuid:run_id>/find/get", views_find.get, name="find_get_run"),
    # The columns of files in other formats (#396): stations/views_import.py.
    path(
        "w/<uuid:workspace_id>/add/<uuid:run_id>/columns",
        views_import.start,
        name="columns_start",
    ),
    path(
        "w/<uuid:workspace_id>/add/<uuid:run_id>/columns/<slug:key>",
        views_import.columns,
        name="columns",
    ),
    path(
        "w/<uuid:workspace_id>/add/<uuid:run_id>/columns/<slug:key>/files.zip",
        views_import.columns_zip,
        name="columns_zip",
    ),
    path("station/", views.upload, name="upload"),
    path("station/new", views.upload, name="new"),
    path("station/validate", views.validate, name="validate_new"),
    path("station/sample", views.upload, name="sample"),
    path("station/sample.txt", views.sample_file, name="sample_file"),
    path("station/sample-sector.csv", views_sector.sector_sample, name="sector_sample"),
    path("station/<uuid:station_id>/", views.old_station_url),
    path("station/<uuid:station_id>/<path:rest>", views.old_station_url),
    # The workspace (#256): its one station, or its overview (#234) with the overview's
    # progress, Rename, Workspace settings and Undo (stations/views_workspace.py). Its
    # batch (``/w/<id>/batch/…``, batch/urls.py) is included before these.
    # Workspaces (#242): every workspace of this browser, which replaced "Your
    # calculations"; Delete a workspace (#274 shares it on the workspace's Files).
    path("w/", views_workspace.workspaces_page, name="workspaces"),
    # The workspace file (#240): Open a workspace file, and Save file on each row.
    path("w/open/", views_workspace_file.open_file, name="workspace_open"),
    path(
        "w/<uuid:workspace_id>/workspace.zip",
        views_workspace_file.save,
        name="workspace_file",
    ),
    path("w/<uuid:workspace_id>/", views_workspace.workspace_page, name="workspace"),
    path("w/<uuid:workspace_id>/delete", views_workspace.delete_workspace, name="workspace_delete"),
    # "Keep 7 more days" on the workspace's Files (#274; hosted, where workspaces expire).
    path("w/<uuid:workspace_id>/keep", views_workspace.keep, name="workspace_keep"),
    path(
        "w/<uuid:workspace_id>/progress",
        views_workspace.workspace_progress,
        name="workspace_progress",
    ),
    path("w/<uuid:workspace_id>/rename", views_workspace.rename, name="workspace_rename"),
    path(
        "w/<uuid:workspace_id>/settings/",
        views_workspace.settings_page,
        name="workspace_settings",
    ),
    # A change to break detection's progress, and its station history file read when
    # chosen (#367); before the settings' own pages, whose key would take "progress".
    path(
        "w/<uuid:workspace_id>/settings/progress",
        views_workspace.settings_progress,
        name="workspace_settings_progress",
    ),
    path(
        "w/<uuid:workspace_id>/settings/breaks/history",
        views_workspace.break_history,
        name="workspace_break_history",
    ),
    path(
        "w/<uuid:workspace_id>/settings/<slug:key>",
        views_workspace.setting,
        name="workspace_setting",
    ),
    path("w/<uuid:workspace_id>/undo", views_workspace.undo, name="workspace_undo"),
    # Compare an index (#238): the trend grid and its CSV.
    path("w/<uuid:workspace_id>/compare/", views_workspace.compare_page, name="workspace_compare"),
    path(
        "w/<uuid:workspace_id>/compare/trends.csv",
        views_workspace.compare_csv,
        name="workspace_compare_csv",
    ),
    # The map of the trends (#412), as a file.
    path(
        "w/<uuid:workspace_id>/compare/<str:code>/map.<str:kind>",
        views_workspace.trend_map_file,
        name="workspace_trend_map",
    ),
    # The trend table (#415): the grid as a table for a paper, and its files.
    path("w/<uuid:workspace_id>/compare/table", views_workspace.table_page, name="workspace_table"),
    path(
        "w/<uuid:workspace_id>/compare/table.<str:kind>",
        views_workspace.table_file,
        name="workspace_table_file",
    ),
    # A figure for a paper (#413): panels at a journal's size, and its files.
    path(
        "w/<uuid:workspace_id>/compare/figure", views_workspace.figure_page, name="workspace_figure"
    ),
    path(
        "w/<uuid:workspace_id>/compare/figure.<str:kind>",
        views_workspace.figure_file,
        name="workspace_figure_file",
    ),
    # Overlay the series (#276): an index's series at every station, and its CSV.
    path(
        "w/<uuid:workspace_id>/compare/<str:code>/overlay",
        views_workspace.overlay_page,
        name="workspace_overlay",
    ),
    path(
        "w/<uuid:workspace_id>/compare/<str:code>/indices.csv",
        views_workspace.overlay_csv,
        name="workspace_overlay_csv",
    ),
    # The workspace's Files (#239): stations/views_files.py.
    path("w/<uuid:workspace_id>/files/", views_files.files_page, name="workspace_files"),
    path(
        "w/<uuid:workspace_id>/files/everything.zip",
        views_files.download,
        {"what": "everything"},
        name="workspace_everything",
    ),
    path(
        "w/<uuid:workspace_id>/files/trends.csv",
        views_files.download,
        {"what": "trends"},
        name="workspace_trends",
    ),
    path(
        "w/<uuid:workspace_id>/files/indices.csv",
        views_files.download,
        {"what": "indices"},
        name="workspace_indices",
    ),
    *[
        path(
            f"w/<uuid:workspace_id>/files/{name}",
            views_files.workspace_methods,
            {"what": what},
            f"workspace_{what}",
        )
        for what, (name, _type) in views_files.METHODS_FILES.items()
    ],
    path("w/<uuid:workspace_id>/<slug:slug>/", include(station_patterns)),
]
