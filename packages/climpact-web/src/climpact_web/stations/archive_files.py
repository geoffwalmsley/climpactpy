"""Stations fetched from NOAA's archive, on their way into a workspace (#399).

"Get N records" on Find a station (:mod:`.views_find`) starts one download and records it in
the files waiting on Add stations: ``report["fetch"] = {"job": id}``. The review table shows
its progress (:func:`fetching`) and, when it has finished, :func:`take` reads the records in
like any station files. Each keeps where it is from:

``files[name]["archive"]``, then ``Station.origin["archive"]``
    ``{"sha256", "source"}``: the hash of the station file made from the record, and what
    :func:`climpact.sources.files.source_of` says of it (the dataset, the station's id and
    place, the address, the day and the checksum of the download, and how to cite it). It is
    said of a station only while that is the station's file (:func:`source_of`).
"""

from __future__ import annotations

import datetime as dt
import json
import re

from django.db import transaction
from django.utils.formats import date_format
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from climpact_web.archive import service
from climpact_web.batch.models import BatchRun
from climpact_web.jobs.models import Job, Status

MAX_SOURCE_TEXT = 20_000  # characters of a source in a workspace file


def expect(run: BatchRun, job: Job) -> None:
    """The records of ``job`` join ``run`` when it has finished."""
    run.report = {**run.report, "fetch": {"job": str(job.pk)}}
    run.touch()
    run.save()


def fetching(run: BatchRun) -> Job | None:
    """The download ``run`` waits for; None without one, or when it has finished."""
    waited = (run.report.get("fetch") or {}).get("job")
    if not waited:
        return None
    return Job.objects.filter(pk=waited, status__in=(Status.QUEUED, Status.RUNNING)).first()


def progress_title(job: Job) -> str:
    count = len(job.params["stations"])
    return ngettext(
        "Getting %(count)d record from NOAA", "Getting %(count)d records from NOAA", count
    ) % {"count": count}


def take(run: BatchRun) -> None:
    """Read in the records ``run`` waited for, once, if their download has finished."""
    if not run.report.get("fetch") or fetching(run):
        return
    with transaction.atomic():
        locked = BatchRun.objects.select_for_update().get(pk=run.pk)
        run.report = locked.report
        waited = (run.report.get("fetch") or {}).get("job")
        if not waited:  # another request was first
            return
        run.report = {k: v for k, v in run.report.items() if k != "fetch"}
        _read_in(run, Job.objects.filter(pk=waited).first())


def _read_in(run: BatchRun, job: Job | None) -> None:
    from climpact_web.stations.add_stations import read_file
    from climpact_web.stations.models import file_digest

    found, failures = service.fetched(job) if job is not None else ([], [])
    problems = [f.message for f in failures]
    if job is None:
        problems.append(_("The records from NOAA are no longer here. Get them again."))
    elif job.status == Status.FAILED:
        problems.append(job.error)
    files = dict(run.report.get("files") or {})
    for f in found:
        files.pop(f.file.name, None)  # fetched again: at the end, with the others
    listed = _listed_names([f.id for f in found])
    names = {(files[n].get("station") or "").casefold() for n in files}
    for f in found:
        data = f.file.read_bytes()
        run.save_files({f.file.name: data})
        entry = read_file(data)
        name = station_name(listed.get(f.id) or f.name) or f.id
        if name.casefold() in names:  # two stations at one place can have one name
            name = f"{name[:88]} {f.id}"
        names.add(name.casefold())
        if f.older_copy:
            entry["warnings"] = [
                *entry["warnings"],
                _("NOAA's server could not be reached: this is the record as it was on %(day)s.")
                % {"day": date_format(f.downloaded, "j F Y")},
            ]
        files[f.file.name] = {
            **entry,
            "from": f"GHCN-Daily {f.id}",
            "station": name,
            "latitude": f.latitude,
            "longitude": f.longitude,
            "archive": {
                "sha256": file_digest(data.decode("utf-8")),
                "source": json.loads(f.source.read_text(encoding="utf-8"))["source"],
            },
        }
    # What was typed for a station fetched before stays.
    run.report = {**run.report, "files": files, "upload_problems": problems}
    run.touch()
    run.save()


def _listed_names(ids: list[str]) -> dict[str, str]:
    """The names in NOAA's list, as the page showed them: a record's own can have the state
    and country after it."""
    table = service.stations().table
    if table is None:
        return {}
    rows = table[table["id"].isin(ids)]
    return dict(zip(rows["id"], rows["name"], strict=True))


def station_name(text: str) -> str:
    """A name from the archive in the characters a station's name can have."""
    return " ".join(re.sub(r"[^\w .()\-]", " ", text).split()).lstrip(". ")[:100]


# ---- what the pages and the files say of it ----------------------------------------------


def source_of(station, digest: str = "") -> dict:
    """Where the station's file (or the file of ``digest``, which a run read) is from; empty
    when it isn't from the archive, or replaced since."""
    kept = (station.origin or {}).get("archive") or {}
    return kept.get("source", {}) if kept.get("sha256") == (digest or station.file_hash) else {}


def _day(source: dict) -> dt.date | None:
    try:
        return dt.date.fromisoformat(source.get("downloaded", ""))
    except ValueError:
        return None


def short_text(source: dict) -> str:
    """The provenance line's part: "GHCN-Daily ASN00059040, 22 Dec 2026"."""
    if not source:
        return ""
    text = f"GHCN-Daily {source['station']}"
    day = _day(source)
    return f"{text}, {date_format(day, 'j M Y')}" if day else text


def record_of(source: dict) -> dict:
    """The source in ``climpact_run.json``: what finds the same record again."""
    return {
        k: source[k] for k in ("dataset", "station", "downloaded", "url", "sha256") if k in source
    }


def fetched_line(files: dict) -> str:
    """Under the review table: "2 stations are from GHCN-Daily, NOAA, fetched 22 December
    2026."; empty without any."""
    sources = [f["archive"]["source"] for f in files.values() if f.get("archive")]
    if not sources:
        return ""
    days = sorted({d for s in sources if (d := _day(s))})
    text = ngettext(
        "%(count)d station is from GHCN-Daily, NOAA, fetched %(day)s.",
        "%(count)d stations are from GHCN-Daily, NOAA, fetched %(day)s.",
        len(sources),
    )
    shown = " – ".join(date_format(d, "j F Y") for d in dict.fromkeys((days[0], days[-1])))
    return text % {"count": len(sources), "day": shown}


def citation(files_sources: list[dict]) -> str:
    """The data citation for the methods text, of the last day anything was fetched."""
    from climpact.sources import ghcn

    days = [d for s in files_sources if (d := _day(s))]
    return ghcn.citation(max(days)) if days else ""


def saved(value) -> dict:
    """A source from a workspace file: kept for the record, so one that isn't right is left
    out rather than refused."""
    ok = (
        isinstance(value, dict)
        and isinstance(value.get("station"), str)
        and len(value["station"]) <= 20
        and all(isinstance(v, str | int | float | dict | None) for v in value.values())
        and isinstance(value.get("downloaded", ""), str)
        and len(json.dumps(value)) <= MAX_SOURCE_TEXT
    )
    return value if ok else {}
