"""The hosted site's weekly totals (#379, ``stations/usage.py``): what is counted, once for
each workspace; what never is (the sample data, a site without the setting, a local install);
that counting can't break a page or a job; the command that prints them; and the help, which
says so only while it is on."""

import csv
import datetime as dt
import io
from dataclasses import replace

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.test.utils import CaptureQueriesContext
from test_add_stations import review_url, stage
from test_batch import media, run_worker, station  # noqa: F401
from test_batch_workspace import finished_batch
from test_workspace_added import run_all

from climpact_web.batch.models import BatchRun
from climpact_web.batch.views import sample_files
from climpact_web.jobs.models import Job, Status
from climpact_web.jobs.registry import RUNNERS
from climpact_web.stations import usage
from climpact_web.stations.models import Station, UsageCount, Workspace, file_digest

# Real transactions, as the counting waits for the caller's to be committed.
pytestmark = pytest.mark.django_db(transaction=True)

MONDAY = dt.date(2026, 12, 28)  # of the ISO week 2026-W53, which ends in January


class Clock:
    today = MONDAY


@pytest.fixture
def clock(monkeypatch):
    monkeypatch.setattr(usage, "_today", lambda: Clock.today)
    monkeypatch.setattr(Clock, "today", MONDAY)
    return Clock


@pytest.fixture
def counting(settings, clock):
    """The hosted site with counting on, without its limits."""
    settings.IS_HOSTED = settings.USAGE_COUNTS = True
    settings.WORKSPACE_EXPIRY = True
    settings.MIN_FREE_DISK_GB = 0
    settings.MAX_ACTIVE_JOBS_PER_IP = settings.MAX_DAILY_JOBS_PER_IP = 0
    settings.MAX_QUEUED_JOBS = 0
    settings.SPECULATIVE_MAX_QUEUED = 100
    return settings


@pytest.fixture(autouse=True)
def without_plots(monkeypatch):
    """The runs draw nothing, which is most of their time."""
    for kind in ("station", "batch"):
        runner = RUNNERS[kind]

        def quick(ctx, runner=runner):
            return runner(replace(ctx, params={**ctx.params, "plots": False, "report": False}))

        monkeypatch.setitem(RUNNERS, kind, quick)


def totals() -> dict[str, int]:
    """The counts of every week, ``unread`` by problem."""
    out = {}
    for row in UsageCount.objects.all():
        key = f"{row.measure}:{row.problem}" if row.problem else row.measure
        out[key] = out.get(key, 0) + row.count
    return out


def add(client, url="/add/", **files):
    """Add the files as stations; returns their workspace."""
    run = stage(client, url=url, **files)
    data = {"intent": "add"}
    for i, name in enumerate(files):
        data |= {
            f"file-{i}": name.replace("__", "."),
            f"name-{i}": f"Place {name.partition('__')[0]}",
            f"lat-{i}": "-30",
            f"lon-{i}": "150",
        }
    response = client.post(review_url(run), data)
    assert response.status_code == 302, response.content.decode()[:3000]
    return Workspace.objects.get(pk=run.workspace_id)


def results_file(analysis) -> str:
    job = Station.objects.get(pk=analysis.pk).indices_job
    return f"/jobs/{job.pk}/files/{job.result['files'][0]}"


def download(client, url):
    response = client.get(url)
    assert response.status_code == 200, url
    b"".join(response.streaming_content) if response.streaming else response.content


# ---- what is counted -----------------------------------------------------------------------


def test_one_station_from_file_to_download(client, counting):
    space = add(client, a__txt=station())
    a = space.stations.get()
    assert totals() == {"stations": 1}
    run_all()  # the checks, and the speculative run, which nobody has asked for
    a.refresh_from_db()
    assert a.indices_job.status == Status.SUCCEEDED and a.indices_job.is_speculative
    assert totals() == {"stations": 1}

    client.post(a.url("qc_continue"))  # "See results"
    assert totals() == {"stations": 1, "calculated": 1}
    client.get(a.url("results"))
    client.get(a.url("downloads"))
    client.head(results_file(a))
    assert "downloaded" not in totals()
    download(client, results_file(a))
    assert totals() == {"stations": 1, "calculated": 1, "downloaded": 1}

    # Each once, whatever comes after.
    download(client, results_file(a))
    client.post(a.url("edit_input", "base-period"), {"base_start": 2000, "base_end": 2001})
    run_all()
    client.post(a.url("qc_continue"))
    assert totals() == {"stations": 1, "calculated": 1, "downloaded": 1}


