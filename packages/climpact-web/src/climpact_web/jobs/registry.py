"""Job kinds and their runners.

A runner is a function ``runner(ctx: JobContext) -> dict``: it reads ``ctx.params`` and
the files in ``ctx.input_dir``, calls the core, writes into ``ctx.output_dir``, reports
progress with ``ctx.progress(stage, step, total)`` (the core's callback, see
:mod:`climpact.progress`) and returns a JSON-serialisable summary, stored as
``Job.result``. It raises :class:`JobError` (or a ``ValueError`` from the core) for a
problem the user can fix; the message is shown to them as it is. Any other exception is
reported as an unexpected failure, its traceback kept in the operator log only.

Register a runner with ``@register("kind")``; ``downloads=True`` if it mostly waits for a
server, so that it runs beside the calculations (:mod:`climpact_web.jobs.worker`). The
built-in ones are in :mod:`climpact_web.jobs.runners`; the screens that create jobs
(#76-#90) add their own kinds the same way.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class JobError(Exception):
    """A failure the user can understand and fix; its message is shown to them."""


class JobCancelled(BaseException):  # noqa: N818  (control flow, not an error)
    """Raised from the progress callback when the user cancels the job.

    A ``BaseException``, like ``KeyboardInterrupt``, so the core's per-station
    ``except Exception`` in a batch does not catch it and carry on."""


class JobTimedOut(BaseException):  # noqa: N818
    """Raised from the progress callback when the job has run past the hosted site's time
    limit (``JOB_TIME_LIMIT_MINUTES``, #125); the job fails with a message saying so."""


class JobInterrupted(BaseException):  # noqa: N818
    """Raised from the progress callback when the worker is asked to stop; the job is
    queued again."""


@dataclass
class JobContext:
    """What a runner gets: the job's parameters, folders and progress callback."""

    job_id: str
    params: dict[str, Any]
    input_dir: Path
    output_dir: Path
    progress: Callable[[str, int, int], None] = field(default=lambda stage, step, total: None)
    log: Callable[[str], None] = field(default=lambda message: None)

    def input_file(self, name: str) -> Path:
        """A file uploaded with the job, by name; :class:`JobError` if it is missing."""
        path = (self.input_dir / name).resolve()
        if self.input_dir.resolve() not in path.parents or not path.is_file():
            raise JobError(f"The input file {name!r} is missing.")
        return path


Runner = Callable[[JobContext], dict]

RUNNERS: dict[str, Runner] = {}
DOWNLOADS: set[str] = set()  # the kinds of the worker's download lane
# Kinds nobody waits behind (Explore's, #469): the worker takes one only when no other job of
# its lane waits, and the hosted limits on jobs leave them out (they have limits of their own).
BACKGROUND: set[str] = set()
# What the download lane does at its start and then every hour: functions without arguments.
# A one-off worker (``--once``) has no lanes, so it does none of it.
HOURLY: list[Callable[[], None]] = []
# Called with each job the worker has run to its end, whatever its status, and with a job
# and the path of its file each time one is downloaded.
FINISHED: list[Callable[[Any], None]] = []
DOWNLOADED: list[Callable[[Any, str], None]] = []


def register(
    kind: str, downloads: bool = False, background: bool = False
) -> Callable[[Runner], Runner]:
    def decorator(func: Runner) -> Runner:
        RUNNERS[kind] = func
        if downloads:
            DOWNLOADS.add(kind)
        if background:
            BACKGROUND.add(kind)
        return func

    return decorator


def get_runner(kind: str) -> Runner:
    try:
        return RUNNERS[kind]
    except KeyError:
        raise JobError(f"Unknown kind of job: {kind!r}.") from None
