# Using Climpact from Python

```sh
pip install climpact            # add [plots] for matplotlib
```

```python
import climpact

oxford = climpact.calculate("oxford.txt", latitude=51.77, longitude=-1.27)

oxford.annual["txx"]  # the hottest day of each year, a pandas Series
oxford.trends  # Sen's slope per decade of every annual index, with its interval
oxford.write("outputs")  # the files Climpact for R writes
```

## A season of your own

Climpact for R calculates each index by month and by year. Give a season, as its first and
last month, to have the indices over those months as well:

```python
from climpact import IndexParams, Season

oxford = climpact.calculate(
    "oxford.txt", latitude=51.77, longitude=-1.27, params=IndexParams(season=Season(11, 3))
)
oxford.seasonal["txx"]  # the hottest day of each November to March: 1961/62, 1962/63, ...
```

A season is 2 to 11 whole months. One that crosses the new year is named by both years
(`2000/01`), any other by its year (`2000`). A season is missing when one of its months has
more than 3 missing days, or when it has more missing days in all than a year's 15 in
proportion to its length (6 days of 5 months). `write` adds a file per index
(`oxford_txx_NDJFM.csv`) and their trends (`oxford_trend_NDJFM.csv`), and changes no other
file. Growing season length, the heatwave indices, SPI and SPEI have no season file.

## Trends that allow for autocorrelation

Sen's slope and its interval take each year to be independent of the last. Where one year
resembles the next, they find too many significant trends. `IndexParams(trend_method="zhang")`
also calculates each trend with that resemblance (the lag-1 autocorrelation) removed first,
by the `zhang` method of the R package zyp, which Climpact for R uses for its trends.

```python
oxford = climpact.calculate(
    "oxford.txt", latitude=51.77, longitude=-1.27, params=IndexParams(trend_method="zhang")
)
oxford.tables["trend/trend_prewhitened"]  # slope and bounds per year, p-value, values used
```

The table has a row for each annual index, each of the four seasons of a monthly index and
each SPI and SPEI month, with the columns of Climpact's trend file and then the p-value,
whether the series was pre-whitened, the autocorrelation, and the number of years the test
used: pre-whitening loses the first year and the year after each gap. `write` adds it as
`oxford_trend_prewhitened.csv`. `oxford.trends`, the trend file and every other file stay as
they are.

## Notebooks

They run as they are in a checkout of this repository, and GitHub shows them with their
results.

| Notebook | What it shows |
| --- | --- |
| [One station](../notebooks/one_station.ipynb) | From a DataFrame to indices, trends, quality checks and files |
| [A network and its trends](../notebooks/network_trends.ipynb) | The same indices at several stations, in one table and a chart |
| [Adding your own index](../notebooks/your_own_index.ipynb) | An index module, in the notebook and then as an installed plugin |
| [Using the results with xarray](../notebooks/xarray.ipynb) | One dataset for all stations, and netCDF |

## The data

`calculate` takes the path of a [station file](https://climpact.app/help/guides/format-station-file/)
or a DataFrame with a row per day:

- **the date**: the index, a `date` or `time` column, or `year`, `month` and `day` columns;
- **precipitation** in mm: `prcp`, `pr`, `prec`, `precip`, `precipitation` or `rain`;
- **maximum temperature** in °C: `tmax`, `tx` or `tasmax`;
- **minimum temperature** in °C: `tmin`, `tn` or `tasmin`.

Capitals don't matter, and other columns are ignored. NaN and -99.9 are missing values, and a
day without a row is missing. A variable without a column is one the station does not
measure. The same data give the same results as a DataFrame and as a file.

Data that can't be right as they are stop with an error: several times in one day, or
temperatures in kelvin.

For a spreadsheet or a CSV export with other units or layouts, `climpact convert` makes the
station file. `climpact stations get` downloads public records.

## The public API

These names are stable from one minor version to the next, and the
[changelog](../CHANGELOG.md) announces any change. Import them from `climpact`. **Every other
module is internal** and can change in any release.

| Name | What it is |
| --- | --- |
| `calculate(data, *, latitude, longitude=0, name=None, base_period=(1971, 2000), params=None, qc=None, modules=None, indices=())` | Checks a station's data and calculates its indices. Returns `Results` |
| `Results` | `annual`, `monthly`, `seasonal` and `trends` (DataFrames), `tables` (every table as in Climpact's files), `station`, `to_xarray()`, `write(folder)` |
| `IndexParams`, `CustomIndex`, `Season` | The index settings, your own count of days above or below a value, and a season of your own (`Season(11, 3)`, November to March) |
| `QCParams` | The limits of the quality checks |
| `ModuleSelection` | Which installed plugins to run, and their options |
| `IndexModule`, `StationRun`, `FileFormat`, `with_file_format` | For writing an index module |
| `sen_trend(values)`, `mann_kendall_p(values)` | The trend of any series: the lower bound, slope and upper bound per step, and the p-value |

Indices have the names of their files: `txx`, `rx3day`, `12month_spi`, `TX90-HWN`. The
[index reference](https://climpact.app/help/indices/) defines them.

## When to use something else

Climpact calculates the indices exactly as Climpact for R and climdex.pcic do, including
their treatment of missing data and of the base period. Use it when your results should be
comparable with published ones made that way, or when you want the whole set of indices,
quality checks and trends of a station in one step.

- **[xclim](https://xclim.readthedocs.io/)** has far more indicators, converts units, and adds
  bias adjustment and ensemble tools. It is a better choice for a pipeline built on xarray,
  for climate model output, and for an index Climpact does not have. This package uses
  parts of it.
- **[icclim](https://icclim.readthedocs.io/)** calculates the ECA&D and ETCCDI indices from
  netCDF files, for large grids.

The three can give different numbers for the same index, mainly in the percentile indices
(TX90p, R95p, WSDI): the percentiles, the bootstrap of the base period and the
missing-data rules differ. Use one of them for the whole of a study, and name it with its
version.
