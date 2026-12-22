"""Station records from NOAA (#398): the jobs that download, what is kept, the limits, and
the functions that the pages use. NOAA is a server on this computer; no test uses the network."""

import datetime as dt
import errno
import http.server
import json
import os
import shutil
import threading
import time
from pathlib import Path

import pytest
from django.contrib.sessions.backends.db import SessionStore
from django.test import Client
from django.utils import timezone

from climpact.sources import ghcn
from climpact_web.archive import cache, runners, service
from climpact_web.core import limits
from climpact_web.jobs.models import Job, JobStart, Status
from climpact_web.jobs.registry import DOWNLOADS
from climpact_web.jobs.retention import purge_expired
from climpact_web.jobs.views import OWNER_KEY
from climpact_web.jobs.worker import JobWorker, claim, run_job

IDS = [f"UKE000000{n:02d}" for n in range(12)]
OXFORD = "UK000056225"
OXFORD_CSV = Path(__file__).parents[2] / "climpact" / "tests" / "data" / "ghcn_oxford.csv"


def record(station_id: str) -> str:
    """Ten days of January 1990 without the third day's rain."""
    rows = [
        f'"{station_id}","1990-01-{day:02d}","51.7","-1.2","63.0","TOWN {station_id[-2:]}, UK",'
        f'"{"" if day == 3 else 12}",",,E","{100 + day}",",,E","{50 - day}",",,E"'
        for day in range(1, 11)
    ]
    header = "STATION,DATE,LATITUDE,LONGITUDE,ELEVATION,NAME"
    for element in ("PRCP", "TMAX", "TMIN"):
        header += f",{element},{element}_ATTRIBUTES"
    return "\n".join([header, *rows]) + "\n"


def lists() -> dict[str, str]:
    names = {i: f"TOWN {i[-2:]}" for i in IDS} | {OXFORD: "OXFORD"}
    stations = "".join(
        f"{i:11s} {51.7:8.4f} {-1.2:9.4f} {63.0:6.1f}    {name:30s}\n" for i, name in names.items()
    )
    inventory = "".join(
        f"{i:11s} {51.7:8.4f} {-1.2:9.4f} {element} 1950 2020\n"
        for i in names
        for element in ("PRCP", "TMAX", "TMIN")
    )
    return {
        "ghcnd-stations.txt": stations,
        "ghcnd-inventory.txt": inventory,
        "ghcnd-countries.txt": "UK United Kingdom\n",
    }


