title: NO LINEAR TREND: requires at least 10 data points
summary: Not a failure. Too many years of this index are missing for a trend, usually because a few days are missing in each of them.
hint: … and 70% of time-series to be valid

## What it means {#meaning}

Climpact writes this under a plot when it has no trend to show. A trend needs both:

- at least **10 years** with a value;
- a value in at least **70%** of the years.

The index itself is calculated, and the years that have a value are correct. In the trend
file, the slope and its bounds are `NA`.

## Why so many years are missing {#why}

A year gets a value only when at most **15 days** are missing in it, and at most **3 days** in
each month. So a record can look nearly complete and still lose most of its years.

We made a record from 1961 to 2020 with rain missing for 16 days of July in every second
year. That is about 2% of the days, but half of the years have no Rx1day, and there is no
trend. On the plot, the missing years are the blue triangles at the bottom.

This is why the message often appears for the rain indices only: each index depends on the
days of its own variable.

## What to do {#fix}

- **Count the missing days in each year**, for the variable of that index. In Climpact for R,
  the quality check files list them.
- **Look for the missing days** in the original record. Days without rain are sometimes left
  out or marked as missing. They should be 0, but only if you know that it did not rain.
- **Start later or end earlier** if the gaps are at one end of the record.
- **Do not fill gaps with a guess** to get a trend. If the days cannot be found, the honest
  result is no trend.

## In this app {#here}

The rule is the same, so the same trends are missing. The station's
[Quality](guide:quality-control#missing-days) page shows the missing days of each variable
by year. See [When no trend is given](guide:trends#when-no-trend-is-given).
