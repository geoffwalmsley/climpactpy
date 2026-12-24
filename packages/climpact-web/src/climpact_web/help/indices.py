"""The index catalogue for the help (#81), built from the core's ``climate.indices.csv``.

The core's file is the single source of the definitions: the indices guide, the index
help topics and the index names on the results screens all come from it. This module adds
what the file lacks for people reading the app: a display name in the usual ET-SCI
spelling (``TXx``, ``Rx1day``), a group, the parameter that sets ``d``, ``n`` or ``nn``,
and plain units (``°C`` for ``degrees_C``). It also corrects the long names the file gets
wrong (``LONG_NAME_FIXES``).

The definitions are core data, not template text, so ``makemessages`` cannot find them.
``index_messages.py`` lists every one with ``gettext_noop`` so that translators get them in
the catalogue; regenerate it with ``python -m climpact_web.help.indices`` when the core's
file changes (a test fails when it is out of date).
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from functools import cache
from importlib import resources
from pathlib import Path

from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from climpact_web.core import seasons

# Long names the core's file (copied from Climpact R's) gets wrong, corrected for the web
# app only (#217). The core keeps R's text: it is the ``long_name`` attribute of the
# gridded netCDF files, which the parity tests compare with R's.
LONG_NAME_FIXES = {
    "tmge10": "TM of at least 10 degrees_C",  # R: "TX of at least ...", but it counts TM days
}

# The usual spelling of each short name (ETCCDI and ET-SCI papers, the R plots).
DISPLAY_NAMES = {
    "fd": "FD",
    "tnlt2": "TNlt2",
    "tnltm2": "TNltm2",
    "tnltm20": "TNltm20",
    "id": "ID",
    "su": "SU",
    "tr": "TR",
    "gsl": "GSL",
    "txx": "TXx",
    "tnn": "TNn",
    "tnx": "TNx",
    "txn": "TXn",
    "dtr": "DTR",
    "wsdi": "WSDI",
    "wsdid": "WSDId",
    "csdi": "CSDI",
    "csdid": "CSDId",
    "txgt50p": "TXgt50p",
    "tx10p": "TX10p",
    "tx90p": "TX90p",
    "tn10p": "TN10p",
    "tn90p": "TN90p",
    "tmge5": "TMge5",
    "tmlt5": "TMlt5",
    "tmge10": "TMge10",
    "tmlt10": "TMlt10",
    "txge30": "TXge30",
    "txge35": "TXge35",
    "tx95t": "TX95t",
    "hddheatn": "HDDheatn",
    "cddcoldn": "CDDcoldn",
    "gddgrown": "GDDgrown",
    "cdd": "CDD",
    "cwd": "CWD",
    "r10mm": "R10mm",
    "r20mm": "R20mm",
    "rx1day": "Rx1day",
    "rx5day": "Rx5day",
    "prcptot": "PRCPTOT",
    "sdii": "SDII",
    "r95p": "R95p",
    "r99p": "R99p",
    "r95ptot": "R95pTOT",
    "r99ptot": "R99pTOT",
    "rxdday": "Rxdday",
    "rnnmm": "Rnnmm",
    "txdtnd": "TXdTNd",
    "txbdtnbd": "TXbdTNbd",
    "hw": "HW",
    "hwEHF": "EHF heatwaves",
    "spei": "SPEI",
    "spi": "SPI",
    "tmm": "TMm",
    "txm": "TXm",
    "tnm": "TNm",
}

# The short name that follows the code wherever an index is listed (#218, codes first:
# "TXx Hottest day"). R's long names ("Max TX") stay as the definition line of the index
# page. A name with ``%(n)s`` takes the index's parameter: "Rx3day Wettest 3 days"; the
# guide, which names the index before a parameter is chosen, shows it with the letter
# the definition uses (``SHORT_NAME_LETTERS``). Hyphens before a number are minus signs
# when shown (``numbers.in_text``). Every short name of the core's file has one (a test
# checks). Approved by the maintainer on 17 November 2026.
SHORT_NAMES = {
    "fd": _("Frost days"),
    "tnlt2": _("Days TN < 2 °C"),
    "tnltm2": _("Days TN < -2 °C"),
    "tnltm20": _("Days TN < -20 °C"),
    "id": _("Ice days"),
    "su": _("Summer days"),
    "tr": _("Tropical nights"),
    "gsl": _("Growing season length"),
    "txx": _("Hottest day"),
    "tnn": _("Coldest night"),
    "tnx": _("Warmest night"),
    "txn": _("Coldest day"),
    "dtr": _("Daily temperature range"),
    "wsdi": _("Warm spell duration"),
    "wsdid": _("Warm spell duration, %(n)s+ days"),
    "csdi": _("Cold spell duration"),
    "csdid": _("Cold spell duration, %(n)s+ days"),
    "txgt50p": _("Days above median TX"),
    "tx10p": _("Cool days"),
    "tx90p": _("Warm days"),
    "tn10p": _("Cold nights"),
    "tn90p": _("Warm nights"),
    "tmge5": _("Days TM ≥ 5 °C"),
    "tmlt5": _("Days TM < 5 °C"),
    "tmge10": _("Days TM ≥ 10 °C"),
    "tmlt10": _("Days TM < 10 °C"),
    "txge30": _("Days TX ≥ 30 °C"),
    "txge35": _("Days TX ≥ 35 °C"),
    "tx95t": _("Very warm day threshold"),
    "hddheatn": _("Heating degree days"),
    "cddcoldn": _("Cooling degree days"),
    "gddgrown": _("Growing degree days"),
    "cdd": _("Longest dry spell"),
    "cwd": _("Longest wet spell"),
    "r10mm": _("Days ≥ 10 mm"),
    "r20mm": _("Days ≥ 20 mm"),
    "rx1day": _("Wettest day"),
    "rx5day": _("Wettest 5 days"),
    "prcptot": _("Wet-day total"),
    "sdii": _("Rain per wet day"),
    "r95p": _("Very wet days total"),
    "r99p": _("Extremely wet days total"),
    "r95ptot": _("Share from very wet days"),
    "r99ptot": _("Share from extremely wet days"),
    "rxdday": _("Wettest %(n)s days"),
    "rnnmm": _("Days ≥ %(n)s mm"),
    "txdtnd": _("Hot days and nights, %(n)s in a row"),
    "txbdtnbd": _("Cold days and nights, %(n)s in a row"),
    "hw": _("Heatwaves, Tx90 and Tn90"),
    "hwEHF": _("Heatwaves and cold waves, EHF"),
    "spei": _("SPEI, %(n)s months"),
    "spi": _("SPI, %(n)s months"),
    "tmm": _("Mean temperature"),
    "txm": _("Mean maximum"),
    "tnm": _("Mean minimum"),
}

# The letter the core's definition gives the parameter, for names with ``%(n)s``.
SHORT_NAME_LETTERS = {"rnnmm": "nn", "spi": "n", "spei": "n"}

# Groups for the guide, in order. Every short name of the core's file is in exactly one
# (a test checks).
GROUPS = (
    (
        "temperature-thresholds",
        _("Temperature: days above or below a fixed value"),
        ("fd", "tnlt2", "tnltm2", "tnltm20", "id", "su", "tr", "tmge5", "tmlt5", "tmge10")
        + ("tmlt10", "txge30", "txge35"),
    ),
    (
        "temperature-extremes",
        _("Temperature: extremes, means and range"),
        ("txx", "tnn", "tnx", "txn", "dtr", "tmm", "txm", "tnm"),
    ),
    (
        "temperature-percentiles",
        _("Temperature: compared with the base period"),
        ("txgt50p", "tx10p", "tx90p", "tn10p", "tn90p", "tx95t", "wsdi", "wsdid", "csdi")
        + ("csdid", "txdtnd", "txbdtnbd"),
    ),
    (
        "temperature-seasons",
        _("Temperature: growing season and degree days"),
        ("gsl", "hddheatn", "cddcoldn", "gddgrown"),
    ),
    (
        "precipitation",
        _("Precipitation"),
        ("prcptot", "sdii", "r10mm", "r20mm", "rnnmm", "rx1day", "rx5day", "rxdday", "cdd")
        + ("cwd", "r95p", "r99p", "r95ptot", "r99ptot"),
    ),
    ("heatwaves", _("Heatwaves"), ("hw", "hwEHF")),
    ("drought", _("Drought"), ("spi", "spei")),
)

# The parameter (help topic id) that sets the user-defined part of an index.
INDEX_PARAMS = {
    "wsdid": "param.wsdi_days",
    "csdid": "param.csdi_days",
    "rxdday": "param.rx_days",
    "rnnmm": "param.rnnmm",
    "txdtnd": "param.txtn_days",
    "txbdtnbd": "param.txtn_days",
    "hddheatn": "param.hdd_base",
    "cddcoldn": "param.cdd_base",
    "gddgrown": "param.gdd_base",
    "spei": "param.spei_months",
    "spi": "param.spei_months",
}

UNITS = {
    "days": _("days"),
    "degrees_C": "°C",
    "%": _("% of days"),
    "degree-days": _("degree-days"),
    "mm": "mm",
    "mm/day": _("mm per day"),
    "events": _("events"),
    "unitless": _("no units"),
    "NA": _("several"),
}


@dataclass(frozen=True)
class IndexInfo:
    short: str  # the core's short name, e.g. "txx", "rxdday"
    name: str  # display name, e.g. "TXx"
    long_name: str  # sentence case, from the core's file (or LONG_NAME_FIXES)
    definition: str  # the annual row's definition, with °C
    units: str  # the core's units
    annual: bool
    monthly: bool
    base_period: bool  # uses the base period's percentiles
    group: str

    @property
    def anchor(self) -> str:
        return f"index-{self.short.lower()}"

    @property
    def topic_id(self) -> str:
        return f"index.{self.short}"

    @property
    def param_topic(self) -> str | None:
        return INDEX_PARAMS.get(self.short)

    def short_name(self, n: str | None = None) -> str:
        """The short name in the interface language (``SHORT_NAMES``), with the number
        rules; ``n`` the parameter (``3`` for ``rx3day``), else the definition's letter."""
        return short_name(self.short, n)


