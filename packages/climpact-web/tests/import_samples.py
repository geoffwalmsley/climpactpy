"""Station data as people have it, for the columns page (#396): the six cases of its board
(``ImportFiles.dc.html``), made here with values that follow a plain rule, so that a test
can say what a cell should be read as."""

from __future__ import annotations

import datetime as dt
import io


def days(first: str, count: int) -> list[dt.date]:
    start = dt.date.fromisoformat(first)
    return [start + dt.timedelta(d) for d in range(count)]


def values(i: int) -> tuple[float, float, float]:
    """Rain, maximum and minimum temperature of day ``i``."""
    rain = 0.0 if i % 3 else round(0.4 + (i * 7 % 97) / 5, 1)
    warm = round(22 + 6 * ((i % 365) / 365) + (i % 7) / 10, 1)
    return rain, warm, round(warm - 9.5, 1)


def trace_csv(first="1965-01-01", count=800, note="Taree Airport AWS 060141") -> str:
    """Semicolons, decimal commas, day/month/year, a note, a quality column, T for a trace
    and −999 for missing."""
    rows = [f"{note};;;;" if note else ";;;;",
            "Date;Rainfall (mm);Quality;Maximum temperature;Minimum temperature"]  # fmt: skip
    for i, day in enumerate(days(first, count)):
        pr, tx, tn = (f"{v:.1f}".replace(".", ",") for v in values(i))
        if i == 2:
            pr = ""
        if i % 50 == 40:
            pr = "T"
        if i % 60 == 55:
            tx = "-999"
        rows.append(f"{day:%d/%m/%Y};{pr};Y;{tx};{tn}")
    return "\n".join(rows) + "\n"


def both_orders_csv() -> str:
    """Rain on days whose dates fit both orders."""
    rows = ["Date,Rain (mm),Observer"]
    for month in range(1, 13):
        for day in range(1, 13):
            if day != month:
                rows.append(f"{day:02}/{month:02}/2011,{day + month / 10:.1f},KB")
    return "\n".join(rows) + "\n"


def problems_csv(count=900) -> str:
    rows = ["Date,Rain mm,Max temp C,Min temp C"]
    for i, day in enumerate(days("1965-01-01", count)):
        pr, tx, tn = values(i)
        cells = [f"{day}", f"{pr}", f"{tx}", f"{tn}"]
        if i == 212:
            cells[1] = "see note"
        if i == 400:
            cells[3] = "14..2"
        rows.append(",".join(cells))
    return "\n".join(rows) + "\n"


def parts(count=400) -> dict[str, str]:
    """A file for each variable of one station."""
    names = {"ulong_rain.csv": "Rain mm", "ulong_tmax.csv": "Max temp C",
             "ulong_tmin.csv": "Min temp C"}  # fmt: skip
    out = {}
    for v, (name, column) in enumerate(names.items()):
        rows = [f"Date,{column}"]
        rows += [f"{day},{values(i)[v]}" for i, day in enumerate(days("1971-01-01", count))]
        out[name] = "\n".join(rows) + "\n"
    return out


def monthly_csv(years=range(1961, 1964)) -> str:
    """A row for each element and month, a column for each day."""
    rows = [",".join(["Element", "Year", "Month", *map(str, range(1, 32))])]
    first = dt.date(min(years), 1, 1)
    for year in years:
        for month in range(1, 13):
            for v, word in enumerate(("RAIN", "MAX", "MIN")):
                cells = []
                for day in range(1, 32):
                    try:
                        i = (dt.date(year, month, day) - first).days
                    except ValueError:
                        cells.append("")
                    else:
                        cells.append(f"{values(i)[v]}")
                rows.append(",".join([word, str(year), str(month), *cells]))
    return "\n".join(rows) + "\n"


def workbook(stations=None, second_sheet=False) -> bytes:
    """Inches and °F, M for missing, a station column."""
    from openpyxl import Workbook

    stations = stations or {"Grafton": ("1971-01-01", 500), "Kempsey": ("1965-01-01", 400)}
    book = Workbook()
    sheet = book.active
    sheet.title = "Daily"
    sheet.append(["Station", "Date", "Precip (in)", "TMAX (F)", "TMIN (F)"])
    for name, (first, count) in stations.items():
        for i, day in enumerate(days(first, count)):
            pr, tx, tn = values(i)
            warm = "M" if i % 40 == 39 else round(tx * 9 / 5 + 32)
            when = dt.datetime.combine(day, dt.time())
            sheet.append([name, when, round(pr / 25.4, 2), warm, round(tn * 9 / 5 + 32)])
    notes = book.create_sheet("Notes")
    notes.append(["Copied from the observers' books"])
    if second_sheet:
        other = book.create_sheet("Other")
        for row in sheet.iter_rows(values_only=True, max_row=300):
            other.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
