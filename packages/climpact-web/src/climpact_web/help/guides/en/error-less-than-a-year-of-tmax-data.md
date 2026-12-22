title: There is less than a year of tmax data within the base period
summary: The years chosen as the base period are not in the data, or almost not. Choose a base period that your data cover.
hint: invalid 'col.names' specification · Quantiles for tmax are missing

## What it means {#meaning}

Indices such as TX90p and WSDI compare each day with what is usual for that time of year.
"Usual" is worked out from the **base period**, 1971 to 2000 unless you change it. If your
data start in 2005, there is nothing to work it out from.

| Where | Message |
| --- | --- |
| Gridded thresholds | `There is less than a year of tmax data within the base period. Consider revising your base range and/or check your input data.` |
| Gridded indices | `!is.null(ci@data$tmax) && !is.null(ci@quantiles$tmax) is not TRUE` |
| One station, no data in the base period | "Your data covers the years 2005 to 2020 and your specified base period must at least partially cover this" |
| One station, less than a year of data in it | `invalid 'col.names' specification` |

People also report `Quantiles for tmax are missing` with this problem. We did not see that
message in version 3.4.3.

## How to fix it {#fix}

- **Find the first and last year of your data**, and choose a base period inside them. In
  Climpact for R's gridded scripts it is `base.range=c(1971,2000)`, and it must be the same in
  both scripts.
- **Take 30 years if you have them.** See
  [Which years to choose](guide:base-period#which-years-to-choose).
- **Check for gaps.** A file can cover 1971 to 2000 and have no temperatures in those years.
- **Data for the future**, such as a climate projection, have no years in a past base period.
  Make a thresholds file from the historical data and use it for the projection: see
  [Thresholds from another period](guide:gridded#thresholds-from-another-period).

Two messages from the same settings:

- `'to' must be less than 'from'`: the first and last year of the base period are swapped.
- "Your data covers the years 2020 to 1961": the file has the newest day first. Sort it by date.

## In this app {#here}

You see how much of the base period each station covers when you add it, before anything is
calculated. With less than a year, the indices that need the base period are left out and
all the others are calculated. A file with no data in the base period is not added until you
choose other years. `climpact gridded-thresholds` stops, and says that there is less than a
year of data in the base period.