def short_name(short: str, n: str | None = None) -> str:
    """The short name of the core's short name ``short``: ``Hottest day``,
    ``Wettest 3 days`` (``n="3"``), ``Wettest d days``, ``Days TN < −2 °C``."""
    from climpact_web.core import numbers

    name = str(SHORT_NAMES[short])
    if "%(n)s" in name:
        name = name % {"n": n or SHORT_NAME_LETTERS.get(short, "d")}
    return numbers.in_text(name)


# Words kept capitalised when long names are put in sentence case.
_KEEP_CASE = {"Nairn", "Fawcett", "TX", "TN", "TM", "PR", "DTR", "WSDI", "CSDI", "Max", "Min"}


def sentence_case(text: str) -> str:
    words = text.split(" ")
    out = [words[0]]
    for word in words[1:]:
        if word in _KEEP_CASE or not word[:1].isupper() or word[1:2].isupper():
            out.append(word)
        else:
            out.append(word.lower())
    return " ".join(out)


def plain(text: str) -> str:
    """The core's definition with ``degrees_C`` written as °C."""
    return re.sub(r"\s*degrees_C", " °C", text).replace("  ", " ").strip()


def _rows() -> list[dict[str, str]]:
    text = resources.files("climpact.data").joinpath("climate.indices.csv").read_text()
    return list(csv.DictReader(text.splitlines(), delimiter="\t"))


