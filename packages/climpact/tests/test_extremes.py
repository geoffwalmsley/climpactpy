"""Return levels (#416, ``climpact.extremes``) against R's extRemes, on the yearly maxima of
the reference runs (``data/r_return_levels.R``), the rules for what is refused, and
``climpact return-levels``. Climpact for R has no return levels."""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pytest

from climpact import extremes
from climpact.cli import main
from climpact.extremes import ReturnLevelError, fit_gev, return_levels

DATA = Path(__file__).parent / "data"
PERIODS = extremes.PERIODS


@dataclass
class Reference:
    name: str
    years: list[int] = field(default_factory=list)
    y: list[float] = field(default_factory=list)
    fit: list[float] = field(default_factory=list)
    trend: list[float] = field(default_factory=list)
    level: dict[int, list[float]] = field(default_factory=dict)
    profile: dict[int, list[float]] = field(default_factory=dict)
    last: dict[int, list[float]] = field(default_factory=dict)


def _r_output() -> list[Reference]:
    out: list[Reference] = []
    for line in (DATA / "r_return_levels.txt").read_text().splitlines():
        kind, *words = line.split()
        if kind == "#":
            continue
        if kind == "series":
            out.append(Reference("-".join(words)))
        elif kind == "year":
            out[-1].years = [int(w) for w in words]
        else:
            keyed = kind in ("level", "profile", "last")
            period = int(words.pop(0)) if keyed else 0
            numbers = [math.nan if w == "NA" else float.fromhex(w) for w in words]
            if keyed:
                getattr(out[-1], kind)[period] = numbers
            else:
                setattr(out[-1], kind, numbers)
    return out


R = _r_output()


@pytest.mark.parametrize("r", R, ids=lambda r: r.name)
def test_the_fits_and_levels_are_those_of_extremes(r):
    fit, moving = fit_gev(r.y), fit_gev(r.y, r.years)
    # Never a worse fit than R's, whose optimiser stops a little earlier.
    assert -1e-2 < fit.nll - r.fit[3] < 1e-6
    assert -2e-2 < moving.nll - r.trend[4] < 1e-6
    assert (fit.location, fit.scale) == pytest.approx(r.fit[:2], rel=5e-3)
    assert fit.shape == pytest.approx(r.fit[2], abs=5e-3)
    for period in PERIODS:
        assert fit.level(period) == pytest.approx(r.level[period][0], rel=5e-3)
        assert moving.level(period) == pytest.approx(r.last[period][0], rel=1e-2)


@pytest.mark.parametrize("r", R, ids=lambda r: r.name)
def test_the_intervals_are_the_profile_likelihoods(r):
    y, fit = np.array(r.y), fit_gev(r.y)
    for period in PERIODS:
        bounds = extremes._interval(y, fit, period)
        assert bounds == pytest.approx(r.profile[period], rel=1e-5)
        assert bounds[0] < fit.level(period) < bounds[1]
        # extRemes' own, where it finds one. For a heavy tail its search for the best fit
        # stops early and its upper end is too low (TECHNICAL.md, "Return levels").
        lower, upper = r.level[period][1:]
        if not math.isnan(lower):
            assert bounds[0] == pytest.approx(lower, rel=3e-2)
            assert bounds[1] > upper * 0.97
            if fit.shape < 0.15:
                assert bounds[1] == pytest.approx(upper, rel=3e-2)


@pytest.mark.parametrize("name", ["potsdam-txx", "minneapolis-rx1day"])
def test_an_interval_with_a_trend_ends_where_a_global_search_says(name):
    """extRemes gives no profile interval for a level with a trend, so the best fit at each
    end is searched for over all the parameters."""
    from scipy.optimize import differential_evolution

    r = next(r for r in R if r.name == name)
    y, t = np.array(r.y), np.array(r.years) - r.years[-1]
    fit, period = fit_gev(y, t), 50
    gumbel = -math.log1p(-1 / period)
    for level in extremes._interval(y, fit, period, t):

        def nll(p, level=level):
            above, shape, slope = p
            lowest = max(0, np.max(shape * (level - y + slope * t))) * gumbel**shape
            scale = lowest + math.exp(above)
            location = level - extremes._offset(scale, shape, period)
            return extremes._nll(y, location + slope * t, scale, shape)

        limits = [(-8, 5), (-0.95, 2), (fit.trend - 2, fit.trend + 2)]
        best = differential_evolution(nll, limits, seed=1, tol=1e-12, popsize=20).fun
        assert 2 * (best - fit.nll) == pytest.approx(extremes._CHI2, abs=1e-4)


def test_the_reference_has_the_runs():
    assert len(R) >= 40 and {name.split("-")[1] for name in (r.name for r in R)} == {
        "txx", "rx1day", "rx5day"
    }  # fmt: skip


