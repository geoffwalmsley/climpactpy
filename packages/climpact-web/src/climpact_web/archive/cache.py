"""What is kept from NOAA: ``<MEDIA_ROOT>/ghcn``, the station list and the records.

The folder never takes more than ``STATIONS_CACHE_MB``. Room is made before a download, for
the largest it can be, by deleting the records downloaded longest ago. Only the worker
downloads, one file at a time, so nothing else fills the folder meanwhile.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

from django.conf import settings

from climpact_web.core import limits

_LEFT_OVER = dt.timedelta(hours=1)  # no download takes as long


class NoSpace(OSError):
    """The disk is too full to download."""


def folder() -> Path:
    return Path(settings.MEDIA_ROOT) / "ghcn"


def list_file() -> Path:
    return folder() / "stations.csv.gz"


def list_downloaded() -> dt.date | None:
    """The day of the kept list; None without one."""
    try:
        return dt.date.fromtimestamp(list_file().stat().st_mtime)
    except FileNotFoundError:
        return None


def list_outdated() -> bool:
    """Whether the list is a week old, or there is none."""
    day = list_downloaded()
    week = dt.timedelta(days=settings.STATIONS_LIST_DAYS)
    return day is None or dt.date.today() - day >= week


def _files(pattern: str) -> list[tuple[float, int, Path]]:
    """The time, size and path of each file. One that goes meanwhile is left out: the purge
    runs in a process of its own."""
    found = []
    for path in folder().glob(pattern):
        try:
            stat = path.stat()
        except FileNotFoundError:
            continue
        if path.is_file():
            found.append((stat.st_mtime, stat.st_size, path))
    return found


def size() -> int:
    return sum(size for _, size, _ in _files("**/*"))


def _shrink(needed: int, keep: Path | None = None) -> int:
    """Delete the records downloaded longest ago until ``needed`` more bytes fit."""
    excess = size() + needed - settings.STATIONS_CACHE_MB * 1_000_000
    deleted = 0
    for _, record_size, record in sorted(_files("records/*.csv")):
        if excess <= 0:
            break
        if record != keep:
            record.unlink(missing_ok=True)
            excess -= record_size
            deleted += 1
    return deleted


def make_room(path: Path, needed: int) -> None:
    """Before ``needed`` bytes at most are downloaded to ``path``, whose old copy stays."""
    spare = settings.MIN_FREE_DISK_GB * 1024**3 if settings.IS_HOSTED else 0
    if limits.free_disk_bytes(folder()) < spare + needed:
        raise NoSpace
    _shrink(needed, keep=path)


def tidy(now: dt.datetime, days: int) -> int:
    """With every purge: what a killed worker left, and the limit if it was lowered."""
    deleted = 0
    for modified, _, path in _files("**/*"):
        kept = path == list_file() or path.suffix == ".csv"
        if not kept and modified < (now - _LEFT_OVER).timestamp():
            path.unlink(missing_ok=True)
            deleted += 1
    return deleted + _shrink(0)