@cache
def catalogue() -> tuple[IndexInfo, ...]:
    """One entry per short name, in the order of the core's file."""
    rows = _rows()
    group_of = {short: key for key, _label, shorts in GROUPS for short in shorts}
    seen: dict[str, dict] = {}
    for row in rows:
        short = row["Short.name"]
        entry = seen.setdefault(short, {"rows": []})
        entry["rows"].append(row)
    out = []
    for short, entry in seen.items():
        first = entry["rows"][0]
        flags = {r["Annual.flag"] for r in entry["rows"]}
        # The annual row's definition reads best ("Annual number of days ..."); tx95t
        # and the monthly-only drought indices have one row.
        annual_row = next((r for r in entry["rows"] if r["Annual.flag"] == "T"), first)
        out.append(
            IndexInfo(
                short=short,
                name=DISPLAY_NAMES.get(short, short),
                long_name=sentence_case(plain(LONG_NAME_FIXES.get(short, first["Long.name"]))),
                definition=plain(annual_row["Definition"]),
                units=first["Units"],
                annual="T" in flags,
                monthly="F" in flags,
                base_period=first["Base.period.flag"] == "T",
                group=group_of.get(short, ""),
            )
        )
    return tuple(out)


def by_short() -> dict[str, IndexInfo]:
    return {info.short: info for info in catalogue()}


