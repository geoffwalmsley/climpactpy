"""Figures ready for a journal (``climpact.figures``, #413) and ``climpact figure``."""

import re
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("matplotlib")

from climpact import figures
from climpact.batch import run_station
from climpact.cli import main
from climpact.config import IndexParams, Season, StationMetadata
from climpact.figures import Panel, caption, draw_figure, figure_bytes, index_code, read_series
from climpact.plots import IndexPlot, index_plots
from climpact.report import _FolderTables
from climpact.trends import PlotTrend, plot_trend

PARAMS = IndexParams(season=Season(11, 3), rx_days=4, hdd_base=17.5)


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    """Two stations of 14 years, run with a season and parameters of their own: the output
    folder, and each one's tables."""
    folder = tmp_path_factory.mktemp("figures")
    out, tables = folder / "out", {}
    dates = pd.date_range("1990-01-01", "2003-12-31")
    for k, name in enumerate(("hill", "bay")):
        rng = np.random.default_rng(k)
        warm = (
            20 + 9 * np.sin((dates.day_of_year.to_numpy() - 100) / 58) + np.arange(len(dates)) / 900
        )
        tx = warm + rng.normal(0, 3, len(dates))
        tn = tx - rng.uniform(5, 10, len(dates))
        rain = rng.gamma(0.5, 6, len(dates))
        rows = zip(dates, rain, tx, tn, strict=True)
        path = folder / f"{name}.txt"
        path.write_text(
            "\n".join(f"{d.year} {d.month} {d.day} {p:.1f} {x:.1f} {m:.1f}" for d, p, x, m in rows)
        )
        metadata = StationMetadata(
            name, latitude=-30, longitude=150, base_start=1990, base_end=2003
        )
        run_station(path, metadata, PARAMS, out)
        tables[name] = _FolderTables(out / name, name)
    return out, tables


def series(n=30, slope=0.05, noise=0.3, units="degrees_C", name="txx_ANN", **more) -> IndexPlot:
    values = 20 + slope * np.arange(n) + np.random.default_rng(1).normal(0, noise, n)
    x = 1961 + np.arange(n, dtype=float)
    return IndexPlot(name, "x", units, x, values, "year", trend=plot_trend(values), **more)


# ---- names and numbers ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "code"),
    [("txx_ANN", "TXx"), ("rx4day_MON", "Rx4day"), ("r30mm_ANN", "R30mm"), ("cdd_ANN", "CDD"),
     ("3month_spi_MON", "SPI3"), ("TX90-HWN_ANN", "TX90-HWN"), ("txx_NDJFM", "TXx"),
     ("hddheat17.5_ANN", "HDDheat17.5"), ("tx2tn2_ANN", "TX2TN2"), ("TNgt0_ANN", "TNgt0")],
)  # fmt: skip
def test_an_index_has_its_usual_spelling(name, code):
    assert index_code(name) == code


def test_the_slope_is_per_decade_with_its_interval():
    plot = replace(series(), trend=PlotTrend(0.009, 0.025, 0.0414, 20, 0.01))
    assert figures.slope_text(plot) == "+0.25 °C per decade (0.09 to 0.41)"
    assert figures.significant(plot)
    plot = replace(plot, units="mm", trend=PlotTrend(-3.39, -0.6, 1.7, 20, 0.5))
    assert figures.slope_text(plot) == "−6.0 mm per decade (−33.9 to 17.0)"
    assert not figures.significant(plot)
    plot = replace(plot, units="%", trend=PlotTrend(-0.0001, -0.0002, 0.0, 20, 0.5))
    assert figures.slope_text(plot) == "0.00 pp per decade (0.00 to 0.00)"
    monthly = replace(
        series(), step="month", units="unitless", trend=PlotTrend(0, 0.001, 0.002, 0, 1)
    )
    assert figures.slope_text(monthly) == "+0.12 per decade (0.00 to 0.24)"


# ---- reading a run -------------------------------------------------------------------------


def test_every_series_reads_back_as_the_run_plots_it(runs):
    out, tables = runs
    drawn = [p for _stage, plots in index_plots(tables["hill"], PARAMS) for p in plots]
    drawn = [p for p in drawn if p.step != "day" and not p.name.startswith("day_of_")]
    assert len(drawn) > 100
    for plot in drawn:
        read = read_series(out, "hill", plot.name)
        assert (read.name, read.units, read.step, read.bars, read.period, read.x_label) == (
            plot.name, plot.units, plot.step, plot.bars, plot.period, plot.x_label
        )  # fmt: skip
        np.testing.assert_array_equal(read.values, plot.values)
        np.testing.assert_array_equal(read.x, plot.x)
        assert repr(read.trend) == repr(plot.trend)


