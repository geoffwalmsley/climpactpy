"""The workspace migration (#231), checked on whichever database Django is connected to:
SQLite in ``test_workspace.py``, Postgres in ``test_queue_postgres.py`` (run there in a
subprocess with that database's settings).

:func:`check` migrates the stations and batch apps back to before #231, makes an analysis
and a batch as the code before it did, with a job each, migrates forward, and checks that
the analysis and batch are dropped (the maintainer's decision on #231) while their jobs
stay, and that the new models work: a new station makes a workspace of one with a slug, a
new batch a workspace of its own, and JSON lookups on the workspace's settings work. It
leaves the database fully migrated.

:func:`check` also runs #254's migration from #253's models: a station's base period,
thresholds and the settings of its latest run move onto its workspace; and #255's: a
batch's base period moves onto its workspace, and back when reversed.

:func:`check` ends with a rollback (#452): the code of the previous release adds a row of
each of its models to the fully migrated database.
"""

from __future__ import annotations

BEFORE = [("stations", "0005_backfill_workspace_inputs"), ("batch", "0001_initial")]


def check(media_root) -> None:
    from django.core.management import call_command
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    call_command("migrate", "batch", "0001", verbosity=0)
    call_command("migrate", "stations", "0005", verbosity=0)
    old = MigrationExecutor(connection).loader.project_state(BEFORE).apps
    Analysis, Batch = (
        old.get_model("stations", "StationAnalysis"),
        old.get_model("batch", "BatchRun"),
    )
    Job = old.get_model("jobs", "Job")
    run = Job.objects.create(kind="station", owner="t", status="succeeded")
    batch_job = Job.objects.create(kind="batch", owner="t", status="succeeded")
    Analysis.objects.create(owner="t", station_name="Testville", indices_job=run)
    Batch.objects.create(owner="t", metadata_name="metadata.txt", job=batch_job)

    call_command("migrate", verbosity=0)

    from climpact_web.batch.models import BatchRun
    from climpact_web.jobs.models import Job as NewJob
    from climpact_web.stations.models import Station, Workspace

    assert not BatchRun.objects.exists() and not Station.objects.exists()
    assert NewJob.objects.filter(pk__in=[run.pk, batch_job.pk]).count() == 2

    station = Station.objects.create(owner="t", station_name="Sydney Observatory Hill")
    assert station.slug == "sydney-observatory-hill"
    assert station.workspace.owner == "t" and station.workspace.display_name == str(station)
    batch = BatchRun.objects.create(owner="t", metadata_name="metadata.txt")
    assert batch.workspace_id != station.workspace_id
    Workspace.objects.filter(pk=station.workspace_id).update(qc_params={"jump": 25.0})
    assert Workspace.objects.filter(qc_params__jump=25.0).count() == 1

    check_settings_move()
    check_batch_base_period()
    check_previous_release_adds_rows()


def check_settings_move() -> None:
    """#254: the settings a station kept under #253 are its workspace's after 0007."""
    from django.core.management import call_command
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    call_command("migrate", "stations", "0006", verbosity=0)
    old = (
        MigrationExecutor(connection)
        .loader.project_state([("stations", "0006_workspace_station")])
        .apps
    )
    Station, Workspace, Job = (
        old.get_model("stations", "Station"),
        old.get_model("stations", "Workspace"),
        old.get_model("jobs", "Job"),
    )
    run = Job.objects.create(
        kind="station",
        owner="t",
        status="succeeded",
        params={"params": {"wsdi_days": 3}, "plot_title": "Mine", "plots": False},
    )
    space = Workspace.objects.create(owner="t")
    Station.objects.create(
        workspace=space,
        slug="moved",
        owner="t",
        base_start=1981,
        base_end=2010,
        qc_params={"jump": 25.0},
        indices_job=run,
    )

    call_command("migrate", verbosity=0)

    from climpact_web.stations.models import Workspace as NewWorkspace

    moved = NewWorkspace.objects.get(pk=space.pk)
    assert (moved.base_start, moved.base_end) == (1981, 2010)
    assert moved.qc_params == {"jump": 25.0}
    assert moved.index_settings == {
        "params": {"wsdi_days": 3},
        "plot_title": "Mine",
        "plots": False,
        "zip": True,
        "report": True,
    }
    assert moved.undo == {}