# Output names that depend on a parameter, to the short name of the core's file.
_PATTERNS = (
    (re.compile(r"^r\d+(\.\d+)?mm$"), "rnnmm"),
    (re.compile(r"^rx\d+day$"), "rxdday"),
    (re.compile(r"^wsdi\d+$"), "wsdid"),
    (re.compile(r"^csdi\d+$"), "csdid"),
    (re.compile(r"^tx\d+tn\d+$"), "txdtnd"),
    (re.compile(r"^txb\d+tnb\d+$"), "txbdtnbd"),
    (re.compile(r"^hddheat"), "hddheatn"),
    (re.compile(r"^cddcold"), "cddcoldn"),
    (re.compile(r"^gddgrow"), "gddgrown"),
    (re.compile(r"^(tx90|tn90|tm90)-"), "hw"),
    (re.compile(r"^ehf-"), "hwEHF"),
    (re.compile(r"^(ehf|ecf)daily$"), "hwEHF"),
    (re.compile(r"^\d+month_spi$"), "spi"),
    (re.compile(r"^\d+month_spei$"), "spei"),
)


def index_for_output(name: str) -> IndexInfo | None:
    """The catalogue entry for an output name as the core writes it: ``txx``,
    ``txx_MON``, ``txx_NDJFM`` (a season), ``rx3day_ANN``, ``r30mm``, ``TX90-HWN_ANN``,
    ``3month_spi_MON``...
    ``None`` for names that are not indices (a custom index such as ``TXge40``)."""
    base = seasons.without_code(re.sub(r"_(ANN|MON|DAY)$", "", name))
    indices = by_short()
    if base in indices:
        return indices[base]
    lower = base.lower()
    for short, info in indices.items():
        if short.lower() == lower:
            return info
    for pattern, short in _PATTERNS:
        if pattern.search(lower):
            return indices[short]
    return None


# ---- index_messages.py -------------------------------------------------------------------

# The definitions that hold one of the run's settings, as the core writes them: `%(n)s` is
# the number ("Annual sum of TM - 10"). The rest are messages as they are.
PARAMETER_DEFINITIONS = (
    "Annual number of days with at least %(n)s consecutive days when TX > 90th percentile",
    "Annual number of days with at least %(n)s consecutive days when TN < 10th percentile",
    "Annual sum of %(n)s - TM",
    "Annual sum of TM - %(n)s",
    "Maximum annual %(n)s-day precipitation total",
    "Maximum monthly %(n)s-day precipitation total",
    "Number of days when precipitation >= %(n)s",
    "Number of %(n)s consecutive days where both TX > 95th percentile and TN > 95th percentile",
    "Number of %(n)s consecutive days where both TX < 5th percentile and TN < 5th percentile",
    "Number of days where %(what)s",  # a custom index: "TX > 30"
    # Over a season (#408), as climpact.io.output_files.season_definition words them.
    "Seasonal number of days with at least %(n)s consecutive days when TX > 90th percentile",
    "Seasonal number of days with at least %(n)s consecutive days when TN < 10th percentile",
    "Seasonal sum of %(n)s - TM",
    "Seasonal sum of TM - %(n)s",
    "Maximum seasonal %(n)s-day precipitation total",
)


@cache
def _parameter_patterns() -> list[tuple[re.Pattern, str]]:
    out = []
    for message in PARAMETER_DEFINITIONS:
        pattern = re.escape(message).replace(re.escape("%(n)s"), r"(?P<n>-?[\d.]+)")
        pattern = pattern.replace(re.escape("%(what)s"), r"(?P<what>.+)")
        out.append((re.compile(pattern), message))
    return out