def test_an_index_is_found_by_the_name_people_use(runs):
    out, _tables = runs
    for asked, found in (
        ("TXx", "txx_ANN"), ("txx", "txx_ANN"), ("txx_mon", "txx_MON"), ("SPI3", "3month_spi_MON"),
        ("TXx_NDJFM", "txx_NDJFM"), ("rx4day", "rx4day_ANN"), ("TX90-HWN", "TX90-HWN_ANN"),
    ):  # fmt: skip
        assert figures.find_series(out, "hill", asked) == found
    with pytest.raises(ValueError, match="hill has no index 'TX95t'"):
        figures.find_series(out, "hill", "TX95t")
    with pytest.raises(ValueError, match="run `climpact run` first"):
        figures.find_series(out, "nowhere", "TXx")


# ---- the figure ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("count", "width", "columns", "rows"),
    [(1, 90, 1, 1), (3, 90, 1, 3), (2, 180, 2, 1), (4, 180, 2, 2), (6, 180, 3, 2), (12, 180, 3, 4)],
)
def test_the_panels_are_laid_out_at_the_printed_size(count, width, columns, rows):
    panels = [Panel(f"Station {i}", series()) for i in range(count)]
    figure = draw_figure(panels, width)
    across, high = (inches * 25.4 for inches in figure.get_size_inches())
    assert across == pytest.approx(width) and high <= figures.MAX_HEIGHT
    lefts = {round(ax.get_position().x0, 4) for ax in figure.axes}
    tops = {round(ax.get_position().y1, 4) for ax in figure.axes}
    assert (len(figure.axes), len(lefts), len(tops)) == (count, columns, rows)


def test_no_text_is_smaller_than_7_points_or_off_the_figure():
    long = "A station with a name far too long for a panel of its own"
    plots = [series(name="TX90-HWN_ANN", units="heatwaves"), series(units="mm", name="prcptot_ANN")]
    for width, count in ((90, 5), (180, 6)):
        panels = [Panel(f"{long} {i}", plots[i % 2]) for i in range(count)]
        figure = draw_figure(panels, width)
        figure.canvas.draw()
        renderer = figure.canvas.get_renderer()
        texts = list(figure.texts)
        for ax in figure.axes:
            texts += [ax.yaxis.label, *ax.get_xticklabels(), *ax.get_yticklabels()]
        texts = [t for t in texts if t.get_text() and t.get_visible()]
        assert min(t.get_fontsize() for t in texts) >= 7
        names = [t for t in figure.texts if t.get_text().startswith("(")]
        assert len(names) == count and all(t.get_text().endswith("…") for t in names)
        for text in (*figure.texts, *(ax.yaxis.label for ax in figure.axes)):
            box = text.get_window_extent(renderer)
            assert box.x0 >= 0 and box.x1 <= figure.bbox.width
            assert box.y0 >= 0 and box.y1 <= figure.bbox.height


def test_panels_share_the_years_and_an_index_its_values():
    late = series(n=20)
    late = replace(late, x=late.x + 40)
    warm = replace(series(), values=series().values + 10)
    rain = series(units="mm", name="prcptot_ANN")
    figure = draw_figure([Panel("A", late), Panel("B", warm), Panel("A", rain)])
    limits = [(ax.get_xlim(), ax.get_ylim()) for ax in figure.axes]
    assert len({x for x, _y in limits}) == 1 and limits[0][0] == (1960.5, 2020.5)
    assert limits[0][1] == limits[1][1] != limits[2][1]


def test_a_trend_is_dashed_when_its_interval_includes_zero():
    sure, unsure = series(slope=0.1), series(slope=0.0, noise=2)
    figure = draw_figure([Panel("A", sure), Panel("B", unsure)])
    styles = [ax.get_lines()[1].is_dashed() for ax in figure.axes]
    assert styles == [False, True]
    without = draw_figure([Panel("A", sure)], trends=False)
    assert len(without.axes[0].get_lines()) == 1 and len(without.texts) == 1


