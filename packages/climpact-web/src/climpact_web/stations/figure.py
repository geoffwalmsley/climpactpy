"""A figure for a paper (#413): the workspace's indices as panels (a), (b), (c) at a
journal's width.

The drawing is the core's (:mod:`climpact.figures`), so ``climpact figure`` makes the same
file from the same results. This module chooses the panels: the indices the trend grid
offers (``results.Card.main``, the series whose trend the grid shows) at the stations with
results, a panel for each index at each station, in the order of the command line's.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from django.utils.translation import gettext as _

from climpact_web.core import seasons
from climpact_web.stations import trend_grid, workspace_files

FIRST = 6  # the stations drawn until others are chosen


@dataclass
class StationChoice:
    slug: str
    name: str
    chosen: bool


@dataclass
class Figure:
    groups: list[dict]  # the indices offered, by theme, as the trend grid offers them
    index_count: int
    codes: list[str]  # the indices drawn
    stations: list[StationChoice]
    width: str  # "1" or "2": a journal's columns
    panels: list = field(default_factory=list)  # climpact.figures.Panel; [] with a problem
    problem: str = ""
    left_out: list[str] = field(default_factory=list)  # "Oxford Rain, TXx: no TX in the file"
    out_of_date: list[str] = field(default_factory=list)
    season: str = ""  # "Nov–Mar" when the values are over the season (#408)

    @property
    def slugs(self) -> list[str]:
        return [s.slug for s in self.stations if s.chosen]

    @property
    def mm(self) -> float:
        from climpact.figures import ONE_COLUMN, TWO_COLUMNS

        return ONE_COLUMN if self.width == "1" else TWO_COLUMNS

    @property
    def caption(self) -> str:
        """English, as the figure is."""
        from climpact.figures import caption

        return caption(self.panels)


def figure(
    items: list[workspace_files.Entry],
    wanted: list[str],
    slugs: list[str],
    width: str,
    seasonal: bool = False,
) -> Figure | None:
    """The figure of the indices ``wanted`` (else the grid's first) at the stations
    ``slugs`` (else the first six); None when no station has a trend to choose from.
    ``seasonal`` draws the values over the workspace's season (#408), as in the grid."""
    from climpact.figures import MAX_PANELS, Panel

    read = trend_grid.read(items, seasonal)
    every = [s for s in read.stations if s.has_results]
    offered = trend_grid.available(every)
    if not offered:
        return None
    by_code = {c.code: c for c in offered}
    codes = [c for c in dict.fromkeys(wanted) if c in by_code]
    codes = codes or [trend_grid.columns_for(offered, None)[0].code]
    known = {s.entry.station.slug for s in every}
    chosen = {s for s in slugs if s in known}
    if not chosen:
        # The first that have one of the indices, so that the page opens on a figure.
        having = [s for s in every if any(c in s.cards for c in codes)]
        chosen = {s.entry.station.slug for s in having[:FIRST]}

    groups: dict[str, dict] = {}
    for c in offered:
        groups.setdefault(c.theme, {"label": c.theme_label, "hue": c.hue, "items": []})
        groups[c.theme]["items"].append(c)
    out = Figure(
        groups=list(groups.values()),
        index_count=len(offered),
        codes=codes,
        stations=[
            StationChoice(s.entry.station.slug, s.entry.name, s.entry.station.slug in chosen)
            for s in every
        ],
        width="1" if width == "1" else "2",
        season=seasons.label(read.season) if read.seasonal else "",
    )
    drawn = [s for s in every if s.entry.station.slug in chosen]
    panels = []
    for code in codes:
        for s in drawn:
            card = s.cards.get(code)
            if card is None or card.main not in s.plots:
                why = trend_grid.why_not(s, by_code[code])
                out.left_out.append(
                    _("%(name)s, %(code)s: %(why)s")
                    % {"name": s.entry.name, "code": code, "why": why}
                )
                continue
            panels.append(Panel(s.entry.name, s.plots[card.main]))
    if not panels:
        out.problem = _("None of these stations has values of these indices.")
    elif len(panels) > MAX_PANELS:
        out.problem = _(
            "That makes %(count)s panels, one for each index at each station. A figure has "
            "at most %(most)s: choose fewer indices or stations."
        ) % {"count": len(panels), "most": MAX_PANELS}
    elif out.width == "1" and len(panels) > ONE_COLUMN_PANELS:
        out.problem = _(
            "One column has room for %(most)s panels and this makes %(count)s: choose two "
            "columns, or fewer indices or stations."
        ) % {"count": len(panels), "most": ONE_COLUMN_PANELS}
    else:
        out.panels = panels
        out.out_of_date = [s.entry.name for s in drawn if s.out_of_date]
    return out


# The rows that fit in climpact.figures.MAX_HEIGHT, one panel a row.
ONE_COLUMN_PANELS = 5
