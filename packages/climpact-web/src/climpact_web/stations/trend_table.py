"""The trend table (#415): the trend grid's indices as a table ready to paste into a paper.

Stations are rows and indices columns, as in the grid. Each cell is Sen's slope per decade,
rounded as every page rounds it (:mod:`climpact_web.core.numbers`), with an asterisk when its
95% interval excludes zero and the interval under it; a caption says the period, the method
and what the marks mean. The values are the grid's own (``results.Card.trend``), which are the
workspace's Trends file's before rounding.

One :class:`Table` makes them all: the page (stations/workspace_table.html, whose table Copy
copies), and the files: Word (:func:`docx`, three rules as journals ask), Excel (:func:`xlsx`,
numbers, not text), LaTeX (:func:`latex`, booktabs) and CSV (:func:`csv_text`).
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass, field
from xml.sax.saxutils import escape

from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from climpact_web.core import numbers
from climpact_web.help.indices import index_for_output
from climpact_web.stations import trend_grid, workspace_files

MARK = "*"  # the 95% interval excludes zero
NONE = "–"


@dataclass
class Column:
    code: str
    title: str
    units: str  # the slope's, per decade: "°C", "pp"; "" without
    decimals: int
    percentiles: bool = False  # made from the base period's

    @property
    def under(self) -> str:
        """What the header has under the code: "(°C)"."""
        return f"({self.units})" if self.units else ""


@dataclass
class Cell:
    slope: float | None = None  # rounded, per decade; None without a trend
    lower: float | None = None
    upper: float | None = None
    significant: bool = False
    text: str = NONE  # "+0.25"
    interval: str = ""  # "0.09 to 0.41"
    why: str = ""  # without a trend, for the page's title

    @property
    def marked(self) -> str:
        """The slope with its asterisk: "+0.25*"."""
        return self.text + (MARK if self.significant else "")


@dataclass
class Row:
    name: str
    cells: list[Cell]


@dataclass
class Table:
    columns: list[Column]
    rows: list[Row]
    caption: str
    notes: list[str]
    intervals: bool = True
    left_out: list[str] = field(default_factory=list)  # stations without results


# ---- making it ---------------------------------------------------------------------------------


def _cell(card, column: Column) -> Cell:
    trend = card.trend if card is not None else None
    if trend is None:
        return Cell(why=_("not calculated"))
    if not trend.get("valid"):
        return Cell(why=_("too few values for a trend"))
    return Cell(
        slope=numbers.rounded(trend["slope"], column.decimals),
        lower=numbers.rounded(trend["lower"], column.decimals),
        upper=numbers.rounded(trend["upper"], column.decimals),
        significant=trend["significant"],
        text=trend["slope_text"],
        interval=trend["interval_text"],
    )


def _years(stations, columns: list[Column]) -> tuple[int, int, bool] | None:
    """The first and last year of the trends, and whether they are the same for them all."""
    spans = set()
    for s in stations:
        for c in columns:
            card = s.cards.get(c.code)
            plot = s.plots.get(card.main) if card is not None else None
            if plot is not None and card.trend.get("valid") and len(plot.x):
                spans.add((int(plot.x[0]), int(plot.x[-1])))
    if not spans:
        return None
    return min(a for a, _b in spans), max(b for _a, b in spans), len(spans) == 1


def caption(count: int, years, intervals: bool) -> str:
    """ "Trends per decade in climate indices at 10 stations, 1961–2020 (Sen's slope, with its
    95% confidence interval)." """
    text = ngettext(
        "Trends per decade in climate indices at %(count)s station",
        "Trends per decade in climate indices at %(count)s stations",
        count,
    ) % {"count": count}
    if years is not None:
        first, last, same = years
        if same:
            text = _("%(text)s, %(first)s–%(last)s") % {"text": text, "first": first, "last": last}
        else:
            text = _("%(text)s, each over its own years between %(first)s and %(last)s") % {
                "text": text,
                "first": first,
                "last": last,
            }
    if intervals:
        return _("%(text)s (Sen's slope, with its 95%% confidence interval).") % {"text": text}
    return _("%(text)s (Sen's slope).") % {"text": text}


def _inside(title: str) -> str:
    """A short name inside a sentence: "hottest day", but "SPI over 3 months"."""
    return title[:1].lower() + title[1:] if title[1:2].islower() else title


