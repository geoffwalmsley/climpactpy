"""Where a place is, for Find a station (#399): GeoNames' towns with more than 5,000 people,
bundled, so what someone searches for goes to no other server.

``data/places.txt.xz`` is made by ``scripts/build-places.py``, which has its fields, source and
licence (CC BY 4.0: the page credits it).
"""

from __future__ import annotations

import lzma
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data" / "places.txt.xz"


@dataclass(frozen=True)
class Place:
    name: str
    region: str
    country: str
    country_code: str  # GHCN-Daily's
    lat: float
    lon: float

    @property
    def full_name(self) -> str:
        parts = [self.name, self.region if self.region != self.name else "", self.country]
        return ", ".join(filter(None, parts))


def key(name: str) -> str:
    """A name without case, accents and punctuation: ``São Tomé`` -> ``sao tome``."""
    plain = "".join(
        c for c in unicodedata.normalize("NFKD", name.casefold()) if not unicodedata.combining(c)
    )
    return " ".join(re.sub(r"[^\w]+", " ", plain).split())


@lru_cache(maxsize=1)
def _lines() -> bytes:
    """The file's lines, not decoded: as text they take four times the memory."""
    return b"\n" + lzma.decompress(DATA.read_bytes())


def _place(line: bytes) -> Place:
    _, name, region, country, code, lat, lon = line.decode().split("\t")
    return Place(name, region, country, code, float(lat), float(lon))


@lru_cache(maxsize=1)
def countries() -> dict[str, tuple[str, str]]:
    """Every country with a place: its GHCN-Daily code and name, by its :func:`key`. NOAA's list
    names only those with a station."""
    pairs = {tuple(line.split(b"\t")[3:5]) for line in _lines().split(b"\n") if line}
    return {key(name.decode()): (code.decode(), name.decode()) for name, code in pairs}


def find(text: str, country_code: str = "") -> list[Place]:
    """The places of a name, the largest first. The region, the country or both can follow
    it: ``Springfield, Illinois``, ``Bo, Sierra Leone``."""
    name, *rest = text.split(",")
    wanted, where = f"|{key(name)}|".encode(), [key(part) for part in rest if key(part)]
    if wanted == b"||":
        return []
    lines, out, at = _lines(), [], 0
    while (at := lines.find(wanted, at)) >= 0:
        start, end = lines.rfind(b"\n", 0, at) + 1, lines.find(b"\n", at)
        place = _place(lines[start:end])
        at = end
        if country_code and place.country_code != country_code:
            continue
        names = {key(place.region), key(place.country), key(place.country_code)}
        if all(part in names for part in where):
            out.append(place)
    return out