def described(description: str, *, prefix: bool = True) -> str:
    """R's plot subtitle in the interface language, with or without the name before it:
    ``txx: Annual warmest daily TX``, ``TX90-HWN (Heatwave Number): number of ...``."""
    name, text = split_description(description)
    if found := re.fullmatch(r"([\w-]+) \((Heatwave [\w ]+)\): ", name):
        name = f"{found[1]} ({gettext(found[2])}): "
    return (name if prefix else "") + translated(text)


def split_description(description: str) -> tuple[str, str]:
    """R's plot subtitle as its prefix and its text: ``("txx: ", "Annual warmest ...")``."""
    found = re.match(r"^[^:]{1,40}: ", description)
    return (found[0], description[found.end() :]) if found else ("", description)


def translated(text: str) -> str:
    """A definition the core writes for a run, in the interface language, with °C."""
    text = plain(text)
    text, season = seasons.split_definition(text)
    if season:
        return f"{translated(text)} ({season})"
    if gettext(text) == text:
        for pattern, message in _parameter_patterns():
            if found := pattern.fullmatch(text):
                return gettext(message) % found.groupdict()
    return gettext(text)


def core_texts() -> list[str]:
    """Every text the core writes that people read: the names and definitions of
    ``climate.indices.csv``, and the plots' descriptions of the monthly indices and the
    heatwaves, without those a setting changes."""
    from climpact.config import IndexParams
    from climpact.plots import _EHF_ASPECTS, _HW_ASPECTS, index_files

    texts = [t for info in catalogue() for t in (info.long_name, info.definition)]
    # The other rows of the file (monthly), and the heatwaves' subtitles.
    others = [
        plain(definition)
        for short, *_row, definition in index_files(IndexParams(), special=True)
        if short in ("rx1day", "rx5day")
        or not any(p.fullmatch(plain(definition)) for p, _message in _parameter_patterns())
    ]
    others += [text for _long, text, _units in _HW_ASPECTS.values()]
    others += [f"Heatwave {long}" for long, _text, _units in _HW_ASPECTS.values()]
    others += [split_description(text)[1] for text, _units in _EHF_ASPECTS.values()]
    # An annual index's definition over a season (#408), without the months.
    seasonal = [
        _seasonal(plain(definition))
        for short, _name, _unit, frequency, definition in index_files(IndexParams())
        if frequency == "annual" and short != "gsl"
    ]
    others += [t for t in seasonal if not any(p.fullmatch(t) for p, _m in _parameter_patterns())]
    return list(dict.fromkeys(texts + others))


def _seasonal(definition: str) -> str:
    """An annual index's definition for a season, without the season."""
    from climpact.config import Season
    from climpact.io.output_files import season_definition

    season = Season(6, 8)
    return season_definition(definition, season).removesuffix(f" ({season.description})")


MESSAGES_FILE = Path(__file__).with_name("index_messages.py")


def messages_source() -> str:
    """The text of ``index_messages.py``: :func:`core_texts` and
    ``PARAMETER_DEFINITIONS``, for ``makemessages``."""
    strings = [*core_texts(), *PARAMETER_DEFINITIONS]
    lines = [
        '"""Generated by ``python -m climpact_web.help.indices`` from the core\'s',
        "``climate.indices.csv`` and plots: the index names and definitions, so that",
        '``makemessages`` puts them in the translation catalogue. Do not edit."""',
        "",
        "from django.utils.translation import gettext_noop",
        "",
        "MESSAGES = (",
    ]
    for text in strings:
        line = f"    gettext_noop({_quoted(text)}),"
        if len(line) > 100:  # as ruff format wraps it
            line = f"    gettext_noop(\n        {_quoted(text)}\n    ),"
        lines.append(line)
    lines += [")", ""]
    return "\n".join(lines)


def _quoted(text: str) -> str:
    """A double-quoted Python string, as ruff format writes it."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


if __name__ == "__main__":
    MESSAGES_FILE.write_text(messages_source())
    print(f"wrote {MESSAGES_FILE}")
