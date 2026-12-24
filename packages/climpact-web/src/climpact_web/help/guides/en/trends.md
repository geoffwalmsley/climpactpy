title: Interpreting trends
summary: How Climpact calculates the trend of each index, what the bounds mean, and how to tell whether a trend is significant.

## Sen's slope {#sens-slope}

Climpact gives the trend of every index as **Sen's slope**: the median of the slopes
between every pair of values in the series. Because it takes the median, a few extreme
years hardly move it, which suits indices of extremes better than a least-squares line.
It is calculated as Climpact for R does, with the zyp and Kendall methods, and gives the
same numbers.

The slope is in the index's units **per year** for yearly values and **per month** for
monthly values. Multiply a yearly slope by 10 for the change per decade.

## Confidence bounds and significance {#confidence-bounds-and-significance}

With each slope come a **lower bound** and an **upper bound**: the 95% confidence interval
of the slope, from Kendall's test.

- If both bounds are **above zero**, the index has increased, and the trend is significant
  at the 5% level.
- If both are **below zero**, it has decreased significantly.
- If the interval **includes zero** (lower bound negative, upper bound positive), the data
  do not show a trend that can be told apart from chance at that level.

The trend file does **not** give a p-value. Read significance from the bounds as above.

A bound of **exactly 0** counts as including zero, so the trend is not significant. It is
common for counts of whole days, where many years are equal. A p-value for the same trend
can then be below 0.05: the bounds are the more cautious of the two, and Climpact uses them
everywhere.

### An example

For Sydney Observatory Hill, 1936 to 2015 (the sample data):

| Index | Lower bound | Slope | Upper bound | Reading |
| --- | --- | --- | --- | --- |
| SU, yearly | 0.38 | 0.52 | 0.65 | about 5 more summer days per decade; significant |
| TXx, yearly | -0.022 | 0.003 | 0.031 | no clear change in the hottest day of the year |

## Years that resemble each other {#autocorrelation}

The test above takes the years to be independent. Where one year resembles the next
(**autocorrelation**), it finds too many significant trends.

**Allow for autocorrelation**, in a workspace's index settings, removes the resemblance
between neighbouring years before the trend is calculated ("pre-whitening"). Climpact uses
the `zhang` method of the R package zyp, which Climpact for R uses for its own trends but
without this step. It is off unless you turn it on, and applies to every station of the
workspace.

With it on:

- The slope, the interval and "significant" are those of the series without its
  autocorrelation, on every page, in the plots, in the PDF report and in the files for all
  stations. Each page says so.
- A series with an autocorrelation below 0.05 is left as it is.
- **Fewer years are used**: the first year is lost, and the year after each gap. A record
  with many gaps can lose a trend for that reason alone.
- Only **yearly** values, and those of
  [a season of your own](guide:indices#a-season-of-your-own), are treated. The autocorrelation of monthly values is mostly the
  seasons, so their trends stay as they are, and so do those of SPI and SPEI on the pages.
- `trend/<station>_trend_prewhitened.csv` has the results, with p-values. The trend file
  below stays exactly as Climpact for R writes it.

Say in your paper that you used it. The methods text on Files does.

## When no trend is given {#when-no-trend-is-given}

A trend needs **at least 10 values** and **at least 70%** of the series present. When
either fails, the slope and both bounds are written as `NA`. An index that has no value in
any year has no row at all.

Bounds equal to the slope, often all 0, mean the series hardly varies: for example, frost
days at a station that never has frost.

## The trend file {#the-trend-file}

`trend/<station>_trend.csv` has one row per index and time scale, with the columns
`Index`, `Frequency`, `StartYear`, `EndYear`, `Lower bound`, `Slope` and `Upper bound`.

- `annual` and `monthly` rows are the trends of the yearly and monthly values.
- For monthly indices, `DJF`, `MAM`, `JJA` and `SON` rows give the trends of the seasonal
  values (December to February, and so on), one value per year.
- SPI and SPEI rows are trends of the values for single months of the year. The labels
  are those of Climpact for R: for the 6- and 12-month scales they do not name the month
  used (APR is August, OCT is October, JUN is January and DEC is December).
- The TX95t row is a slope across the 365 days of the year, not a trend over time. Ignore
  it.

With [a season of your own](guide:indices#a-season-of-your-own), its trends are in a file
beside it, `trend/<station>_trend_NDJFM.csv` for November to March, with the same columns, and
`<station>_trend_NDJFM_prewhitened.csv` when you allow for autocorrelation. They are not the
`DJF` to `SON` rows above, which come from the monthly values.

## Reading trends with care

- A significant trend says the change is unlikely to be chance, not what caused it.
  Station moves and new instruments can create trends: see
  [What the checks do not find](guide:quality-control#what-the-checks-do-not-find).
- Short records give wide bounds. Compare stations over the same years.
- Trends in percentile indices are measured against the base period, so stations with the
  same base period compare best.