def test_a_run_asked_for_before_it_has_finished(client, counting):
    a = add(client, a__txt=station()).stations.get()
    assert run_worker().kind == "qc"
    client.post(a.url("qc_continue"))
    assert "calculated" not in totals()
    assert run_worker().kind == "station"
    assert totals()["calculated"] == 1


def test_several_stations_are_one_workspace(client, counting):
    space = add(client, a__txt=station(), b__txt=station(seed=2))
    assert totals() == {"stations": 2}
    run_all()
    assert totals() == {"stations": 2, "calculated": 1}
    download(client, f"/w/{space.pk}/files/trends.csv")
    download(client, f"/w/{space.pk}/files/everything.zip")
    download(client, f"/w/{space.pk}/compare/trends.csv")
    assert totals() == {"stations": 2, "calculated": 1, "downloaded": 1}


def test_a_batch_whose_stations_all_failed_has_no_index(client, counting):
    finished_batch(client, bad=["a", "b"])
    assert "calculated" not in totals()


@pytest.mark.parametrize("what", ["compare/trends.csv", "files/indices.csv", "a/zip"])
def test_every_way_to_take_results_away(client, counting, what):
    space = finished_batch(client, "a", "b").workspace
    client.get(f"/w/{space.pk}/")
    download(client, f"/w/{space.pk}/{what}")
    assert totals()["downloaded"] == 1


def test_the_flagged_values_are_results(client, counting):
    a = add(client, a__txt=station()).stations.get()
    run_all()
    download(client, a.url("series"))  # the data, not a result
    assert "downloaded" not in totals()
    download(client, a.url("qc_flagged"))
    assert totals()["downloaded"] == 1


def test_the_sample_data_never_count(client, counting, clock):
    client.post("/add/sample", {"show": "indices"})
    a = Station.objects.get()
    client.post("/add/sample-batch")
    run_all()
    download(client, results_file(a))
    # The sample file sent as one's own, under another name.
    b = add(client, mine__txt=sample_files().popitem()[1]).stations.get()
    run_all()
    client.post(b.url("qc_continue"))
    clock.today += dt.timedelta(days=1)
    for one in (a, b):
        client.post(f"/w/{one.workspace_id}/rename", {"name": "Mine"})
    assert Job.objects.filter(kind="station", status=Status.SUCCEEDED).count() == 2
    assert totals() == {}
    assert not Workspace.objects.exclude(usage_first_day=None).exists()


def test_a_station_beside_the_sample_counts_by_itself(client, counting):
    client.post("/add/sample")
    sample = Station.objects.get()
    space = add(client, url=f"/w/{sample.workspace_id}/add/", a__txt=station())
    assert totals() == {"stations": 1}
    run_all()
    assert totals() == {"stations": 1, "calculated": 1}
    download(client, results_file(sample))
    assert "downloaded" not in totals()
    download(client, results_file(space.stations.exclude(pk=sample.pk).get()))
    assert totals()["downloaded"] == 1


def test_one_file_of_a_batch_is_its_stations(client, counting):
    """The sample's file in a batch with one's own is still the sample's."""
    space = add(client, a__txt=station(), b__txt=sample_files().popitem()[1])
    assert totals() == {"stations": 1}
    run_all()
    client.get(f"/w/{space.pk}/")
    job = BatchRun.objects.get(workspace=space).job
    zips = {s["name"]: s["zip"] for s in job.result["stations"]}
    download(client, f"/jobs/{job.pk}/files/{zips['b']}")
    assert "downloaded" not in totals()
    download(client, f"/jobs/{job.pk}/files/{zips['a']}")
    assert totals()["downloaded"] == 1


