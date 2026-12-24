"""Station metadata and user-set index parameters."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

CustomVariable = Literal["TX", "TN", "TM", "PR", "DTR"]
CustomOperator = Literal[">", ">=", "<", "<="]


@dataclass(frozen=True)
class StationMetadata:
    """Station description, as entered in step 1 of the Climpact R app."""

    name: str
    latitude: float = 0.0
    longitude: float = 0.0
    base_start: int = 1971
    base_end: int = 2000

    @property
    def northern_hemisphere(self) -> bool:
        # Matches climdex.pcic's `northern.hemisphere = lat > 0`: latitude 0 counts as south.
        return self.latitude > 0


@dataclass(frozen=True)
class CustomIndex:
    """User-defined threshold index, e.g. TN > 0 ("TNgt0")."""

    variable: CustomVariable = "TN"
    operator: CustomOperator = ">"
    threshold: float = 0.0

    @property
    def name(self) -> str:
        op = {">": "gt", ">=": "ge", "<": "lt", "<=": "le"}[self.operator]
        value = int(self.threshold) if float(self.threshold).is_integer() else self.threshold
        return f"{self.variable}{op}{value}"


_MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)


@dataclass(frozen=True)
class Season:
    """A user-defined season: whole months in a row, from ``first`` to ``last`` (1 to 12).

    ``Season(11, 3)`` is November to March, which crosses the new year; ``Season(6, 8)``
    is June to August. A season has 2 to 11 months (#405): one month is the monthly
    index, and twelve the annual one. Climpact for R has no such seasons.
    """

    first: int
    last: int

    def __post_init__(self) -> None:
        for month in (self.first, self.last):
            if isinstance(month, bool) or not isinstance(month, int) or not 1 <= month <= 12:
                raise ValueError(f"a season's months are numbers from 1 to 12, got {month!r}")
        if not 2 <= len(self.months) <= 11:
            raise ValueError(
                f"a season has 2 to 11 months, got {len(self.months)} "
                f"({_MONTHS[self.first - 1]} to {_MONTHS[self.last - 1]})"
            )

    @classmethod
    def parse(cls, first: str | int, last: str | int) -> Season:
        """A season from month numbers or English names (``"nov"``, ``"March"``, ``3``)."""
        return cls(_month(first), _month(last))

    @property
    def months(self) -> tuple[int, ...]:
        """The season's months in order: ``(11, 12, 1, 2, 3)``."""
        length = (self.last - self.first) % 12 + 1
        return tuple((self.first - 1 + i) % 12 + 1 for i in range(length))

    @property
    def crosses_year(self) -> bool:
        """Whether the season ends in the calendar year after it starts."""
        return self.last < self.first

    @property
    def code(self) -> str:
        """The months' initials, the suffix of the season's files: ``"NDJFM"``. No two
        seasons of 2 to 11 months share one."""
        return "".join(_MONTHS[m - 1][0] for m in self.months)

    @property
    def label(self) -> str:
        """``"Nov–Mar"``, as shown beside an index's name."""
        return f"{_MONTHS[self.first - 1][:3]}–{_MONTHS[self.last - 1][:3]}"

    @property
    def description(self) -> str:
        """``"November to March"``."""
        return f"{_MONTHS[self.first - 1]} to {_MONTHS[self.last - 1]}"

    def year_label(self, year: int) -> str:
        """How the season starting in ``year`` is named: both years when it crosses the new
        year (``"2000/01"``), else the year (``"2000"``)."""
        if not self.crosses_year:
            return str(year)
        return f"{year}/{(year + 1) % 100:02d}"

    @property
    def max_missing_days(self) -> int:
        """Missing days a season may have: the annual limit of 15 in proportion to its
        months, ``15 * months / 12`` rounded to the nearest day, halves up (4 for three
        months, 6 for five). No month may have more than the monthly limit of 3 either."""
        return (15 * len(self.months) * 2 + 12) // 24


def _month(value: str | int) -> int:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text.isdigit():
        return int(text)
    matches = [
        i + 1 for i, name in enumerate(_MONTHS) if len(text) >= 3 and name.lower().startswith(text)
    ]
    if len(matches) != 1:
        raise ValueError(f"{value!r} is not a month (use 1 to 12, or a name such as nov)")
    return matches[0]


# The trend methods that allow for autocorrelation (IndexParams.trend_method, #410): zyp's
# "zhang" pre-whitening. Its "yuepilon" is ported too (climpact.trends.zyp_yuepilon) and
# not offered: one method keeps results comparable.
TREND_METHODS = ("zhang",)


@dataclass(frozen=True)
class IndexParams:
    """User-set index parameters. Defaults are the Climpact R app defaults.

    ``season`` (default: none) also calculates the indices over a user-defined season
    (:mod:`climpact.products.seasons`); it changes none of the other files.

    ``trend_method`` (default: none) also writes the trends of the yearly series with
    their lag-1 autocorrelation removed, by that method (one of :data:`TREND_METHODS`),
    to a file of their own (:func:`climpact.products.trends.prewhitened_trend_file`), and
    the plots, the PDF report and :attr:`climpact.Results.trends` use them; the trend file
    itself stays R's.
    """

    wsdi_days: int = 1
    csdi_days: int = 1
    rx_days: int = 3
    txtn_days: int = 2
    hdd_base: float = 18.0
    cdd_base: float = 18.0
    gdd_base: float = 10.0
    rnnmm: float = 30.0
    spei_months: int = 24
    custom: CustomIndex | None = field(default_factory=CustomIndex)
    season: Season | None = None
    trend_method: str | None = None

    def __post_init__(self) -> None:
        if self.trend_method is not None and self.trend_method not in TREND_METHODS:
            raise ValueError(
                f"unknown trend method {self.trend_method!r}: {' or '.join(TREND_METHODS)}"
            )


@dataclass(frozen=True)
class QCParams:
    """Quality-control thresholds, as entered in step 2 of the Climpact R app.

    The defaults are the R app's (``load_data_qc``), also used by the reference runs.
    """

    # fourboxes (qc/outliers): boxplot whisker length, in interquartile ranges.
    iqr_temp: float = 3.0
    iqr_prec: float = 5.0
    # humongous (qc/toolarge): precipitation above prec_max mm or below 0, or a
    # temperature whose absolute value is above temp_max degC.
    prec_max: float = 200.0
    temp_max: float = 50.0
    # flatline_tx/tn (qc/*_flatline): runs of at least this many zero day-to-day changes.
    flatline_days: int = 5
    # jumps_tx/tn (qc/*_jumps): day-to-day changes of at least this many degC.
    jump: float = 20.0