def notes(table_rows: list[Row], columns: list[Column], base, stale, method, version) -> list[str]:
    """The lines under the table: what the marks and the codes mean, and what made it."""
    from climpact.io.output_files import CITE_URL, SOFTWARE_NAME

    out = [_("* The 95% confidence interval excludes zero.")]
    if any(c.slope is None for r in table_rows for c in r.cells):
        out.append(_("– No trend: too few values, or the station does not measure the variable."))
    if any(c.units == _("pp") for c in columns):
        out.append(_("pp: percentage points."))
    names = "; ".join(f"{c.code}, {_inside(c.title)}" for c in columns)
    out.append(_("%(names)s.") % {"names": names})
    if method:
        out.append(
            _("Autocorrelation was removed from yearly values first (zyp, %(method)s).")
            % {"method": method}
        )
    if base and any(c.percentiles for c in columns):
        out.append(
            _("Percentile indices use the base period %(start)s–%(end)s.")
            % {"start": base[0], "end": base[1]}
        )
    if stale:
        out.append(
            _("Out of date, from before the last change: %(names)s.") % {"names": ", ".join(stale)}
        )
    out.append(
        _("Calculated with %(software)s %(version)s (%(url)s).")
        % {"software": SOFTWARE_NAME, "version": version, "url": CITE_URL}
    )
    return out


def table(
    items: list[workspace_files.Entry],
    wanted: list[str] | None,
    base: tuple[int, int] | None,
    version: str,
    intervals: bool = True,
) -> Table | None:
    """The table of the stations' indices ``wanted`` (else the grid's own), a row a station
    with results, in the grid's order; None when no station has a trend."""
    every = trend_grid._stations(items)
    stations = [s for s in every if s.has_results]
    choices = trend_grid.columns_for(trend_grid.available(every), wanted)
    if not stations or not choices:
        return None
    columns = []
    for c in choices:
        card = next(s.cards[c.code] for s in stations if c.code in s.cards)
        info = index_for_output(c.key)
        places = numbers.slope_decimals(card.units)
        columns.append(
            Column(c.code, c.title, c.units, places, bool(info is not None and info.base_period))
        )
    rows = [Row(s.entry.name, [_cell(s.cards.get(c.code), c) for c in columns]) for s in stations]
    stale = [s.entry.name for s in stations if s.out_of_date]
    methods = {getattr(s.entry.source.params, "trend_method", None) for s in stations} - {None}
    return Table(
        columns=columns,
        rows=rows,
        caption=caption(len(rows), _years(stations, columns), intervals),
        notes=notes(rows, columns, base, stale, ", ".join(sorted(methods)), version),
        intervals=intervals,
        left_out=[s.entry.name for s in every if not s.has_results],
    )


# ---- CSV ---------------------------------------------------------------------------------------


def _plain(value: float | None, decimals: int) -> str:
    return "" if value is None else f"{value:.{decimals}f}"


def csv_text(t: Table) -> str:
    """The rounded numbers with a point and a plain minus, in columns of their own."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    header = ["station"]
    for c in t.columns:
        per = f"{c.code} ({c.units}/decade)" if c.units else f"{c.code} (per decade)"
        header.append(per)
        if t.intervals:
            header += [f"{c.code} lower 95%", f"{c.code} upper 95%"]
        header.append(f"{c.code} significant")
    writer.writerow(header)
    for r in t.rows:
        row = [r.name]
        for c, column in zip(r.cells, t.columns, strict=True):
            row.append(_plain(c.slope, column.decimals))
            if t.intervals:
                row += [_plain(c.lower, column.decimals), _plain(c.upper, column.decimals)]
            row.append("" if c.slope is None else "yes" if c.significant else "no")
        writer.writerow(row)
    return out.getvalue()


# ---- LaTeX -------------------------------------------------------------------------------------

_TEX = {
    "\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_",
    "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
    "°": r"$^{\circ}$", "²": r"$^{2}$", numbers.MINUS: r"$-$", numbers.NBSP: "~", "–": "--",
    "≥": r"$\geq$", "≤": r"$\leq$", ">": r"$>$", "<": r"$<$",
    "[": "{[}", "*": "{*}",  # after a row's end they would be its options
}  # fmt: skip


def tex(text: str) -> str:
    return "".join(_TEX.get(ch, ch) for ch in text)


def latex(t: Table) -> str:
    """A ``table`` with booktabs' three rules, to paste into a paper."""
    n = len(t.columns)
    codes = " & ".join(["", *(tex(c.code) for c in t.columns)])
    units = " & ".join(["", *(tex(c.under) for c in t.columns)])
    lines = [
        r"% Needs \usepackage{booktabs}." + (r" Wide: consider pdflscape." if n > 8 else ""),
        r"\begin{table}",
        r"  \centering",
        rf"  \caption{{{tex(t.caption)}}}",
        r"  \footnotesize",
        r"  \setlength{\tabcolsep}{4pt}",
        rf"  \begin{{tabular}}{{l{'c' * n}}}",
        r"    \toprule",
        rf"    {codes} \\",
        rf"    {units} \\",
        r"    \midrule",
    ]
    for r in t.rows:
        slopes = [
            tex(c.text) + (MARK if c.significant else "") if c.slope is not None else "--"
            for c in r.cells
        ]
        lines.append(rf"    {' & '.join([tex(r.name), *slopes])} \\")
        if t.intervals:
            within = [rf"{{\scriptsize {tex(c.interval)}}}" if c.interval else "" for c in r.cells]
            lines.append(rf"    {' & '.join(['', *within])} \\[2pt]")
    lines += [r"    \bottomrule", r"  \end{tabular}", "", r"  \medskip"]
    lines.append(rf"  \parbox{{\linewidth}}{{\footnotesize {tex(' '.join(t.notes))}}}")
    lines.append(r"\end{table}")
    return "\n".join(lines) + "\n"


