"""The methods text and references of a workspace or a station (#414), on Files.

Built from ``climpact_run.json``'s record (:func:`.workspace_files.provenance`) and nothing
else, with fixed sentences: a number in the text is a number in that file, and a step is
named only when the record says that it ran. Heatwaves need both temperatures, SPEI needs
all three variables, the break tests need a station whose checks looked for breaks. What the
record can't know (what the author did about the values the checks reported, results that
are out of date, stations left out) is not in the text: :func:`notes` lists it beside it.

:func:`references` gives the works the text cites, and only those, as BibTeX
(:func:`bibtex`) and RIS (:func:`ris`), which Zotero, Mendeley and EndNote import. Their
details are Crossref's and DataCite's (checked on 24 December 2026).
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import quote

from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from climpact_web.core import numbers, seasons

MAX_NAMED = 8  # more stations than this are counted, not named
VARIABLES = ("TX", "TN", "PR")


# ---- the references ----------------------------------------------------------------------


@dataclass(frozen=True)
class Reference:
    """A work to cite. ``authors`` are (family, given) pairs; a group has no given name.
    ``kind`` is ``article``, ``software``, ``data`` or ``conference``."""

    key: str
    kind: str
    authors: tuple[tuple[str, str], ...]
    year: int | None
    title: str
    journal: str = ""  # or the conference, or the publisher of software and data
    volume: str = ""
    issue: str = ""
    pages: str = ""
    doi: str = ""
    link: str = ""  # without a DOI
    version: str = ""
    accessed: str = ""  # an ISO date, for data
    letter: str = ""  # tells apart two works of the same authors and year: 2012a, 2012b

    @property
    def url(self) -> str:
        # An old Journal of Climate DOI has angle brackets in it.
        return f"https://doi.org/{quote(self.doi, safe='/():;')}" if self.doi else self.link

    @property
    def short_authors(self) -> str:
        """ "Zhang et al.", "Perkins and Alexander", "Sen": as the text cites it."""
        names = [family for family, _given in self.authors]
        if len(names) > 2:
            return _("%(first)s et al.") % {"first": names[0]}
        if len(names) == 2:
            return _("%(first)s and %(second)s") % {"first": names[0], "second": names[1]}
        return names[0]

    @property
    def dated(self) -> str:
        return f"{self.year}{self.letter}" if self.year else ""

    @property
    def cited(self) -> str:
        """ "Zhang et al., 2011", for inside brackets."""
        return f"{self.short_authors}, {self.dated}" if self.year else self.short_authors

    @property
    def text(self) -> str:
        """The reference written out, for the page and ``methods.txt``."""
        names = [
            f"{family}, {_initials(given)}" if given else family for family, given in self.authors
        ]
        who = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
        head = f"{who} ({self.dated})" if self.year else who
        title = f"{self.title}, version {self.version}" if self.version else self.title
        where = self.journal
        if self.volume:
            where += f" {self.volume}"
        if self.pages:
            where += f", {self.pages}"
        accessed = f"accessed {self.accessed}" if self.accessed else ""
        tail = ". ".join(part for part in (where.strip(), self.url) if part)
        return f"{head.removesuffix('.')}. {title}. {tail}{', ' + accessed if accessed else ''}."


def _initials(given: str) -> str:
    """ "Xuebin" -> "X.", "Gabriele C." -> "G. C.", "Juan I." -> "J. I."."""
    return " ".join(f"{part[0]}." for part in given.split())


ZHANG_2011 = Reference(
    "zhang2011indices",
    "article",
    (
        ("Zhang", "Xuebin"),
        ("Alexander", "Lisa"),
        ("Hegerl", "Gabriele C."),
        ("Jones", "Philip"),
        ("Klein Tank", "Albert"),
        ("Peterson", "Thomas C."),
        ("Trewin", "Blair"),
        ("Zwiers", "Francis W."),
    ),
    2011,
    "Indices for monitoring changes in extremes based on daily temperature and precipitation data",
    "WIREs Climate Change",
    "2",
    "6",
    "851–870",
    "10.1002/wcc.147",
)
ZHANG_2005 = Reference(
    "zhang2005avoiding",
    "article",
    (
        ("Zhang", "Xuebin"),
        ("Hegerl", "Gabriele"),
        ("Zwiers", "Francis W."),
        ("Kenyon", "Jesse"),
    ),
    2005,
    "Avoiding inhomogeneity in percentile-based indices of temperature extremes",
    "Journal of Climate",
    "18",
    "11",
    "1641–1651",
    "10.1175/JCLI3366.1",
)
SEN = Reference(
    "sen1968estimates",
    "article",
    (("Sen", "Pranab Kumar"),),
    1968,
    "Estimates of the regression coefficient based on Kendall's tau",
    "Journal of the American Statistical Association",
    "63",
    "324",
    "1379–1389",
    "10.1080/01621459.1968.10480934",
)
ZYP = Reference(
    "bronaugh2012zyp",
    "software",
    (("Bronaugh", "David"), ("Schoeneberg", "Arelia")),
    2012,
    "zyp: Zhang + Yue-Pilon trends package",
    "Comprehensive R Archive Network",
    doi="10.32614/CRAN.package.zyp",
)
WANG_SWAIL = Reference(
    "wang2001changes",
    "article",
    (("Wang", "Xiaolan L."), ("Swail", "Val R.")),
    2001,
    "Changes of extreme wave heights in Northern Hemisphere oceans and related atmospheric "
    "circulation regimes",
    "Journal of Climate",
    "14",
    "10",
    "2204–2221",
    "10.1175/1520-0442(2001)014<2204:COEWHI>2.0.CO;2",
)
PERKINS = Reference(
    "perkins2013measurement",
    "article",
    (("Perkins", "S. E."), ("Alexander", "L. V.")),
    2013,
    "On the measurement of heat waves",
    "Journal of Climate",
    "26",
    "13",
    "4500–4517",
    "10.1175/JCLI-D-12-00383.1",
)
NAIRN = Reference(
    "nairn2015excess",
    "article",
    (("Nairn", "John"), ("Fawcett", "Robert")),
    2015,
    "The excess heat factor: a metric for heatwave intensity and its use in classifying "
    "heatwave severity",
    "International Journal of Environmental Research and Public Health",
    "12",
    "1",
    "227–253",
    "10.3390/ijerph120100227",
)
MCKEE = Reference(
    "mckee1993relationship",
    "conference",
    (("McKee", "T. B."), ("Doesken", "N. J."), ("Kleist", "J.")),
    1993,
    "The relationship of drought frequency and duration to time scales",
    "8th Conference on Applied Climatology",
    pages="179–184",
)
VICENTE = Reference(
    "vicenteserrano2010multiscalar",
    "article",
    (("Vicente-Serrano", "Sergio M."), ("Beguería", "Santiago"), ("López-Moreno", "Juan I.")),
    2010,
    "A multiscalar drought index sensitive to global warming: the standardized "
    "precipitation evapotranspiration index",
    "Journal of Climate",
    "23",
    "7",
    "1696–1718",
    "10.1175/2009JCLI2909.1",
)
BREAK_TESTS = {
    "pettitt": Reference(
        "pettitt1979nonparametric",
        "article",
        (("Pettitt", "A. N."),),
        1979,
        "A non-parametric approach to the change-point problem",
        "Applied Statistics",
        "28",
        "2",
        "126–135",
        "10.2307/2346729",
    ),
    "snht": Reference(
        "alexandersson1986homogeneity",
        "article",
        (("Alexandersson", "Hans"),),
        1986,
        "A homogeneity test applied to precipitation data",
        "Journal of Climatology",
        "6",
        "6",
        "661–675",
        "10.1002/joc.3370060607",
    ),
    "pmf": Reference(
        "wang2008penalized",
        "article",
        (("Wang", "Xiaolan L."),),
        2008,
        "Penalized maximal F test for detecting undocumented mean shift without trend change",
        "Journal of Atmospheric and Oceanic Technology",
        "25",
        "3",
        "368–384",
        "10.1175/2007JTECHA982.1",
    ),
    "pmt": Reference(
        "wang2007penalized",
        "article",
        (("Wang", "Xiaolan L."), ("Wen", "Qiuzi H."), ("Wu", "Yuehua")),
        2007,
        "Penalized maximal t test for detecting undocumented mean change in climate data series",
        "Journal of Applied Meteorology and Climatology",
        "46",
        "6",
        "916–931",
        "10.1175/JAM2504.1",
    ),
}
GHCN_ARTICLE = Reference(
    "menne2012overview",
    "article",
    (
        ("Menne", "Matthew J."),
        ("Durre", "Imke"),
        ("Vose", "Russell S."),
        ("Gleason", "Byron E."),
        ("Houston", "Tamara G."),
    ),
    2012,
    "An overview of the Global Historical Climatology Network-Daily database",
    "Journal of Atmospheric and Oceanic Technology",
    "29",
    "7",
    "897–910",
    "10.1175/JTECH-D-11-00103.1",
    letter="b",
)


def software_reference(record: dict) -> Reference:
    """This software, in the version that calculated: its all-versions DOI (#378). Without a
    year, as the About page cites it: the record does not say when the version came out."""
    from climpact.io.output_files import CITE_URL, SOFTWARE_NAME

    return Reference(
        "walmsley_climpact_python",
        "software",
        (("Walmsley", "Geoff"),),
        None,
        SOFTWARE_NAME,
        "Zenodo",
        doi=CITE_URL.removeprefix("https://doi.org/"),
        version=_version(record),
    )


def climpact_r_reference() -> Reference:
    from climpact.io.output_files import CLIMPACT_VERSION

    return Reference(
        "climpact_r",
        "software",
        (("The Climpact developers", ""),),
        None,
        "Climpact",
        link="https://github.com/ARCCSS-extremes/climpact",
        version=CLIMPACT_VERSION,
    )


def ghcn_reference(accessed: str) -> Reference:
    """GHCN-Daily itself, as NOAA asks (its readme.txt), with the day it was fetched."""
    return Reference(
        "menne2012ghcn",
        "data",
        (
            ("Menne", "Matthew J."),
            ("Durre", "Imke"),
            ("Korzeniewski", "Bryant"),
            ("McNeill", "Shelley"),
            ("Thomas", "Kristy"),
            ("Yin", "Xungang"),
            ("Anthony", "Steven"),
            ("Ray", "Ron"),
            ("Vose", "Russell S."),
            ("Gleason", "Byron E."),
            ("Houston", "Tamara G."),
        ),
        2012,
        "Global Historical Climatology Network - Daily (GHCN-Daily)",
        "NOAA National Climatic Data Center",
        doi="10.7289/V5D21VHZ",
        version="3",
        accessed=accessed,
        letter="a",
    )


# ---- what the record says ----------------------------------------------------------------


def _version(record: dict) -> str:
    return record["software"].split(" ", 2)[1]


def calculated(record: dict) -> list[dict]:
    """The stations the text is about: those with results."""
    return [s for s in record["stations"] if "folder" in s]


def _have(stations: list[dict], *variables: str) -> bool:
    """Whether any one station has all of ``variables`` (a record made before #414 does not
    say, and counts as having them)."""
    return any(set(variables) <= set(s.get("variables", VARIABLES)) for s in stations)


def _break_tested(record: dict, stations: list[dict]) -> bool:
    on = record["settings"]["break_detection"].get("on")
    return bool(on) and any(s.get("breaks_tested") for s in stations)


def _accessed(stations: list[dict]) -> str:
    """The last day a record of NOAA's archive was fetched, or ""."""
    return max((s["source"].get("downloaded", "") for s in stations if "source" in s), default="")


def references(record: dict) -> list[Reference]:
    """The works the text cites, by author."""
    stations = calculated(record)
    found = [software_reference(record), climpact_r_reference(), ZHANG_2011, SEN, ZYP]
    if record["settings"]["indices"].get("trend_method"):
        found.append(WANG_SWAIL)
    if _have(stations, "TX") or _have(stations, "TN"):
        found.append(ZHANG_2005)
    if _have(stations, "TX", "TN"):
        found += [PERKINS, NAIRN]
    if _have(stations, "PR"):
        found.append(MCKEE)
    if _have(stations, *VARIABLES):
        found.append(VICENTE)
    if _break_tested(record, stations):
        found += [BREAK_TESTS[m] for m in _break_methods(record)]
    if any("source" in s for s in stations):
        found += [ghcn_reference(_accessed(stations)), GHCN_ARTICLE]
    return sorted(found, key=lambda r: (r.authors[0][0].removeprefix("The ").casefold(), r.dated))


# ---- the text ----------------------------------------------------------------------------


def _list(words: list[str]) -> str:
    """ "a", "a and b", "a, b and c"."""
    if len(words) < 2:
        return "".join(words)
    return _("%(first)s and %(last)s") % {"first": ", ".join(words[:-1]), "last": words[-1]}


def _value(value) -> str:
    """A setting as its JSON number, without a needless decimal: 18.0 -> "18"."""
    return f"{value:g}" if isinstance(value, float) else str(value)


def _years(station: dict) -> str:
    first, last = station["years"]
    return f"{first}–{last}" if first and last else ""


def _data(record: dict, stations: list[dict]) -> str:
    count = len(stations)
    labels = {
        "TX": _("maximum temperature (TX)"),
        "TN": _("minimum temperature (TN)"),
        "PR": _("precipitation (PR)"),
    }
    present = [v for v in VARIABLES if _have(stations, v)]
    variables = _list([labels[v] for v in present])
    if count <= MAX_NAMED:
        named = _list([f"{s['name']} ({_years(s)})" if _years(s) else s["name"] for s in stations])
        text = ngettext(
            "Daily %(variables)s from %(count)s station were analysed: %(names)s.",
            "Daily %(variables)s from %(count)s stations were analysed: %(names)s.",
            count,
        ) % {"variables": variables, "count": count, "names": named}
    else:
        starts = [s["years"][0] for s in stations if s["years"][0]]
        ends = [s["years"][1] for s in stations if s["years"][1]]
        text = _(
            "Daily %(variables)s from %(count)s stations were analysed, with records between "
            "%(first)s and %(last)s."
        ) % {"variables": variables, "count": count, "first": min(starts), "last": max(ends)}
    parts = [text, *_incomplete(stations, present)]
    sources = [s for s in stations if "source" in s]
    if sources:
        cited = {
            "count": len(sources),
            "data": ghcn_reference("").cited,
            "article": GHCN_ARTICLE.dated,
            "day": _accessed(stations),
        }
        if len(sources) == count:
            parts.append(
                _("The data are from GHCN-Daily, NOAA (%(data)s, %(article)s), accessed %(day)s.")
                % cited
            )
        else:
            parts.append(
                ngettext(
                    "The data of %(count)s station are from GHCN-Daily, NOAA (%(data)s, "
                    "%(article)s), accessed %(day)s.",
                    "The data of %(count)s stations are from GHCN-Daily, NOAA (%(data)s, "
                    "%(article)s), accessed %(day)s.",
                    len(sources),
                )
                % cited
            )
    return " ".join(parts)


def _incomplete(stations: list[dict], present: list[str]) -> list[str]:
    """A sentence for the stations that do not have every variable, grouped by what they
    lack: "Oxford Rain has no TX or TN."."""
    lacking: dict[tuple[str, ...], list[str]] = {}
    for station in stations:
        without = tuple(v for v in present if v not in station.get("variables", VARIABLES))
        if without:
            lacking.setdefault(without, []).append(station["name"])
    out = []
    for without, names in lacking.items():
        count = len(names)
        values = {
            "count": count,
            "names": _list(names),
            "variables": _(" or ").join(without),
        }
        if count <= MAX_NAMED:
            text = ngettext(
                "%(names)s has no %(variables)s.", "%(names)s have no %(variables)s.", count
            )
        else:
            text = ngettext(
                "%(count)s station has no %(variables)s.",
                "%(count)s stations have no %(variables)s.",
                count,
            )
        out.append(text % values)
    return out


def _quality(record: dict, stations: list[dict]) -> str:
    limits = {k: _value(v) for k, v in record["settings"]["quality_thresholds"].items()}
    temperature = _have(stations, "TX") or _have(stations, "TN")
    checks = []
    if _have(stations, "TX", "TN"):
        checks.append(_("days with TX not above TN"))
    if temperature:
        checks.append(_("temperatures beyond ±%(temp_max)s °C") % limits)
    if _have(stations, "PR"):
        checks.append(_("daily precipitation below 0 or above %(prec_max)s mm") % limits)
    if temperature:
        checks += [
            _("day-to-day changes in temperature of %(jump)s °C or more") % limits,
            _("temperatures that did not change for more than %(flatline_days)s days") % limits,
            _(
                "temperatures more than %(iqr_temp)s interquartile ranges outside the "
                "quartiles of their calendar month"
            )
            % limits,
        ]
    if _have(stations, "PR"):
        checks.append(
            _(
                "wet days more than %(iqr_prec)s interquartile ranges above the upper quartile "
                "of their calendar month"
            )
            % limits
        )
    text = _("The records were checked for %(checks)s; the checks report values and change none.")
    parts = [text % {"checks": _list(checks)}]
    if _break_tested(record, stations):
        parts.append(_breaks(record, stations))
    return " ".join(parts)


def _break_methods(record: dict) -> list[str]:
    chosen = record["settings"]["break_detection"].get("methods", "").split(",")
    return [m for m in BREAK_TESTS if m in chosen]


def _breaks(record: dict, stations: list[dict]) -> str:
    from climpact_web.stations.breaks import METHOD_NAMES

    settings = record["settings"]["break_detection"]
    series = settings["series"].split(",")
    if len(series) > 1:
        which = _("yearly and monthly")
    else:
        which = _("yearly") if series == ["annual"] else _("monthly")
    tests = [f"{METHOD_NAMES[m]} ({BREAK_TESTS[m].cited})" for m in _break_methods(record)]
    tested = [s for s in stations if s.get("breaks_tested")]
    values = {
        "series": which,
        "variables": _list([v.replace("PRCP", "PR") for v in settings["variables"].split(",")]),
        "tests": _list(tests),
        "level": numbers.number(100 * settings["level"], 2),
        "years": settings["min_years"],
        "count": len(tested),
    }
    if len(tested) == len(stations):
        text = _(
            "The %(series)s series of %(variables)s were tested for breaks at the %(level)s%% "
            "level, with at least %(years)s years between breaks: %(tests)s. No series was "
            "adjusted."
        )
    else:
        text = ngettext(
            "The %(series)s series of %(variables)s at %(count)s station were tested for "
            "breaks at the %(level)s%% level, with at least %(years)s years between breaks: "
            "%(tests)s. No series was adjusted.",
            "The %(series)s series of %(variables)s at %(count)s stations were tested for "
            "breaks at the %(level)s%% level, with at least %(years)s years between breaks: "
            "%(tests)s. No series was adjusted.",
            len(tested),
        )
    return text % values


def _settings(record: dict, stations: list[dict]) -> str:
    changed = changed_settings(record["settings"]["indices"])
    if changed:
        text = _("The index settings are the ET-SCI defaults except: %(changed)s.") % {
            "changed": "; ".join(changed)
        }
    else:
        text = _("The index settings are the ET-SCI defaults.")
    own = [s for s in stations if s.get("own_index_settings")]
    if not own:
        return text
    if len(own) <= MAX_NAMED:
        each = [f"{s['name']} ({'; '.join(described(s['own_index_settings']))})" for s in own]
        return f"{text} " + _("Stations with values of their own: %(stations)s.") % {
            "stations": ", ".join(each)
        }
    return f"{text} " + _(
        "%(count)s stations have values of their own, which climpact_run.json lists."
    ) % {"count": len(own)}


def described(params: dict) -> list[str]:
    """Index settings in words: "WSDId with d = 3 days"."""
    phrases = {
        "wsdi_days": _("WSDId with d = %(value)s"),
        "csdi_days": _("CSDId with d = %(value)s"),
        "rx_days": _("Rxdday with d = %(value)s"),
        "txtn_days": _("TXdTNd and TXbdTNbd with d = %(value)s"),
        "hdd_base": _("HDDheat from %(value)s °C"),
        "cdd_base": _("CDDcold from %(value)s °C"),
        "gdd_base": _("GDDgrow from %(value)s °C"),
        "rnnmm": _("Rnnmm with nn = %(value)s mm"),
        "spei_months": _("SPI and SPEI also over %(value)s months"),
    }
    return [phrases[k] % {"value": _value(params[k])} for k in phrases if k in params]


def changed_settings(params: dict) -> list[str]:
    """The index settings that are not the default, in words. The custom index is one: the
    default counts days with TN above 0 °C."""
    from climpact_web.stations.forms_indices import PARAM_FIELDS, IndexParamsForm

    fields = IndexParamsForm.base_fields
    out = described(
        {k: params[k] for k in PARAM_FIELDS if k in params and params[k] != fields[k].initial}
    )
    if "custom" not in params:
        return out
    custom = params["custom"]  # None: not calculated; it is no ET-SCI index, so not a change
    default = {k: fields[f"custom_{k}"].initial for k in ("variable", "operator", "threshold")}
    if custom and custom != default:
        unit = "mm" if custom["variable"] == "PR" else "°C"
        condition = (
            f"{custom['variable']} {custom['operator']} {_value(custom['threshold'])} {unit}"
        )
        out.append(_("a custom index of days with %(condition)s") % {"condition": condition})
    return out


def _indices(record: dict, stations: list[dict]) -> str:
    from climpact.io.output_files import CITE_URL, SOFTWARE_NAME

    start, end = record["base_period"]
    r = climpact_r_reference()
    parts = [
        _(
            "The ET-SCI climate indices (%(zhang)s) were calculated with %(software)s "
            "%(version)s (%(author)s; %(url)s), a port of Climpact %(r_version)s for R "
            "(%(r_authors)s)."
        )
        % {
            "zhang": ZHANG_2011.cited,
            "software": SOFTWARE_NAME,
            "version": _version(record),
            "author": software_reference(record).cited,
            "url": CITE_URL,
            "r_version": r.version,
            "r_authors": r.cited,
        }
    ]
    base = {"start": start, "end": end, "zhang": ZHANG_2005.cited}
    if _have(stations, "TX") or _have(stations, "TN"):
        parts.append(
            _(
                "Percentile thresholds are those of the base period %(start)s–%(end)s, with "
                "the bootstrap of %(zhang)s for temperature within it."
            )
            % (base | {"zhang": f"{ZHANG_2005.short_authors} ({ZHANG_2005.year})"})
        )
    else:
        parts.append(
            _("Percentile thresholds are those of the base period %(start)s–%(end)s.") % base
        )
    kinds = []
    if _have(stations, "TX", "TN"):
        kinds.append(
            _("heatwaves follow %(perkins)s and, for the excess heat factor, %(nairn)s")
            % {
                "perkins": f"{PERKINS.short_authors} ({PERKINS.year})",
                "nairn": f"{NAIRN.short_authors} ({NAIRN.year})",
            }
        )
    if _have(stations, *VARIABLES):
        kinds.append(
            _("drought is measured by SPI (%(mckee)s) and SPEI (%(vicente)s)")
            % {"mckee": MCKEE.cited, "vicente": VICENTE.cited}
        )
    elif _have(stations, "PR"):
        kinds.append(_("drought is measured by SPI (%(mckee)s)") % {"mckee": MCKEE.cited})
    if kinds:
        text = "; ".join(kinds)
        parts.append(f"{text[0].upper()}{text[1:]}.")
    parts.append(
        _(
            "A month with more than 3 missing days has no value, nor has a year with more "
            "than 15 or with such a month."
        )
    )
    if season := seasons.from_record(record["settings"]["indices"].get("season")):
        parts.append(_season(season))
    parts.append(_settings(record, stations))
    return " ".join(parts)


def _season(season) -> str:
    """The season's months, its missing-data rule and how a season is named (#408)."""
    values = {
        "season": seasons.description(season),
        "most": season.max_missing_days,
        "example": season.year_label(2000),
    }
    text = _(
        "The indices were also calculated over a season, %(season)s, apart from growing season "
        "length, heatwaves, SPI, SPEI and TX95t. A season with more than %(most)s missing days, "
        "or with more than 3 in a month, has no value."
    )
    if season.crosses_year:
        text += " " + _(
            "A season is named by the years it starts and ends in (%(example)s) and belongs to "
            "the year it starts in."
        )
    return text % values


def _trends(record: dict) -> str:
    text = _(
        "Trends are Sen's slopes (%(sen)s) with 95%% confidence intervals, as the R package "
        "zyp calculates them (%(zyp)s), for series with at least 10 values and 70%% of their "
        "years. A trend is called significant when its interval excludes zero."
    ) % {"sen": SEN.cited, "zyp": ZYP.cited}
    if method := record["settings"]["indices"].get("trend_method"):
        text += " " + _(
            "The lag-1 autocorrelation of the yearly series was removed first, by iterative "
            "pre-whitening (%(wang)s; zyp's method %(method)s)."
        ) % {"wang": WANG_SWAIL.cited, "method": method}
        if record["settings"]["indices"].get("season"):
            text += " " + _("The seasonal series were treated in the same way.")
    return text


def paragraphs(record: dict) -> list[str]:
    """The methods text: the data, the checks, the indices and the trends. Empty when no
    station has results."""
    stations = calculated(record)
    if not stations:
        return []
    return [
        _data(record, stations),
        _quality(record, stations),
        _indices(record, stations),
        _trends(record),
    ]


def notes(record: dict) -> list[str]:
    """What to check before using the text: what it can't say, and what would make it wrong."""
    stations = calculated(record)
    out = [
        _("Say what you did about the values the quality checks reported."),
    ]
    old = [s["name"] for s in stations if "results" in s]
    if old:
        out.append(
            ngettext(
                "The results of %(names)s are from before your last change: calculate them "
                "again, or the text does not describe them.",
                "The results of %(count)s stations are from before your last change "
                "(%(names)s): calculate them again, or the text does not describe them.",
                len(old),
            )
            % {"count": len(old), "names": _short_list(old)}
        )
    left_out = [s["name"] for s in record["stations"] if "folder" not in s]
    if left_out:
        out.append(
            ngettext(
                "%(count)s station without results is not in the text: %(names)s.",
                "%(count)s stations without results are not in the text: %(names)s.",
                len(left_out),
            )
            % {"count": len(left_out), "names": _short_list(left_out)}
        )
    return out


def _short_list(names: list[str]) -> str:
    if len(names) <= MAX_NAMED:
        return _list(names)
    return _("%(names)s and %(count)s more") % {
        "names": ", ".join(names[:MAX_NAMED]),
        "count": len(names) - MAX_NAMED,
    }


# ---- the files ---------------------------------------------------------------------------


def text_file(record: dict) -> str:
    """``methods.txt``: the text, its references and what to check before using it."""
    parts = [
        _("Methods"),
        *paragraphs(record),
        _("References"),
        *[r.text for r in references(record)],
        _("Before you use this text"),
        _("Written from climpact_run.json. You are responsible for what you publish: check it."),
        *notes(record),
    ]
    return "\n\n".join(parts) + "\n"


_BIBTEX_TYPES = {
    "article": "article",
    "conference": "inproceedings",
    "software": "misc",
    "data": "misc",
}
_BIBTEX_ESCAPES = str.maketrans({c: f"\\{c}" for c in "&%$#_{}"})


def bibtex(works: list[Reference]) -> str:
    """BibTeX, in UTF-8. Titles are in double braces, so a style keeps their capitals."""
    out = []
    for r in works:
        where = {"article": "journal", "conference": "booktitle"}.get(r.kind, "publisher")
        # A group's name in braces is one name, not a first name and a family name.
        authors = [f"{f}, {g}" if g else f"{{{f}}}" for f, g in r.authors]
        fields = {
            "author": " and ".join(authors),
            "title": f"{{{r.title.translate(_BIBTEX_ESCAPES)}}}",
            where: r.journal.translate(_BIBTEX_ESCAPES),
            "year": str(r.year or ""),
            "volume": r.volume,
            "number": r.issue,
            "pages": r.pages.replace("–", "--"),
            "version": r.version,
            "doi": r.doi,
            "url": r.url,
            "urldate": r.accessed,
            "note": {"software": "Computer software", "data": "Data set"}.get(r.kind, ""),
        }
        lines = [f"  {name} = {{{value}}}," for name, value in fields.items() if value]
        out.append("\n".join([f"@{_BIBTEX_TYPES[r.kind]}{{{r.key},", *lines, "}"]))
    return "\n\n".join(out) + "\n"


_RIS_TYPES = {"article": "JOUR", "conference": "CPAPER", "software": "COMP", "data": "DATA"}


def ris(works: list[Reference]) -> str:
    """RIS: a tag, two spaces, a dash and a space, with CRLF line ends, as its format asks."""
    out = []
    for r in works:
        start, _dash, end = r.pages.partition("–")
        where = {"article": "JO", "conference": "T2"}.get(r.kind, "PB")
        tags = [
            ("TY", _RIS_TYPES[r.kind]),
            *[("AU", f"{family}, {given}" if given else family) for family, given in r.authors],
            ("TI", r.title),
            (where, r.journal),
            ("PY", str(r.year or "")),
            ("VL", r.volume),
            ("IS", r.issue),
            ("SP", start),
            ("EP", end),
            ("ET", r.version),
            ("DO", r.doi),
            ("UR", r.url),
            ("Y2", r.accessed.replace("-", "/")),
            ("ID", r.key),
        ]
        out += [f"{tag}  - {value}" for tag, value in tags if value]
        out += ["ER  - ", ""]
    return "\r\n".join(out) + "\r\n"
