"""Figures ready for a journal: index series as panels (a), (b), (c) at a printed size.

R's plots (:mod:`climpact.plots`) are a page each, with the station's coordinates, the
definition and the software in the picture. A paper asks for something else: a figure one
or two columns wide, text that can still be read at that size, several stations or indices
in labelled panels, and the words in the caption. :func:`write_figure` draws that, as PDF,
SVG or PNG, and :func:`caption` writes a caption to start from. Climpact for R has nothing
like it.

- A figure is ``90`` mm wide (one column) or ``180`` mm (two), or any width between
  :data:`MIN_WIDTH` and :data:`MAX_WIDTH`; at most :data:`MAX_HEIGHT` high.
- No text is smaller than :data:`SMALLEST` points at that size.
- The panels share the years, and those of the same index share the values' axis, so they
  can be compared by eye.
- Each panel has its series and Sen's slope, a solid line when the 95% interval excludes
  zero and a dashed one when it does not, with the slope per decade and its interval above.
- The font is DejaVu Sans, which comes with matplotlib: the figure is the same on every
  computer, and the same from ``climpact figure`` and from the web app, byte for byte.

The series and their trends are :class:`climpact.plots.IndexPlot`: those of a run
(:func:`climpact.plots.index_plots`), or read back from an output folder with
:func:`read_series`. Needs matplotlib (``pip install climpact[plots]``).
"""

from __future__ import annotations

import io
import math
import re
import threading
from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import numpy as np

from climpact.io.climpact_csv import read_climpact_csv
from climpact.io.output_files import _index_definitions, software_credit
from climpact.plots import (
    _AXIS,
    _DRY,
    _EHF_ASPECTS,
    _GRID,
    _HW_ASPECTS,
    _INK,
    _INK_2,
    _SERIES,
    _TREND,
    _TREND_ON_BARS,
    _UNIT_LABELS,
    _WET,
    IndexPlot,
    _series,
    require_matplotlib,
)

ONE_COLUMN, TWO_COLUMNS = 90.0, 180.0  # mm
MIN_WIDTH, MAX_WIDTH, MAX_HEIGHT = 60.0, 200.0, 240.0  # mm
SMALLEST = 7.0  # points: axis numbers and the trend; names and labels are larger
_NAMES = 8.0
MAX_PANELS = 12
FORMATS = ("pdf", "svg", "png")
MIN_DPI, DPI = 300, 600  # of a PNG

_drawing = threading.Lock()
_MM = 1 / 25.4  # inches
_PT = 1 / 72
# mm around and between the panels.
_PANEL, _LOWEST = 34.0, 32.0  # the axes' height, and the least when there are many rows
_LEFT, _LEFT_INNER, _RIGHT, _BOTTOM, _BELOW = 13.0, 13.0, 3.5, 3.5, 3.0


@dataclass(frozen=True)
class Panel:
    """One series of one station."""

    station: str  # as the figure names it
    plot: IndexPlot


# ---- names -------------------------------------------------------------------------------

_CODES = """FD TNlt2 TNltm2 TNltm20 ID SU TR GSL TXx TNn TNx TXn DTR WSDI CSDI TXgt50p TX10p
TX90p TN10p TN90p TMge5 TMlt5 TMge10 TMlt10 TXge30 TXge35 TX95t CDD CWD R10mm R20mm Rx1day
Rx5day PRCPTOT SDII R95p R99p R95pTOT R99pTOT TMm TXm TNm""".split()
_CODE_OF = {code.lower(): code for code in _CODES}
_WITH_NUMBER = (
    (re.compile(r"rx(\d+)day"), "Rx{}day", "mm"),
    (re.compile(r"r(\d+(?:\.\d+)?)mm"), "R{}mm", "days"),
    (re.compile(r"wsdi(\d+)"), "WSDI{}", "days"),
    (re.compile(r"csdi(\d+)"), "CSDI{}", "days"),
    (re.compile(r"tx(\d+)tn\d+"), "TX{0}TN{0}", "events"),
    (re.compile(r"txb(\d+)tnb\d+"), "TXb{0}TNb{0}", "events"),
    (re.compile(r"hddheat(.+)"), "HDDheat{}", "degree-days"),
    (re.compile(r"cddcold(.+)"), "CDDcold{}", "degree-days"),
    (re.compile(r"gddgrow(.+)"), "GDDgrow{}", "degree-days"),
)
_SCALE = re.compile(r"(\d+)month_(spi|spei)")
_SUFFIX = re.compile(r"_(ANN|MON|[JFMASOND]{2,11})$")
_MONTHS = re.compile(r"\((\w+) to (\w+)\)$")  # a season's file: "... (November to March)"