BATCH_0002 = [("batch", "0002_workspace")]  # with the stations app's latest migration


def check_batch_base_period() -> None:
    """#255: a batch's base period is its workspace's after batch 0003, and the batch's
    again when the migration is reversed."""
    from django.core.management import call_command
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    call_command("migrate", "batch", "0002", verbosity=0)
    # The stations app stays migrated (0008 added a column, #365): its latest state.
    loader = MigrationExecutor(connection).loader
    state = BATCH_0002 + loader.graph.leaf_nodes("stations")
    old = loader.project_state(state).apps
    Batch, Workspace = old.get_model("batch", "BatchRun"), old.get_model("stations", "Workspace")
    space = Workspace.objects.create(owner="t")
    batch = Batch.objects.create(workspace=space, owner="t", base_start=1981, base_end=2010)

    call_command("migrate", verbosity=0)

    from climpact_web.stations.models import Workspace as NewWorkspace

    moved = NewWorkspace.objects.get(pk=space.pk)
    assert (moved.base_start, moved.base_end) == (1981, 2010)
    NewWorkspace.objects.filter(pk=space.pk).update(base_start=1991)
    call_command("migrate", "batch", "0002", verbosity=0)
    back = (MigrationExecutor(connection).loader.project_state(state).apps).get_model(
        "batch", "BatchRun"
    )
    assert back.objects.get(pk=batch.pk).base_start == 1991
    call_command("migrate", verbosity=0)


# The latest release and its last migrations: what a failed deploy goes back to. The pull
# request for a release sets both (test_workspace.py fails until it does).
PREVIOUS_RELEASE = "0.4.0"
PREVIOUS_MIGRATIONS = {
    "batch": "0003_batch_fills_workspace",
    "gridded": "0003_gridded_run_next",
    "jobs": "0004_workspace_settings",
    "stations": "0011_usage_counts",
}


def latest_migrations() -> dict[str, str]:
    """The last migration of each app of ours."""
    from django.apps import apps
    from django.db.migrations.loader import MigrationLoader

    leaves = dict(MigrationLoader(None).graph.leaf_nodes())
    ours = {a.label for a in apps.get_app_configs() if a.name.startswith("climpact_web.")}
    return {app: name for app, name in sorted(leaves.items()) if app in ours}


def check_previous_release_adds_rows() -> None:
    """#452, #457: ``deploy/update.sh`` rolls back to the previous release without undoing the
    migrations, so its code must be able to add a row to each of its models, which today's
    code can read. A column added since needs a default in the database."""
    from django.apps import apps
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    state = MigrationExecutor(connection).loader.project_state(list(PREVIOUS_MIGRATIONS.items()))
    models = [m for m in state.apps.get_models() if m._meta.app_label in PREVIOUS_MIGRATIONS]
    assert len(models) >= 7  # Job, JobStart, Worker, Workspace, Station and the two runs
    for old in models:
        row = add_row(old)
        apps.get_model(old._meta.label).objects.get(pk=row.pk)


def add_row(model):
    """A row with only the values the model requires."""
    from django.db.models import (
        NOT_PROVIDED,
        CharField,
        DateField,
        DateTimeField,
        IntegerField,
    )
    from django.utils import timezone

    values = {}
    for field in model._meta.concrete_fields:
        optional = field.null or field.blank or field.has_default() or field.primary_key
        if optional or field.db_default is not NOT_PROVIDED:
            continue
        if field.is_relation:
            values[field.name] = add_row(field.related_model)
        elif isinstance(field, DateTimeField):
            values[field.name] = timezone.now()
        elif isinstance(field, DateField):
            values[field.name] = timezone.now().date()
        elif isinstance(field, IntegerField):
            values[field.name] = 1
        else:
            assert isinstance(field, CharField), f"no value for {model.__name__}.{field.name}"
            values[field.name] = "x"
    return model.objects.create(**values)