def test_a_public_record_is_an_analysis_but_not_a_file_of_ones_own(counting):
    digest = file_digest("a record")
    job = Job.objects.create(kind="station", owner="t", status=Status.SUCCEEDED)
    public = Station.objects.create(
        owner="t",
        file_hash=digest,
        indices_job=job,
        origin={"archive": {"sha256": digest, "source": {"station": "ASN00066062"}}},
    )
    usage.stations_added([public])
    assert totals() == {}
    usage.calculated(job)
    usage.job_file_downloaded(job, "x.csv")
    assert totals() == {"calculated": 1, "downloaded": 1}


def test_explore_is_no_workspace(counting):
    job = Job.objects.create(kind="explore-station", owner="t", status=Status.SUCCEEDED)
    usage.calculated(job)
    usage.job_file_downloaded(job, "summary.json")
    assert totals() == {}


def test_changed_on_two_days(client, counting, clock):
    space = add(client, a__txt=station())
    a = space.stations.get()
    rename, keep = f"/w/{space.pk}/rename", f"/w/{space.pk}/keep"
    assert client.post(rename, {"name": "One"}).status_code == 302
    assert "returned" not in totals()
    space.refresh_from_db()
    assert space.usage_first_day == MONDAY

    clock.today = MONDAY + dt.timedelta(days=2)
    run_all()
    client.get(a.url("qc"))
    assert client.post(keep).status_code == 302  # only moves the date it is deleted
    assert client.post(rename, {"name": "x" * 101}).status_code == 200  # refused
    assert client.post(a.url("indices_validate"), {"group": "x"}).status_code == 400
    assert "returned" not in totals()
    client.post(rename, {"name": "Two"})
    assert totals()["returned"] == 1
    clock.today = MONDAY + dt.timedelta(days=4)
    client.post(rename, {"name": "Three"})
    assert totals()["returned"] == 1


def test_opening_a_finished_batch_the_next_day_changes_nothing(client, counting, clock):
    space = add(client, a__txt=station(), b__txt=station(seed=2))
    run_all()
    clock.today += dt.timedelta(days=1)
    before = Workspace.objects.get(pk=space.pk).updated_at
    client.get(f"/w/{space.pk}/")  # records how the run went, which moves updated_at
    assert Workspace.objects.get(pk=space.pk).updated_at > before
    assert "returned" not in totals()


def test_another_visitors_workspace_is_not_theirs_to_change(client, counting, clock):
    from django.test import Client

    space = add(client, a__txt=station())
    clock.today += dt.timedelta(days=1)
    assert Client().post(f"/w/{space.pk}/rename", {"name": "Mine"}).status_code == 404
    assert "returned" not in totals()


def test_copies_and_saved_workspaces_start_at_once(client, counting, clock):
    """Their form's address names another workspace, or none."""
    first = add(client, a__txt=station())
    a = first.stations.get()
    run_all()
    assert client.post(a.url("copy"), {"target": "new"}).status_code == 302
    copy = Workspace.objects.exclude(pk=first.pk).get()
    assert copy.usage_first_day == MONDAY
    assert totals() == {"stations": 1}  # a copy is no new file
    saved = client.get(f"/w/{first.pk}/workspace.zip")
    data = b"".join(saved.streaming_content)
    assert "downloaded" not in totals()  # the user's own files and settings, not results
    client.post("/w/open/", {"file": SimpleUploadedFile("climpact_workspace.zip", data)})
    opened = Workspace.objects.exclude(pk__in=[first.pk, copy.pk]).get()
    assert opened.usage_first_day == MONDAY


@pytest.mark.parametrize(
    "name, data, problem",
    [
        ("a.txt", "", "empty"),
        ("a.txt", b"\x00\x01\x02", "not_text"),
        ("a.txt", "year month day prcp tmax tmin\n", "no_data"),
        ("a.txt", station() + "2003 1 1 0.0 20\n", "columns"),
        ("a.txt", station() + "2003 1 1 0.0 20 warm\n", "not_number"),
        ("a.txt", station() + "1999 1 1 0.0 20 10\n", "bad_dates"),
        ("a.xls", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600, "old_excel"),
        ("a.zip", b"PK\x03\x04 not a zip", "damaged"),
    ],
)
def test_a_file_that_cannot_be_read(client, counting, name, data, problem):
    raw = data.encode() if isinstance(data, str) else data
    client.post("/add/", {"files": [SimpleUploadedFile(name, raw)]})
    assert totals() == {f"unread:{problem}": 1}