def index_code(series: str) -> str:
    """The usual spelling of a series' index: ``txx_ANN`` -> ``TXx``, ``rx3day_MON`` ->
    ``Rx3day``, ``3month_spi_MON`` -> ``SPI3``, ``TX90-HWN_ANN`` -> ``TX90-HWN``."""
    key = _SUFFIX.sub("", series)
    if key.lower() in _CODE_OF:
        return _CODE_OF[key.lower()]
    for pattern, template, _units in _WITH_NUMBER:
        if m := pattern.fullmatch(key):
            return template.format(m.group(1))
    if m := _SCALE.fullmatch(key):
        return f"{m.group(2).upper()}{m.group(1)}"
    return key


def _label(plot: IndexPlot) -> str:
    """The series as the figure names it: ``TXx``, ``TXx, monthly``, ``TXx, Nov–Mar``. SPI
    and SPEI are always monthly, and do not say so."""
    code = index_code(plot.name)
    if plot.period:
        return f"{code}, {plot.period}"
    return f"{code}, monthly" if plot.step == "month" and not plot.bars else code


def _units(key: str) -> str:
    """The units of index ``key`` as R labels them."""
    for row in _index_definitions():
        if row["Short.name"] == key:
            return row["Units"]
    for pattern, _template, units in _WITH_NUMBER:
        if pattern.fullmatch(key):
            return units
    if _SCALE.fullmatch(key):
        return "unitless"
    which, _dash, aspect = key.partition("-")
    if which in ("TX90", "TN90") and aspect in _HW_ASPECTS:
        return _HW_ASPECTS[aspect][2]
    if which == "EHF" and aspect in _EHF_ASPECTS:
        return _EHF_ASPECTS[aspect][1]
    return "days"  # an index of one's own: the days above or below a threshold


# ---- reading an output folder --------------------------------------------------------------


def find_series(out_dir: str | Path, station: str, index: str) -> str:
    """The series ``index`` names in ``<out_dir>/<station>/indices/``, whatever the case:
    ``TXx`` is ``txx_ANN`` (the yearly values, else the monthly ones), ``SPI3`` is
    ``3month_spi_MON``, ``txx_MON`` and ``txx_NDJFM`` are themselves."""
    folder = Path(out_dir) / station / "indices"
    if not folder.is_dir():
        raise ValueError(f"no indices in {Path(out_dir) / station}: run `climpact run` first")
    prefix = f"{station}_"
    names = [p.stem[len(prefix) :] for p in sorted(folder.glob("*.csv"))]
    names = [n for n in names if _SUFFIX.search(n)]
    wanted = index.lower()
    for name in names:
        if name.lower() == wanted:
            return name
    of_index = [n for n in names if wanted in (_SUFFIX.sub("", n).lower(), index_code(n).lower())]
    for suffix in ("_ANN", "_MON"):
        for name in of_index:
            if name.endswith(suffix):
                return name
    raise ValueError(f"{station} has no index {index!r}")


def _trend_method(folder: Path, station: str) -> str | None:
    """What the run removed autocorrelation with (``IndexParams.trend_method``, #410), from
    the file of those trends; None without one."""
    path = folder / "trend" / f"{station}_trend_prewhitened.csv"
    if not path.is_file():
        return None
    methods = read_climpact_csv(path).data["Method"].dropna()
    return str(methods.iloc[0]) if len(methods) else None


def read_series(out_dir: str | Path, station: str, index: str) -> IndexPlot:
    """The series ``index`` (see :func:`find_series`) of a station already run, read from
    its index file, with the trend :func:`climpact.plots.index_plots` gives it: without its
    autocorrelation when the run was calculated so (``--trend-method``)."""
    name = find_series(out_dir, station, index)
    table = read_climpact_csv(Path(out_dir) / station / "indices" / f"{station}_{name}.csv")
    key = _SUFFIX.sub("", name)
    description = table.metadata.get("Description", "")
    period = ""
    if "season" in table.data and (m := _MONTHS.search(description)):
        period = f"{m.group(1)[:3]}\N{EN DASH}{m.group(2)[:3]}"
    method = _trend_method(Path(out_dir) / station, station)
    plot = _series(name, description, _units(key), table.data, period=period, method=method)
    if plot is None:
        raise ValueError(f"{station} has no values of {index_code(name)}")
    if period and table.data["season"].astype(str).str.contains("/").any():
        plot = replace(plot, x_label="Year the season starts in")
    if _SCALE.fullmatch(key):
        plot = replace(plot, bars=True)
    return plot


