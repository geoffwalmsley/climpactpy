r"""Build the places that Find a station searches (#399) from GeoNames.

GeoNames (https://www.geonames.org) is licensed under Creative Commons Attribution 4.0
(https://creativecommons.org/licenses/by/4.0/); Find a station credits it. The files are of the
day they are downloaded::

    GN=https://download.geonames.org/export/dump
    curl -O $GN/cities5000.zip -O $GN/admin1CodesASCII.txt -O $GN/countryInfo.txt
    uv run python scripts/build-places.py cities5000.zip admin1CodesASCII.txt countryInfo.txt

It writes ``packages/climpact-web/src/climpact_web/archive/data/places.txt.xz``, read by
``climpact_web.archive.places``: a line for each place with more than 5,000 people or that is
the seat of a region, the largest first. Its fields, separated by tabs, are the keys it is found
by (between bars), its name, region, country, the country's code in GHCN-Daily (FIPS 10-4),
latitude and longitude.
"""

from __future__ import annotations

import io
import lzma
import sys
import zipfile
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "packages/climpact-web/src"
KNOWN_ELSEWHERE = 100_000  # people: such a town is found by its other names too (Cologne)
OUT = WEB / "climpact_web/archive/data/places.txt.xz"


def main(cities: str, regions: str, countries: str) -> None:
    sys.path.insert(0, str(WEB))
    from climpact_web.archive.places import key

    region = dict(
        line.split("\t")[:2] for line in Path(regions).read_text(encoding="utf-8").splitlines()
    )
    country = {}
    for line in Path(countries).read_text(encoding="utf-8").splitlines():
        if not line.startswith("#"):
            fields = line.split("\t")
            country[fields[0]] = fields[4], fields[3]
    with zipfile.ZipFile(cities) as z:
        text = z.read(Path(cities).stem + ".txt").decode()
    rows = [line.split("\t") for line in text.splitlines()]
    rows.sort(key=lambda r: (-int(r[14] or 0), r[1]))
    out = io.StringIO()
    seen = set()
    for r in rows:
        if r[7] == "PPLX":  # a part of a town, which its name would hide
            continue
        name, ascii_name, code = r[1], r[2], r[8]
        lat, lon = f"{float(r[4]):.2f}", f"{float(r[5]):.2f}"
        full, fips = country[code]
        if (name, fips, lat, lon) in seen:
            continue
        seen.add((name, fips, lat, lon))
        names = [name, ascii_name]
        if int(r[14] or 0) >= KNOWN_ELSEWHERE:
            names += r[3].split(",")
        keys = "|".join(dict.fromkeys(k for k in map(key, names) if len(k) > 1 or k == key(name)))
        where = region.get(f"{code}.{r[10]}", "")
        out.write("\t".join((f"|{keys}|", name, where, full, fips, lat, lon)) + "\n")
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_bytes(lzma.compress(out.getvalue().encode(), preset=9 | lzma.PRESET_EXTREME))
    print(f"{OUT}: {len(seen)} places, {OUT.stat().st_size / 1e6:.2f} MB")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    main(*sys.argv[1:])