def test_what_cannot_be_drawn_is_said():
    panel = Panel("A", series())
    for args, message in (
        (([], 90), "at least one panel"),
        (([panel] * 13, 180), "at most 12 panels, not 13"),
        (([panel], 300), "60 to 200 mm, not 300"),
        (([panel] * 2, 90, 2), "room for 1 to 1 columns"),
        (([panel] * 9, 90), "higher than 240 mm"),
    ):
        with pytest.raises(ValueError, match=message):
            draw_figure(*args)
    with pytest.raises(ValueError, match="pdf, svg or png, not 'jpg'"):
        figure_bytes([panel], "jpg")
    with pytest.raises(ValueError, match="300 dpi or more"):
        figure_bytes([panel], "png", dpi=150)
    with pytest.raises(ValueError, match="no years"):
        draw_figure([Panel("A", replace(series(), step="day"))])


def test_the_files_have_the_size_and_are_the_same_each_time():
    from io import BytesIO

    from PIL import Image

    panels = [Panel("A", series()), Panel("B", series(slope=0))]
    made = {kind: figure_bytes(panels, kind) for kind in figures.FORMATS}
    assert made == {kind: figure_bytes(panels, kind) for kind in figures.FORMATS}
    image = Image.open(BytesIO(made["png"]))
    assert image.width == pytest.approx(180 / 25.4 * 600, abs=2)
    assert image.info["dpi"][0] == pytest.approx(600, abs=1)
    box = re.search(rb"/MediaBox \[ 0 0 ([\d.]+) ([\d.]+) \]", made["pdf"])
    assert float(box[1]) / 72 * 25.4 == pytest.approx(180, abs=0.1)
    assert b"/FontFile2" in made["pdf"]  # the font is embedded, as journals ask
    assert made["svg"].startswith(b"<?xml") and b"<text" not in made["svg"]


# ---- the caption ---------------------------------------------------------------------------


def test_the_caption_says_what_the_panels_and_lines_are():
    sure, unsure = series(slope=0.1), series(slope=0, noise=2, name="su_ANN")
    lines = "Straight lines are Sen's slope"
    text = caption([Panel("A", sure), Panel("B", sure)])
    assert text.startswith(f"TXx at (a) A and (b) B. {lines}; the slope")
    text = caption([Panel("A", sure), Panel("A", unsure)])
    assert text.startswith("(a) TXx and (b) SU at A. ")
    assert "dashed where its 95% confidence interval includes zero" in text
    assert caption([Panel("A", sure), Panel("B", unsure)]).startswith(
        "(a) TXx at A and (b) SU at B."
    )
    season = replace(sure, period="Nov–Mar", x_label="Year the season starts in")
    text = caption([Panel("A", season)], trends=False)
    assert text.startswith("TXx, Nov–Mar at A. Seasons are at the year they start in. Calculated")
    assert lines not in text


# ---- the command line ----------------------------------------------------------------------


def test_the_command_draws_the_stations_of_a_folder(runs, tmp_path, capsys):
    out, _tables = runs
    path = tmp_path / "new" / "figure.pdf"
    assert (
        main(["figure", str(path), "--out", str(out), "--index", "TXx", "SPI3", "TXx_NDJFM"]) == 0
    )
    said = capsys.readouterr().out
    assert said.startswith(f"Wrote {path}\n(a) TXx at bay, (b) TXx at hill, (c) SPI3 at bay")
    panels = [
        Panel(s, read_series(out, s, i))
        for i in ("TXx", "SPI3", "TXx_NDJFM")
        for s in ("bay", "hill")
    ]
    assert path.read_bytes() == figure_bytes(panels, "pdf")

    path = tmp_path / "one.png"
    args = ["--station", "hill", "--index", "su", "--width", "1", "--dpi", "300", "--no-trends"]
    assert main(["figure", str(path), "--out", str(out), *args]) == 0
    panel = Panel("hill", read_series(out, "hill", "su"))
    assert path.read_bytes() == figure_bytes([panel], "png", 90, trends=False, dpi=300)


@pytest.mark.parametrize(
    ("args", "message"),
    [(["f.pdf", "--index", "nope"], "has no index 'nope'"),
     (["f.gif", "--index", "TXx"], "not 'gif'"),
     (["f.pdf", "--index", "TXx", "--station", "x"], "no indices in"),
     (["f.pdf", "--index", "TXx", "--width", "500"], "60 to 200 mm")],
)  # fmt: skip
def test_the_command_says_what_is_wrong(runs, capsys, args, message):
    out, _tables = runs
    assert main(["figure", *args, "--out", str(out)]) == 1
    assert message in capsys.readouterr().err