# ---- numbers -------------------------------------------------------------------------------


def _fixed(value: float, places: int) -> str:
    """Half up from the number as written, with a real minus sign; never "-0.00"."""
    rounded = Decimal(repr(float(value))).quantize(
        Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP
    )
    return f"{abs(rounded) if rounded == 0 else rounded}".replace("-", "\N{MINUS SIGN}")


def slope_text(plot: IndexPlot) -> str:
    """``+0.25 °C per decade (0.09 to 0.41)``; empty without a trend."""
    trend = plot.trend
    if trend is None or not trend.valid:
        return ""
    decade = {"year": 10, "month": 120}[plot.step]
    places = 1 if plot.units in ("mm", "degree-days") else 2
    slope, lower, upper = (
        _fixed(v * decade, places) for v in (trend.slope, trend.lower, trend.upper)
    )
    if slope.strip("0.") and not slope.startswith("\N{MINUS SIGN}"):
        slope = f"+{slope}"
    units = _UNIT_LABELS.get(plot.units, plot.units)
    units = {"": "", "%": " pp"}.get(units, f" {units}")
    return f"{slope}{units} per decade ({lower} to {upper})"


def significant(plot: IndexPlot) -> bool:
    """The 95% interval of the trend excludes zero."""
    trend = plot.trend
    return trend is not None and trend.valid and (trend.lower > 0 or trend.upper < 0)


# ---- the caption ---------------------------------------------------------------------------