@pytest.fixture
def noaa(monkeypatch):
    """The archive's server: ``files``, the names ``asked`` for, and ``down`` (answers 503)."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            name = self.path.rpartition("/")[2]
            server.asked.append(name)
            server.open.wait(10)
            if server.down or name not in server.files:
                return self.send_error(503 if server.down else 404)
            body = server.files[name].encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.files = lists() | {f"{i}.csv": record(i) for i in IDS}
        server.files[f"{OXFORD}.csv"] = OXFORD_CSV.read_text()
        server.asked, server.down, server.open = [], False, threading.Event()
        server.open.set()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        address = f"http://127.0.0.1:{server.server_port}"
        monkeypatch.setattr(ghcn, "LIST_URL", address + "/{name}")
        monkeypatch.setattr(ghcn, "RECORD_URL", address + "/{id}.csv")
        yield server
        server.open.set()
        server.shutdown()


@pytest.fixture(autouse=True)
def fresh(settings, tmp_path, monkeypatch):
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.RUNS_DIR = tmp_path / "media" / "runs"
    settings.JOB_PROGRESS_INTERVAL = 0
    monkeypatch.setattr(runners, "_paused_until", float("-inf"))
    monkeypatch.setattr(service, "_loaded", None)


@pytest.fixture
def hosted(settings, monkeypatch):
    settings.IS_HOSTED = True
    settings.MAX_ACTIVE_JOBS_PER_IP = 2
    settings.MAX_DAILY_JOBS_PER_IP = 50
    settings.MAX_QUEUED_JOBS = 20
    settings.MIN_FREE_DISK_GB = 2
    monkeypatch.setattr(limits, "free_disk_bytes", lambda path: 100 * 1024**3)
    return settings


@pytest.fixture
def visitor(rf):
    """Requests of one browser session."""

    def make(owner="owner-a", ip="203.0.113.7"):
        request = rf.post("/", HTTP_CF_CONNECTING_IP=ip)
        request.session = SessionStore()
        request.session[OWNER_KEY] = owner
        return request

    return make


def run_next() -> Job:
    return run_job(claim("w", downloads=True))


def keep_list() -> None:
    ghcn.get_station_list(how=ghcn.Download(folder=cache.folder()))


def age(path: Path, days: float) -> None:
    then = time.time() - days * 86400
    os.utime(path, (then, then))


# ---- the list ----------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_local_install_gets_the_list_when_asked(noaa, visitor):
    JobWorker("w", downloads=True).housekeeping()
    before = service.stations()
    assert (before.table, before.downloaded, before.job, before.problem) == (None, None, None, "")
    assert before.outdated and not Job.objects.exists() and noaa.asked == []

    job = service.start_list_download(visitor())
    assert service.stations().job == job
    assert service.start_list_download(visitor("someone-else")) == job  # not a second one
    assert run_next().status == Status.SUCCEEDED
    after = service.stations()
    assert len(after.table) == 13 and after.downloaded == dt.date.today() and not after.outdated
    assert after.job is None and service.start_list_download(visitor()) is None
    # Searching asks NOAA for nothing, and the list is not read from the disk again.
    noaa.asked.clear()
    assert list(ghcn.search(service.stations().table, "oxford")["id"]) == [OXFORD]
    assert noaa.asked == [] and service.stations().table is after.table


@pytest.mark.django_db
def test_the_hosted_site_refreshes_the_list_each_week(noaa, hosted, visitor):
    # Not by a purge, nor by a worker that runs the queue once.
    purge_expired()
    JobWorker("w", once=True).housekeeping()
    assert not Job.objects.exists()

    def due() -> int:
        JobWorker("w", downloads=True).housekeeping()  # as a worker does when it starts
        return Job.objects.filter(status=Status.QUEUED).count()

    assert due() == 1 and due() == 1  # not twice
    assert claim("w", downloads=False) is None
    job = run_next()
    assert job.status == Status.SUCCEEDED and job.owner == "" and not JobStart.objects.exists()
    # Nobody's job is on nobody's page.
    assert Client().get(f"/jobs/{job.pk}/").status_code == 404
    Job.objects.all().delete()
    age(cache.list_file(), 6)
    assert due() == 0
    age(cache.list_file(), 7)
    assert due() == 1
    noaa.down = True
    assert run_next().status == Status.FAILED
    # The old list still answers, and says why it is old. It is tried again after a while.
    state = service.stations()
    assert len(state.table) == 13 and state.outdated and "not answering" in state.problem
    assert due() == 0
    Job.objects.update(created_at=timezone.now() - dt.timedelta(hours=7))
    noaa.down = False
    assert due() == 1
    runners._paused_until = float("-inf")
    assert run_next().status == Status.SUCCEEDED and service.stations().problem == ""


@pytest.mark.django_db
def test_a_list_that_cannot_be_read(noaa, visitor):
    noaa.files["ghcnd-stations.txt"] = "<html>We have moved</html>"
    service.start_list_download(visitor())
    job = run_next()
    assert job.status == Status.FAILED and "could not be read" in job.error
    assert [p.name for p in cache.folder().iterdir()] == []


# ---- records -----------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_station_and_its_gaps(noaa, visitor):
    job = service.start_fetch(visitor(), [OXFORD])
    assert service.fetched(job) == ([], [])  # not yet
    job = run_next()
    [station], failures = service.fetched(job)
    assert failures == [] and noaa.asked == [f"{OXFORD}.csv"]
    assert (station.id, station.name, station.latitude) == (OXFORD, "OXFORD, UK", 51.7667)
    assert (station.first, station.last) == (dt.date(1981, 1, 1), dt.date(1981, 12, 31))
    assert station.downloaded == dt.date.today() and not station.older_copy
    assert set(station.missing) == {"prcp", "tmax", "tmin"} and list(station.missing["tmax"]) == [
        1981
    ]
    assert len(station.file.read_text().splitlines()) == 365
    source = json.loads(station.source.read_text())["source"]
    assert source["station"] == OXFORD and "10.7289/V5D21VHZ" in source["citation"]
    # The files are the job's own: they stay when the kept copy goes.
    shutil.rmtree(cache.folder())
    assert station.file.exists()


@pytest.mark.django_db
def test_the_job_page_shows_a_fetch(noaa, visitor, client):
    request = visitor()
    session = client.session
    session[OWNER_KEY] = "owner-a"
    session.save()
    job = service.start_fetch(request, IDS[:2])
    assert client.get(f"/jobs/{job.pk}/").status_code == 200
    run_next()
    page = client.get(f"/jobs/{job.pk}/").content.decode()
    assert "TOWN_00_UK_UKE00000000.txt" in page and "TOWN_01_UK_UKE00000001.source.json" in page


@pytest.mark.django_db
def test_days_without_a_value_are_counted_by_year(noaa, visitor):
    service.start_fetch(visitor(), IDS[:1])
    [station], _ = service.fetched(run_next())
    assert station.missing["tmax"] == {1990: 355} and station.missing["prcp"] == {1990: 356}


@pytest.mark.django_db
def test_what_can_be_asked_for(noaa, visitor):
    for ids, message in (
        ([], "at least one"),
        (IDS[:11], "at most 10"),
        (["https://example.org"], "no station https://example.org"),
        (["../../x/abc"], "no station"),
        ([OXFORD, "UK00005622/"], "no station UK00005622/"),
    ):
        with pytest.raises(service.StationChoiceError, match=message):
            service.start_fetch(visitor(), ids)
    # With a list, a station that is not on it is not asked for.
    keep_list()
    with pytest.raises(service.StationChoiceError, match="no station UK000000000"):
        service.start_fetch(visitor(), ["UK000000000"])
    assert not Job.objects.exists()
    assert service.start_fetch(visitor(), IDS[:10] + IDS[:1]).params == {"stations": IDS[:10]}


@pytest.mark.django_db
def test_the_same_stations_again_are_one_job(noaa, hosted, visitor):
    first = service.start_fetch(visitor(), IDS[:2])
    assert service.start_fetch(visitor(), IDS[1::-1]) == first
    run_next()
    assert service.start_fetch(visitor(), IDS[:2]) == first
    assert JobStart.objects.count() == 1
    # Another visitor has a job of their own, which uses the kept copies.
    noaa.asked.clear()
    second = service.start_fetch(visitor("owner-b"), IDS[:2])
    assert second != first and run_next().status == Status.SUCCEEDED and noaa.asked == []
    # A copy from an earlier day is not the last word.
    for path in (cache.folder() / "records").iterdir():
        age(path, 2)
    noaa.down = True
    service.start_fetch(visitor("owner-c"), IDS[:2])
    stations, _ = service.fetched(run_next())
    assert [s.older_copy for s in stations] == [True, True]
    assert stations[0].downloaded == dt.date.today() - dt.timedelta(days=2)
    service.start_fetch(visitor("owner-c"), IDS[:2])
    assert Job.objects.filter(owner="owner-c").count() == 2


@pytest.mark.django_db
def test_when_noaa_is_down(noaa, visitor):
    service.start_fetch(visitor(), IDS[:5])
    noaa.down = True
    job = run_next()
    assert job.status == Status.FAILED and job.can_retry
    assert job.error.count("NOAA's server is not answering") == 1
    assert "Traceback" not in job.error and "answered 503" in job.log
    # Asked once, not once for each station, and for a minute not at all.
    assert noaa.asked == [f"{IDS[0]}.csv"]
    service.start_fetch(visitor(), IDS[5:6])
    assert run_next().status == Status.FAILED and len(noaa.asked) == 1
    noaa.down = False
    assert runners._paused_until <= time.monotonic() + runners.PAUSE_SECONDS
    runners._paused_until = time.monotonic()
    job.retry()
    assert run_next().status == Status.SUCCEEDED


@pytest.mark.django_db
def test_some_stations_fail(noaa, visitor):
    del noaa.files[f"{IDS[1]}.csv"]
    noaa.files[f"{IDS[2]}.csv"] = "<html>oops</html>\n<p>\n"
    noaa.files[f"{IDS[3]}.csv"] = record(IDS[3]).splitlines()[0] + (
        f'\n"{IDS[3]}","1990-01-01","51.7","-1.2","63.0","X","","","","","",""\n'
    )
    service.start_fetch(visitor(), IDS[:4])
    stations, failures = service.fetched(run_next())
    assert [s.id for s in stations] == IDS[:1]
    assert [(f.id, f.reason) for f in failures] == [
        (IDS[1], "not-found"),
        (IDS[2], "unusable"),
        (IDS[3], "empty"),
    ]
    assert f"no station {IDS[1]}" in failures[0].message
    # Alone, such a station fails its job, with the same words.
    service.start_fetch(visitor(), IDS[1:2])
    assert run_next().error == failures[0].message


@pytest.mark.django_db
def test_a_fetch_can_be_cancelled(noaa, visitor, monkeypatch):
    service.start_fetch(visitor(), IDS[:3])
    job = claim("w", downloads=True)

    def room(path, needed):
        if len(noaa.asked) == 1:
            Job.objects.filter(pk=job.pk).update(cancel_requested=True)

    monkeypatch.setattr(cache, "make_room", room)
    assert run_job(job).status == Status.CANCELLED
    assert len(noaa.asked) == 2  # the second had begun
    assert not list(cache.folder().rglob("*.part"))


# ---- the folder's size, and the disk -------------------------------------------------------


def kept_record(name: str, megabytes: float, days: float) -> Path:
    path = cache.folder() / "records" / f"{name}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as f:
        f.truncate(int(megabytes * 1_000_000))
    age(path, days)
    return path


@pytest.mark.django_db
def test_the_folder_stays_within_its_limit(noaa, visitor, settings):
    settings.STATIONS_CACHE_MB = 250
    old = [kept_record(f"OLD{n}", 60, days=9 - n) for n in range(4)]
    sizes = []
    make_room = cache.make_room

    def watched(path, needed):
        make_room(path, needed)
        sizes.append(cache.size() + needed)

    cache.make_room = watched
    try:
        service.start_fetch(visitor(), IDS[:2])
        assert run_next().status == Status.SUCCEEDED
        assert [p.exists() for p in old] == [False, True, True, True]  # room for 50 MB
        service.start_list_download(visitor())
        assert run_next().status == Status.SUCCEEDED
        assert [p.exists() for p in old] == [False, False, True, True]  # and for 100
    finally:
        cache.make_room = make_room
    assert len(sizes) == 5 and max(sizes) <= 250_000_000
    settings.STATIONS_CACHE_MB = 70  # the setting was lowered
    purge_expired()
    assert cache.size() <= 70_000_000 and cache.list_file().exists()


def test_the_copy_being_replaced_stays(settings):
    settings.STATIONS_CACHE_MB = 250
    mine, newer = kept_record("MINE", 100, days=5), kept_record("NEWER", 120, days=1)
    cache.make_room(mine, 50_000_000)
    assert mine.exists() and not newer.exists()


@pytest.mark.django_db
def test_no_download_on_a_full_disk(noaa, hosted, visitor, monkeypatch):
    service.start_fetch(visitor(), IDS[:2])
    kept = kept_record(IDS[5], 0.001, days=3)
    free = 2 * 1024**3 + ghcn.RECORD_MAX_BYTES - 1
    monkeypatch.setattr(limits, "free_disk_bytes", lambda path: free)
    job = run_next()
    assert job.status == Status.FAILED and "not enough free disk space" in job.error
    assert noaa.asked == [] and kept.exists()


@pytest.mark.django_db
def test_a_disk_that_fills_during_the_download(noaa, visitor, monkeypatch):
    def full(*args):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr("climpact.sources.files.write_station_files", full)
    service.start_fetch(visitor(), IDS[:1])
    job = run_next()
    assert job.status == Status.FAILED and "not enough free disk space" in job.error


@pytest.mark.django_db
def test_what_a_killed_worker_left_is_deleted(noaa):
    keep_list()
    record_ = kept_record(OXFORD, 0.001, days=30)
    left = cache.folder() / "records" / f"{OXFORD}.csv.123.part"
    lists_left = cache.folder() / "ghcnd-inventory.txt"
    running = cache.folder() / "records" / f"{IDS[0]}.csv.456.part"
    for path in (left, lists_left, running):
        path.write_text("x")
    age(left, 1)
    age(lists_left, 1)
    purge_expired()
    assert not left.exists() and not lists_left.exists()
    assert running.exists() and record_.exists() and cache.list_file().exists()


# ---- the hosted limits -------------------------------------------------------------------


@pytest.mark.django_db
def test_fetches_count_in_the_daily_limit_but_not_in_the_calculations_queue(hosted, visitor):
    hosted.MAX_QUEUED_JOBS = 3
    for n in range(3):
        service.start_fetch(visitor(f"o{n}", f"203.0.113.{n}"), IDS[:1])
    # NOAA is slow and its queue is full: calculations are taken as ever.
    limits.check_job_quotas(visitor())
    limits.check_speculative_quotas(visitor())
    with pytest.raises(limits.Refused, match="queue-full:3"):
        service.start_fetch(visitor(), IDS[:1])

    hosted.MAX_QUEUED_JOBS = 20
    service.start_fetch(visitor(), IDS[:1])
    service.start_fetch(visitor(), IDS[1:2])
    with pytest.raises(limits.Refused, match="active-quota:2") as refused:
        service.start_fetch(visitor(), IDS[2:3])
    assert "station data" in refused.value.message
    limits.check_job_quotas(visitor())  # a calculation is still allowed
    hosted.MAX_DAILY_JOBS_PER_IP = 2
    with pytest.raises(limits.Refused, match="daily-quota:2"):
        limits.check_job_quotas(visitor())


# ---- the worker's two lanes (as processes: test_worker_process.py) ---------------------------


@pytest.mark.django_db
def test_each_lane_takes_its_own_jobs(noaa, visitor):
    assert {service.FETCH_KIND, service.LIST_KIND} == DOWNLOADS
    fetch = service.start_fetch(visitor(), IDS[:1])
    calculation = Job.objects.create(kind="station", owner="o")
    assert claim("w", downloads=False) == calculation
    assert claim("w", downloads=False) is None
    assert claim("w", downloads=True) == fetch
    assert claim("w") is None
