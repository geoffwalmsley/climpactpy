"""Make the data files of the teaching pack (#391) from two reference stations.

    uv run python docs/teaching/make_files.py

Station A is Phoenix with six errors planted. Station B is Minneapolis-St Paul with its
minimum temperatures raised by 1.5 degC until 31 May 1992, as if the station had moved from a
warm town centre to open ground on 1 June: the move hides most of the warming. Both are records
of the US National Weather Service in GHCN-Daily, which are in the public domain. **The files
are altered on purpose: use them for teaching only.** The output is the same on every run.
``packages/climpact/tests/test_teaching.py`` checks the numbers in the trainer's notes.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

HERE = Path(__file__).parent
INPUT = HERE.parents[1] / "reference" / "input"
DATA = HERE / "data"
MISSING = "-99.9"
MOVED = date(1992, 6, 1)  # station B
SHIFT = 1.5  # degC on station B's minimum before the move

Row = list[str]  # precipitation, maximum and minimum, as text


def read(name: str) -> dict[date, Row]:
    rows = {}
    for line in (INPUT / name).read_text().splitlines():
        year, month, day, *values = line.split("\t")
        rows[date(int(year), int(month), int(day))] = values
    return rows


def write(name: str, rows: list[tuple[date, Row]]) -> None:
    """As a spreadsheet exports it: day/month/year in one column, a blank for missing."""
    lines = ["Date,Rain (mm),Max temp (C),Min temp (C)"]
    for day, values in rows:
        cells = ["" if v == MISSING else v for v in values]
        lines.append(",".join([f"{day:%d/%m/%Y}", *cells]))
    (DATA / name).write_text("\n".join(lines) + "\n")


def station_a() -> None:
    good = read("phoenix_1961-2020.txt")
    for day in NOT_READ:  # never measured, so the corrected file leaves them blank
        good[day][MAX] = good[day][MIN] = MISSING
    write("station_a_corrected.csv", sorted(good.items()))
    bad = {day: list(values) for day, values in good.items()}

    def change(day: date, column: int, was: str, now: str) -> None:
        assert bad[day][column] == was, (day, bad[day])
        bad[day][column] = now

    for args in ERRORS:
        change(*args)
    for day in NOT_READ:
        bad[day][MAX] = bad[day][MIN] = "-999"
    rows = sorted(bad.items())
    # One date typed twice, the second time with other values.
    day, values = REPEATED
    at = next(i for i, (d, _) in enumerate(rows) if d == day)
    rows.insert(at + 1, (day, values))
    write("station_a.csv", rows)


def station_b() -> None:
    rows = read("minneapolis_st_paul_1961-2020.txt")
    write("station_b_before_the_change.csv", sorted(rows.items()))
    for day, values in rows.items():
        if day < MOVED and values[2] != MISSING:
            was, limit = float(values[2]), float(values[1]) - 0.1
            # Never at or above the day's maximum: the checks would give the change away.
            values[2] = f"{max(was, min(was + SHIFT, limit)):.1f}"
    write("station_b.csv", sorted(rows.items()))
    (DATA / "station_b_history.csv").write_text(
        "date,event\n1961-01-01,Record starts at the town hall\n"
        f"{MOVED:%Y-%m-%d},Station moved from the town hall to the airport\n"
    )


RAIN, MAX, MIN = 0, 1, 2
ERRORS: list[tuple[date, int, str, str]] = [
    (date(1985, 7, 9), MAX, "41.7", "14.7"),  # two digits swapped
    (date(2003, 11, 20), MAX, "26.7", "12.8"),  # maximum and minimum swapped
    (date(2003, 11, 20), MIN, "12.8", "26.7"),
    (date(2005, 1, 3), RAIN, "20.8", "208"),  # the decimal point left out
    # A thermometer that sticks: the same maximum from 4 to 12 December 2011.
    (date(2011, 12, 7), MAX, "15.6", "13.3"),
    (date(2011, 12, 8), MAX, "17.2", "13.3"),
    (date(2011, 12, 9), MAX, "20", "13.3"),
    (date(2011, 12, 10), MAX, "21.7", "13.3"),
    (date(2011, 12, 11), MAX, "21.1", "13.3"),
    (date(2011, 12, 12), MAX, "14.4", "13.3"),
]
NOT_READ = [date(1996, 2, day) for day in range(1, 13)]  # another program's -999
REPEATED: tuple[date, Row] = (date(2009, 3, 8), ["0", "24.4", "13.9"])  # the next day's


if __name__ == "__main__":
    DATA.mkdir(exist_ok=True)
    station_a()
    station_b()
