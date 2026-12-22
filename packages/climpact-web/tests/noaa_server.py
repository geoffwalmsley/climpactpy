"""NOAA's archive for the tests: a server on this computer with a list and records, so that no
test uses the network (#398, #399)."""

import http.server
import threading
from contextlib import contextmanager
from pathlib import Path

from climpact.sources import ghcn
from climpact_web.archive import cache, runners, service
from climpact_web.jobs.models import Job
from climpact_web.jobs.worker import claim, run_job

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


ELEMENTS = ("PRCP", "TMAX", "TMIN")
TOWNS = [
    (i, name, 51.7, -1.2, {element: (1950, 2020) for element in ELEMENTS})
    for i, name in [*((i, f"TOWN {i[-2:]}") for i in IDS), (OXFORD, "OXFORD")]
]


def lists(stations=TOWNS, countries: str = "UK United Kingdom\n") -> dict[str, str]:
    """NOAA's three files, of stations as ``(id, name, lat, lon, {element: (first, last)})``."""
    return {
        "ghcnd-stations.txt": "".join(
            f"{i:11s} {lat:8.4f} {lon:9.4f} {63.0:6.1f}    {name:30s}\n"
            for i, name, lat, lon, _ in stations
        ),
        "ghcnd-inventory.txt": "".join(
            f"{i:11s} {lat:8.4f} {lon:9.4f} {element} {first} {last}\n"
            for i, _, lat, lon, years in stations
            for element, (first, last) in years.items()
        ),
        "ghcnd-countries.txt": countries,
    }


@contextmanager
def serve(monkeypatch):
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


def forget(monkeypatch) -> None:
    """What this process remembers of the server and the list."""
    monkeypatch.setattr(runners, "_paused_until", float("-inf"))
    monkeypatch.setattr(service, "_loaded", None)


def run_next() -> Job:
    return run_job(claim("w", downloads=True))


def keep_list() -> None:
    ghcn.get_station_list(how=ghcn.Download(folder=cache.folder()))
