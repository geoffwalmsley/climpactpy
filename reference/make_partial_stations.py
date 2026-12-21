"""Make the stations that do not measure everything (runs ``oxford_rain`` and
``oxford_temp`` in stations.csv).

Many stations measure only rain, and some only temperature (#400). No GHCN reference
station is one, so this script takes Oxford (``input/oxford_1961-2020.txt``) and writes
the variables it is meant not to measure as missing, on every day:

- ``input/oxford_rain_1961-2020.txt``: precipitation only;
- ``input/oxford_temp_1961-2020.txt``: maximum and minimum temperature only.

    uv run python reference/make_partial_stations.py

The output is deterministic.
"""

from __future__ import annotations

from pathlib import Path

INPUT = Path(__file__).parent / "input"
SOURCE = INPUT / "oxford_1961-2020.txt"
NA = "-99.9"
# The columns written as missing: year, month, day, precipitation, TX, TN.
MISSING = {"oxford_rain": (4, 5), "oxford_temp": (3,)}


def without(line: str, columns: tuple[int, ...]) -> str:
    return "\t".join(NA if i in columns else v for i, v in enumerate(line.split()))


def main() -> None:
    lines = SOURCE.read_text().splitlines()
    for name, columns in MISSING.items():
        target = INPUT / f"{name}_1961-2020.txt"
        target.write_text("".join(without(line, columns) + "\n" for line in lines))
        print(target)


if __name__ == "__main__":
    main()