# ---- Excel -------------------------------------------------------------------------------------


def _text(cell, value: str) -> None:
    """A text as text: a station called "=1+1" is not a formula."""
    cell.value = value
    cell.data_type = "s"


def xlsx(t: Table) -> bytes:
    """A sheet of numbers, each shown with the table's places, sign and asterisk; the
    interval's ends in columns of their own."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, Side
    from openpyxl.utils import get_column_letter

    book = Workbook()
    sheet = book.active
    sheet.title = _("Trends")
    thin = Side("thin")
    _text(sheet.cell(1, 1), t.caption)
    sheet.cell(1, 1).font = Font(bold=True)
    step = 3 if t.intervals else 1
    wide = 1 + step * len(t.columns)
    _text(sheet.cell(3, 1), _("Station"))
    for k, c in enumerate(t.columns):
        at = 2 + step * k
        _text(sheet.cell(3, at), c.code)
        _text(sheet.cell(4, at), _("%(units)s per decade") % {"units": c.units}
              if c.units else _("per decade"))  # fmt: skip
        if t.intervals:
            sheet.merge_cells(start_row=3, start_column=at, end_row=3, end_column=at + 2)
            _text(sheet.cell(4, at + 1), _("lower 95%"))
            _text(sheet.cell(4, at + 2), _("upper 95%"))
        sheet.cell(3, at).alignment = Alignment(horizontal="center")
    for i, r in enumerate(t.rows):
        line = 5 + i
        _text(sheet.cell(line, 1), r.name)
        for k, (c, column) in enumerate(zip(r.cells, t.columns, strict=True)):
            at = 2 + step * k
            if c.slope is None:
                _text(sheet.cell(line, at), NONE)
                sheet.cell(line, at).alignment = Alignment(horizontal="right")
                continue
            places = "0." + "0" * column.decimals
            mark = f"\\{MARK}" if c.significant else ""
            cell = sheet.cell(line, at, c.slope)
            cell.number_format = f"+{places}{mark};-{places}{mark};{places}{mark}"
            cell.font = Font(bold=c.significant)  # some previews leave the asterisk out
            if t.intervals:
                for offset, value in ((1, c.lower), (2, c.upper)):
                    sheet.cell(line, at + offset, value).number_format = places
    last = 4 + len(t.rows)
    for at in range(1, wide + 1):
        sheet.cell(3, at).border = Border(top=thin)
        sheet.cell(4, at).border = Border(bottom=thin)
        sheet.cell(last, at).border = Border(bottom=thin)
        for line in (3, 4):
            sheet.cell(line, at).font = Font(bold=line == 3)
        sheet.column_dimensions[get_column_letter(at)].width = 14
    longest = max(len(r.name) for r in t.rows)
    sheet.column_dimensions["A"].width = min(max(longest + 2, 14), 40)
    for i, note in enumerate(t.notes):
        _text(sheet.cell(last + 2 + i, 1), note)
    sheet.freeze_panes = "B5"
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


# ---- Word --------------------------------------------------------------------------------------

_W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_PACKAGE = {
    "[Content_Types].xml": (
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/'
        'vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/styles.xml" ContentType="application/'
        'vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/></Types>'
    ),
    "_rels/.rels": (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
        'relationships/officeDocument" Target="word/document.xml"/></Relationships>'
    ),
    "word/_rels/document.xml.rels": (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
        'relationships/styles" Target="styles.xml"/></Relationships>'
    ),
    "word/styles.xml": (
        f"<w:styles {_W}><w:docDefaults><w:rPrDefault><w:rPr>"
        '<w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:cs="Times New Roman" '
        'w:eastAsia="Times New Roman"/><w:sz w:val="20"/></w:rPr></w:rPrDefault></w:docDefaults>'
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
        '<w:name w:val="Normal"/></w:style>'
        '<w:style w:type="paragraph" w:styleId="Caption"><w:name w:val="caption"/>'
        '<w:basedOn w:val="Normal"/><w:pPr><w:keepNext/><w:spacing w:after="120"/></w:pPr>'
        "</w:style></w:styles>"
    ),
}
# A4 in twentieths of a point, and its margins.
_PAGE, _MARGIN = (11906, 16838), 1134


def _run(text: str, size: int = 0, bold: bool = False) -> str:
    look = ("<w:b/>" if bold else "") + (f'<w:sz w:val="{size}"/>' if size else "")
    look = f"<w:rPr>{look}</w:rPr>" if look else ""
    # A control character has no place in XML, and would make a file Word cannot open.
    clean = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
    return f'<w:r>{look}<w:t xml:space="preserve">{escape(clean)}</w:t></w:r>'


def _box(lines: list[str], wide: int, edges: str = "", align: str = "center") -> str:
    borders = "".join(f'<w:{e} w:val="single" w:sz="8" w:space="0" w:color="auto"/>'
                      for e in edges.split())  # fmt: skip
    borders = f"<w:tcBorders>{borders}</w:tcBorders>" if borders else ""
    body = "".join(f'<w:p><w:pPr><w:jc w:val="{align}"/></w:pPr>{x}</w:p>' for x in lines)
    return f'<w:tc><w:tcPr><w:tcW w:w="{wide}" w:type="dxa"/>{borders}</w:tcPr>{body}</w:tc>'


def docx(t: Table) -> bytes:
    """A Word document of the caption, the table (a real one, with three rules and a header
    that repeats on each page) and the notes; on its side when there are many indices."""
    n = len(t.columns)
    lying = n > 6
    across, down = _PAGE[::-1] if lying else _PAGE
    room = across - 2 * _MARGIN
    name = min(2600, room // 3)
    each = (room - name) // n
    size = 18 if n <= 8 else 16 if n <= 12 else 12
    head = [_box([_run(_("Station"), size, True)], name, "top bottom", "left")]
    for c in t.columns:
        lines = [_run(c.code, size, True), _run(c.under, size)]
        head.append(_box(lines, each, "top bottom"))
    fixed = "<w:trPr><w:cantSplit/>{}</w:trPr>"
    rows = [f"<w:tr>{fixed.format('<w:tblHeader/>')}{''.join(head)}</w:tr>"]
    for i, r in enumerate(t.rows):
        edge = "bottom" if i == len(t.rows) - 1 else ""
        cells = [_box([_run(r.name, size)], name, edge, "left")]
        for c in r.cells:
            lines = [_run(c.marked, size)]
            if t.intervals and c.interval:
                lines.append(_run(c.interval, max(size - 4, 11)))
            cells.append(_box(lines, each, edge))
        rows.append(f"<w:tr>{fixed.format('')}{''.join(cells)}</w:tr>")
    grid = f'<w:gridCol w:w="{name}"/>' + f'<w:gridCol w:w="{each}"/>' * n
    turned = ' w:orient="landscape"' if lying else ""
    body = (
        f'<w:p><w:pPr><w:pStyle w:val="Caption"/></w:pPr>{_run(t.caption)}</w:p>'
        f'<w:tbl><w:tblPr><w:tblW w:w="{name + each * n}" w:type="dxa"/>'
        '<w:tblLayout w:type="fixed"/><w:tblCellMar><w:left w:w="40" w:type="dxa"/>'
        '<w:right w:w="40" w:type="dxa"/></w:tblCellMar></w:tblPr>'
        f"<w:tblGrid>{grid}</w:tblGrid>{''.join(rows)}</w:tbl>"
        f'<w:p><w:pPr><w:spacing w:before="120"/></w:pPr>{_run(" ".join(t.notes), 16)}</w:p>'
        f'<w:sectPr><w:pgSz w:w="{across}" w:h="{down}"{turned}/>'
        f'<w:pgMar w:top="{_MARGIN}" w:right="{_MARGIN}" w:bottom="{_MARGIN}" '
        f'w:left="{_MARGIN}" w:header="708" w:footer="708" w:gutter="0"/></w:sectPr>'
    )
    parts = {
        **_PACKAGE,
        "word/document.xml": f"<w:document {_W}><w:body>{body}</w:body></w:document>",
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for path, xml in parts.items():
            z.writestr(path, _HEAD + xml)
    return out.getvalue()


# The files, by their ending: how each is made and its type.
FILES = {
    "docx": (docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "xlsx": (xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "tex": (latex, "application/x-tex; charset=utf-8"),
    "csv": (csv_text, "text/csv; charset=utf-8"),
}