# ---- what is given and what is refused --------------------------------------------------------


def gev(n: int, trend: float = 0.0, shape: float = 0.1, seed: int = 1) -> tuple[list, np.ndarray]:
    u = np.random.default_rng(seed).uniform(size=n)
    y = 50 + 10 * ((-np.log(u)) ** -shape - 1) / shape + trend * np.arange(n)
    return list(range(2021 - n, 2021)), y


def test_the_longest_return_period_is_twice_the_record():
    years, y = gev(40)
    y[3] = np.nan
    found = return_levels(years, y, periods=(100, 2, 50, 79, 78, 2))
    assert found.years == 39
    assert [v.period for v in found.levels] == [2, 50, 78] and found.too_long == [79, 100]
    assert all(v.lower < v.level < v.upper for v in found.levels)
    with pytest.raises(ReturnLevelError, match="78 years at most"):
        return_levels(years, y, periods=(100,))


def test_too_little_to_go_on_is_refused():
    years, y = gev(29)
    with pytest.raises(ReturnLevelError, match="29 years have a value, and return levels need 30"):
        return_levels(years, y)
    with pytest.raises(ReturnLevelError, match="the same value"):
        return_levels(range(40), [5.0] * 40)
    with pytest.raises(ReturnLevelError, match="longer than 1 year"):
        return_levels(*gev(40), periods=(1,))
    # A hard upper limit, close to which the values crowd: the theory does not hold.
    values = 40 - np.random.default_rng(2).uniform(size=100) ** 1.2
    with pytest.raises(ReturnLevelError, match="no reliable interval"):
        return_levels(range(100), values)


def test_a_trend_gives_the_levels_of_the_last_year_too():
    steady = return_levels(*gev(60))
    assert not steady.has_trend and steady.last == []
    found = return_levels(*gev(60, trend=1.0))
    assert found.has_trend and found.trend_p < 0.001
    assert found.trend_fit.trend == pytest.approx(1.0, abs=0.2)
    assert [v.period for v in found.last] == [v.period for v in found.levels]
    # The climate of the last year has moved on from the record's.
    assert found.last[0].level > found.levels[0].level + 20
    assert all(v.lower < v.level < v.upper for v in found.last)


# ---- the command line -------------------------------------------------------------------------


@pytest.fixture
def out(tmp_path):
    """The output folder of a run of two stations, one with too few years."""
    for station, n in (("hill", 60), ("new", 12)):
        folder = tmp_path / station / "indices"
        folder.mkdir(parents=True)
        for index in ("txx", "rx1day", "rx5day"):
            years, y = gev(n, trend=1.0 if index == "txx" else 0)
            rows = "\n".join(f"{t}, {v:.1f}, {t}-01-02" for t, v in zip(years, y, strict=True))
            header = '"Description: ","x"\n' * 7
            path = folder / f"{station}_{index}_ANN.csv"
            path.write_text(f"{header}time, val, ymd\n{rows}\n")
    return tmp_path


def test_the_command_writes_a_file_for_each_station(out, capsys):
    assert main(["return-levels", "--out", str(out)]) == 1  # one station has none
    said = capsys.readouterr()
    assert "new, TXx: 12 years have a value, and return levels need 30" in said.err
    assert "hill, Rx1day (mm): 60 years with a value, 1961-2020" in said.out
    assert "  1 in 100 years" in said.out and "In the climate of 2020:" in said.out
    assert "not a substitute for engineering design standards" in said.out
    assert not (out / "new" / "extremes").exists()

    lines = (out / "hill" / "extremes" / "hill_return_levels.csv").read_text().splitlines()
    assert lines[0].startswith("# Climpact") and lines[1] == f"# {extremes.DISCLAIMER}"
    rows = list(csv.DictReader(lines[2:]))
    assert {(r["index"], r["climate"]) for r in rows} == {
        ("TXx", "whole record"), ("TXx", "2020"), ("Rx1day", "whole record"),
        ("Rx5day", "whole record"),
    }  # fmt: skip
    assert all(float(r["lower_95"]) < float(r["level"]) < float(r["upper_95"]) for r in rows)


def test_the_command_takes_an_index_and_periods(out, capsys):
    args = ["--station", "hill", "--index", "rx1day", "--period", "30", "500"]
    assert main(["return-levels", "--out", str(out), *args]) == 0
    said = capsys.readouterr().out
    assert "1 in  30 years" in said and "Not given: 500 years. 60 years of values" in said
    assert main(["return-levels", "--out", str(out), "--station", "hill", "--index", "su"]) == 1
    assert "they are for TXx, Rx1day, Rx5day" in capsys.readouterr().err