def test_files_that_cannot_be_read_are_counted_each_time(client, counting):
    bad = station() + "2003 1 1 0.0 20\n"
    run = stage(client, a__txt=station(), b__txt=bad, c__txt=bad)
    assert totals() == {"unread:columns": 2}
    client.get(review_url(run))
    client.post(review_url(run), {"intent": "check"})
    assert totals() == {"unread:columns": 2}
    files = [SimpleUploadedFile("b.txt", bad.encode())]
    client.post(review_url(run), {"intent": "files", "files": files})
    assert totals() == {"unread:columns": 3}


# ---- what is kept ----------------------------------------------------------------------------


def test_a_total_is_a_week_a_measure_and_a_count(client, counting, clock):
    columns = [f.attname for f in UsageCount._meta.concrete_fields]
    assert columns == ["week", "measure", "problem", "count"]
    space = add(client, a__txt=station())
    clock.today = dt.date(2027, 1, 3)  # the Sunday of the same week
    add(client, b__txt=station(seed=1))
    clock.today = dt.date(2027, 1, 4)
    add(client, c__txt=station(seed=2))
    rows = UsageCount.objects.filter(measure="stations").order_by("week")
    assert [(r.week, r.count) for r in rows] == [(MONDAY, 2), (dt.date(2027, 1, 4), 1)]
    # The marks go with the workspace, and the totals stay.
    before = totals()
    client.post(f"/w/{space.pk}/delete")
    assert not Workspace.objects.filter(pk=space.pk).exists() and totals() == before


def test_saving_a_workspace_read_before_leaves_its_marks(counting):
    space = Workspace.objects.create(owner="t")
    Workspace.objects.filter(pk=space.pk).update(usage_calculated=True, usage_first_day=MONDAY)
    space.name = "Mine"
    space.save()
    space.refresh_from_db()
    assert space.name == "Mine" and space.usage_calculated and space.usage_first_day == MONDAY


# ---- never in the way ------------------------------------------------------------------------


def break_counting(monkeypatch, how):
    def broken(*args, **kwargs):
        if how == "database":
            with connection.cursor() as cursor:
                cursor.execute("SELECT * FROM no_such_table")
        raise RuntimeError("no")

    monkeypatch.setattr(usage, "_add", broken)


@pytest.mark.parametrize("how", ["database", "code"])
def test_a_failure_to_count_breaks_nothing(client, counting, monkeypatch, caplog, how):
    break_counting(monkeypatch, how)
    a = add(client, a__txt=station()).stations.get()
    run_all()
    assert client.post(a.url("qc_continue"))["Location"] == a.url("results")
    download(client, results_file(a))
    a.refresh_from_db()
    assert a.indices_job.status == Status.SUCCEEDED
    assert not a.workspace.usage_calculated  # the mark is undone with the count
    assert "Usage was not counted (stations_added)" in caplog.text
    assert "Usage was not counted (calculated)" in caplog.text


def test_a_failure_leaves_the_callers_transaction_alone(counting, monkeypatch):
    break_counting(monkeypatch, "database")
    with transaction.atomic():
        usage.not_read(["columns"])
        space = Workspace.objects.create(owner="t")
    assert Workspace.objects.filter(pk=space.pk).exists()


def test_what_is_rolled_back_is_not_counted(counting):
    with pytest.raises(DatabaseError), transaction.atomic():
        usage.not_read(["columns"])
        raise DatabaseError
    assert totals() == {}


# ---- off ---------------------------------------------------------------------------------------


@pytest.fixture(params=["local", "local with the setting", "hosted without it"])
def off(request, counting):
    counting.IS_HOSTED = request.param.startswith("hosted")
    counting.USAGE_COUNTS = request.param == "local with the setting"
    return counting