def _list(names: Sequence[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def caption(panels: Sequence[Panel], trends: bool = True) -> str:
    """A caption to start from: what each panel is, and what the lines mean."""
    stations = list(dict.fromkeys(p.station for p in panels))
    codes = list(dict.fromkeys(_label(p.plot) for p in panels))
    if len(panels) == 1:
        text = f"{codes[0]} at {stations[0]}."
    elif len(codes) == 1:
        text = (
            f"{codes[0]} at {_list([f'({_letter(i)}) {p.station}' for i, p in enumerate(panels)])}."
        )
    elif len(stations) == 1:
        text = f"{_list([f'({_letter(i)}) {_label(p.plot)}' for i, p in enumerate(panels)])}"
        text += f" at {stations[0]}."
    else:
        parts = [f"({_letter(i)}) {_label(p.plot)} at {p.station}" for i, p in enumerate(panels)]
        text = f"{_list(parts)}."
    if any(p.plot.x_label for p in panels):
        text += " Seasons are at the year they start in."
    drawn = [p.plot for p in panels if p.plot.trend is not None and p.plot.trend.valid]
    if trends and drawn:
        lines = "Straight lines are Sen's slope"
        sure = {significant(p) for p in drawn}
        if sure == {True, False}:
            lines += ", dashed where its 95% confidence interval includes zero"
        elif sure == {False}:
            lines += "; dashed, as its 95% confidence interval includes zero"
        text += f" {lines}; the slope and its interval are above each panel."
        if methods := sorted({p.trend.method for p in drawn if p.trend.method}):
            text += f" Autocorrelation was removed from yearly values first (zyp, {methods[0]})."
    return f"{text} Calculated with {software_credit()}."


def _letter(i: int) -> str:
    return "abcdefghijklmnopqrstuvwxyz"[i]


# ---- drawing -------------------------------------------------------------------------------


def _rc() -> dict:
    return {
        "font.family": "DejaVu Sans",
        "font.size": SMALLEST,
        "axes.edgecolor": _AXIS,
        "axes.linewidth": 0.6,
        "axes.labelcolor": _INK,
        "xtick.color": _INK_2,
        "ytick.color": _INK_2,
        "text.hinting": "none",
        "pdf.fonttype": 42,  # TrueType: the text can be searched, and edited
        "svg.fonttype": "path",  # the same shapes on a computer without the font
        "svg.hashsalt": "climpact",  # the same file each time
    }


def _check(panels: Sequence[Panel], width: float, columns: int | None) -> tuple[int, int]:
    """The columns and rows of the figure."""
    if not panels:
        raise ValueError("a figure needs at least one panel")
    if len(panels) > MAX_PANELS:
        raise ValueError(f"a figure has at most {MAX_PANELS} panels, not {len(panels)}")
    if not MIN_WIDTH <= width <= MAX_WIDTH:
        raise ValueError(f"the width is {MIN_WIDTH:g} to {MAX_WIDTH:g} mm, not {width:g}")
    if any(p.plot.step == "day" for p in panels):
        raise ValueError("TX95t is a value for each day of the year: it has no years to draw")
    most = max(1, int(width // 55))  # narrower than that the slope's text does not fit
    if columns is None:
        columns = min(most, 1 if len(panels) == 1 else 2 if len(panels) in (2, 4) else 3)
        if len(panels) > 3 and width < 170:
            columns = min(columns, 2)
    elif not 1 <= columns <= most:
        raise ValueError(f"{width:g} mm has room for 1 to {most} columns, not {columns}")
    columns = min(columns, len(panels))
    return columns, math.ceil(len(panels) / columns)


def _limits(plots: Sequence[IndexPlot], trends: bool) -> tuple[float, float]:
    low = min(float(np.nanmin(p.values)) for p in plots)
    high = max(float(np.nanmax(p.values)) for p in plots)
    for p in plots:
        if p.bars:
            low, high = min(low, 0.0), max(high, 0.0)
        if trends and p.trend is not None and p.trend.valid:
            ends = (p.trend.intercept, p.trend.intercept + p.trend.slope * (len(p.x) - 1))
            low, high = min(low, *ends), max(high, *ends)
    pad = 0.06 * (high - low) if high > low else 1.0
    return low - pad, high + pad


def _fit(text, room: float, renderer) -> None:
    """Shorten a text artist with an ellipsis until it is ``room`` pixels wide."""
    whole = text.get_text()
    end = len(whole)
    while text.get_window_extent(renderer).width > room and end > 4:
        end -= 1
        text.set_text(whole[:end].rstrip() + "…")


def _draw_series(ax, plot: IndexPlot, trends: bool) -> None:
    from matplotlib.collections import PolyCollection

    x, y = plot.x, plot.values
    if plot.bars:
        ok = ~np.isnan(y)
        half = 1 / 24 if plot.step == "month" else 0.5
        x0, x1, h = x[ok] - half, x[ok] + half, y[ok]
        zero = np.zeros_like(h)
        corners = np.stack([np.c_[x0, zero], np.c_[x0, h], np.c_[x1, h], np.c_[x1, zero]], 1)
        bars = PolyCollection(corners, linewidths=0, antialiaseds=False, zorder=2)
        bars.set_facecolors(np.where(h >= 0, _WET, _DRY))
        ax.add_collection(bars, autolim=False)
        ax.axhline(0, color=_AXIS, linewidth=0.6, zorder=2)
    else:
        monthly = plot.step == "month"
        ax.plot(
            x,
            y,
            color=_SERIES,
            linewidth=0.4 if monthly else 0.8,
            marker="o",
            markersize=0.8 if monthly else 1.8,
            markeredgewidth=0,
            zorder=3,
        )
    if trends and plot.trend is not None and plot.trend.valid:
        start = plot.trend.intercept
        ax.plot(
            [x[0], x[-1]],
            [start, start + plot.trend.slope * (len(x) - 1)],
            color=_TREND_ON_BARS if plot.bars else _TREND,
            linewidth=1.2,
            linestyle="-" if significant(plot) else (0, (4, 2)),
            zorder=4,
        )


def draw_figure(
    panels: Sequence[Panel],
    width: float = TWO_COLUMNS,
    columns: int | None = None,
    trends: bool = True,
):
    """The matplotlib figure of ``panels``, ``width`` mm wide; see :func:`write_figure`."""
    matplotlib = require_matplotlib()
    columns, rows = _check(panels, width, columns)
    with matplotlib.rc_context(_rc()):
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure
        from matplotlib.ticker import MaxNLocator

        plots = [p.plot for p in panels]
        one_station = len({p.station for p in panels}) == 1
        shown = trends and any(slope_text(p) for p in plots)
        # Above each panel: its name, and the slope under it.
        above = (_NAMES * 1.35 + (SMALLEST * 1.4 if shown else 0) + 5) * _PT / _MM
        room = (MAX_HEIGHT - _BOTTOM) / rows - above - _BELOW
        high = min(_PANEL if columns > 1 or rows > 1 else _PANEL * 1.4, room)
        if high < _LOWEST:
            raise ValueError(
                f"{len(panels)} panels in {columns} column{'s' if columns > 1 else ''} are "
                f"higher than {MAX_HEIGHT:g} mm: use fewer panels, or more columns in a wider "
                "figure"
            )
        height = rows * (above + high + _BELOW) + _BOTTOM
        figure = Figure(figsize=(width * _MM, height * _MM), dpi=MIN_DPI, facecolor="white")
        renderer = FigureCanvasAgg(figure).get_renderer()

        across = (width - _LEFT - _RIGHT - (columns - 1) * _LEFT_INNER) / columns
        first = min(float(p.x[0]) - (0.5 if p.step == "year" else 0) for p in plots)
        last = max(float(p.x[-1]) + (0.5 if p.step == "year" else 0) for p in plots)
        shared = {
            label: _limits([p for p in plots if _label(p) == label], trends)
            for label in {_label(p) for p in plots}
        }
        for i, panel in enumerate(panels):
            row, column = divmod(i, columns)
            plot, label = panel.plot, _label(panel.plot)
            left = _LEFT + column * (across + _LEFT_INNER)
            top = height - row * (above + high + _BELOW) - above
            ax = figure.add_axes(
                (left / width, (top - high) / height, across / width, high / height)
            )
            ax.set_autoscale_on(False)
            ax.grid(axis="y", color=_GRID, linewidth=0.5)
            ax.set_axisbelow(True)
            for side in ("top", "right"):
                ax.spines[side].set_visible(False)
            ax.set_xlim(first, last)
            ax.set_ylim(*shared[label])
            # A year is about 6 mm wide at 7 points.
            ax.xaxis.set_major_locator(
                MaxNLocator(nbins=max(2, int(across // 8)), integer=True, steps=[1, 2, 5, 10])
            )
            ax.yaxis.set_major_locator(MaxNLocator(nbins=max(3, int(high // 7))))
            ax.tick_params(length=2, width=0.6, pad=2, labelsize=SMALLEST)
            ax.tick_params(axis="x", labelbottom=i + columns >= len(panels))
            _draw_series(ax, plot, trends)

            units = _UNIT_LABELS.get(plot.units, plot.units)
            ax.set_ylabel(f"{label} ({units})" if units else label, fontsize=SMALLEST, labelpad=2)

            # The names start at the axis label's edge, so that long ones fit.
            edge = (left - _LEFT + 1) / width
            limit = (across + _LEFT - 1) * _MM * figure.dpi
            y = (top + 1.8 + (SMALLEST * 1.4 * _PT / _MM if shown else 0)) / height
            name = f"({_letter(i)}) {label if one_station else panel.station}"
            if len(panels) == 1:
                name = panel.station
            text = figure.text(edge, y, name, fontsize=_NAMES, weight="bold", color=_INK)
            _fit(text, limit, renderer)
            if shown:
                y = (top + 1.8) / height
                words = slope_text(plot) or "too few values for a trend"
                figure.text(edge, y, words, fontsize=SMALLEST, color=_INK_2)
        return figure


def figure_bytes(
    panels: Sequence[Panel],
    kind: str = "pdf",
    width: float = TWO_COLUMNS,
    columns: int | None = None,
    trends: bool = True,
    dpi: int = DPI,
) -> bytes:
    """The figure as a file of ``kind`` (one of :data:`FORMATS`); see
    :func:`write_figure`."""
    if kind not in FORMATS:
        raise ValueError(f"a figure is {', '.join(FORMATS[:-1])} or {FORMATS[-1]}, not {kind!r}")
    if dpi < MIN_DPI:
        raise ValueError(f"a figure for a journal needs {MIN_DPI} dpi or more, not {dpi}")
    matplotlib = require_matplotlib()
    # No date, so that the same panels make the same file.
    made = {
        "pdf": {"Creator": software_credit(), "CreationDate": None},
        "svg": {"Creator": software_credit(), "Date": None},
        "png": {"Software": software_credit()},
    }[kind]
    out = io.BytesIO()
    # matplotlib's settings are the process's: one figure at a time in a web server.
    with _drawing, matplotlib.rc_context(_rc()):
        figure = draw_figure(panels, width, columns, trends)
        figure.savefig(out, format=kind, dpi=dpi, metadata=made)
    return out.getvalue()


def write_figure(
    path: str | Path,
    panels: Sequence[Panel],
    width: float = TWO_COLUMNS,
    columns: int | None = None,
    trends: bool = True,
    dpi: int = DPI,
) -> Path:
    """Draw ``panels`` as one figure and write it to ``path``, whose ending says the
    format: ``.pdf``, ``.svg`` or ``.png``.

    ``width`` is the printed width in mm, ``columns`` the panels side by side (default: as
    many as suit the width and their number), ``trends=False`` leaves Sen's slope out, and
    ``dpi`` is a PNG's resolution. Raises ``ValueError`` for what cannot be drawn. Needs
    matplotlib.
    """
    path = Path(path)
    data = figure_bytes(panels, path.suffix.lower().lstrip("."), width, columns, trends, dpi)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


__all__ = [
    "ONE_COLUMN",
    "TWO_COLUMNS",
    "Panel",
    "caption",
    "draw_figure",
    "figure_bytes",
    "find_series",
    "index_code",
    "read_series",
    "write_figure",
]