def test_off_does_nothing_at_all(client, off, clock):
    """Nothing in local mode, ever, nor on a hosted site that has not turned it on."""
    with CaptureQueriesContext(connection) as queries:
        stage(client, bad__txt="1 2 3\n")
        a = add(client, a__txt=station()).stations.get()
        run_all()
        client.post(a.url("qc_continue"))
        download(client, results_file(a))
        clock.today += dt.timedelta(days=1)
        client.post(f"/w/{a.workspace_id}/rename", {"name": "Two"})
    made = [q["sql"] for q in queries if not q["sql"].startswith(("SELECT", "INSERT"))]
    assert made and not any("usage_" in sql for sql in made)
    assert not any("stations_usagecount" in q["sql"] for q in queries)
    assert not UsageCount.objects.exists()
    space = Workspace.objects.get(pk=a.workspace_id)
    assert space.usage_first_day is None
    assert not (space.usage_returned or space.usage_calculated or space.usage_downloaded)


def test_off_returns_before_the_database(client, off, django_assert_num_queries):
    a = add(client, a__txt=station()).stations.get()
    run_all()
    job = Station.objects.get(pk=a.pk).indices_job
    with django_assert_num_queries(0):
        usage.calculated(job)
        usage.changed(a.workspace_id)
        usage.stations_added([a])
        usage.not_read(["columns"])
        usage.downloaded([a])
        usage.job_file_downloaded(job, "x.csv")


# ---- the command -------------------------------------------------------------------------------


def printed(*args) -> tuple[str, str]:
    out, err = io.StringIO(), io.StringIO()
    call_command("usage", *args, stdout=out, stderr=err)
    return out.getvalue(), err.getvalue()


@pytest.fixture
def some(counting):
    for week, measure, problem, count in [
        (MONDAY, "unread", "columns", 12),
        (MONDAY, "unread", "bad_dates", 4),
        (MONDAY, "calculated", "", 5),
        (dt.date(2026, 12, 21), "stations", "", 1),
    ]:
        UsageCount.objects.create(week=week, measure=measure, problem=problem, count=count)


def test_the_command_prints_a_table(some):
    out, err = printed()
    assert err == ""
    assert [" ".join(line.split()) for line in out.splitlines()] == [
        "Week Measure Problem Count",
        "2026-W52 Stations added from people's own files < 5",
        "2026-W53 Workspaces with their first calculated indices 5",
        "2026-W53 Files that could not be read bad_dates < 5",
        "2026-W53 Files that could not be read columns 12",
    ]
    assert len({len(line) for line in out.splitlines()}) == 1  # aligned


def test_the_command_prints_csv(some):
    rows = list(csv.reader(io.StringIO(printed("--csv")[0])))
    assert rows[0] == ["Week", "Measure", "Problem", "Count"]
    assert rows[1] == ["2026-W52", "Stations added from people's own files", "", "< 5"]
    assert rows[-1] == ["2026-W53", "Files that could not be read", "columns", "12"]


def test_the_command_says_when_nothing_is_counted(settings, some, django_assert_num_queries):
    settings.USAGE_COUNTS = False
    out, err = printed()
    assert "Counting is off (CLIMPACT_WEB_USAGE_COUNTS)." in err and "2026-W53" in out
    settings.IS_HOSTED = False
    with django_assert_num_queries(0):
        out, err = printed()
    assert out == "" and "Nothing is counted on your own computer." in err
    settings.IS_HOSTED = settings.USAGE_COUNTS = True
    UsageCount.objects.all().delete()
    assert printed()[0] == "Nothing has been counted yet.\n"


# ---- the help ------------------------------------------------------------------------------------


def test_the_help_says_what_is_counted_only_while_it_is(client, settings):
    def page():
        html = client.get("/help/faq/").content.decode()
        assert "usage-counts" not in html and "Where is my data kept?" in html
        return "This site counts a few things" in html

    assert not page()
    settings.USAGE_COUNTS = True
    assert not page()  # a local install
    settings.IS_HOSTED = True
    assert page()
    assert "This site counts" in client.get("/help/search/?q=counts+totals").content.decode()
    settings.USAGE_COUNTS = False
    assert not page()
