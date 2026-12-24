title: Command line
summary: The climpact command calculates the same indices as this site, from a terminal or a script: one station, a batch, or a netCDF grid. Its results are the files of Climpact for R.

<p class="help-note">The options below are read from the command itself, climpact [[cli-version]]. <code>climpact &lt;command&gt; --help</code> prints them too.</p>

## Install {#install}

Climpact needs Python 3.12 or later. Install it with pip, in a virtual environment of its
own if you like:

```
$ pip install 'climpact[plots]'   # [plots] adds matplotlib, for the plots and the PDF report
$ climpact --version
```

To read Excel files with `climpact convert`, add `excel`: `pip install 'climpact[plots,excel]'`.

## Commands {#commands}

[[cli-commands]]

## `climpact run` {#run}

Calculates the indices of one station and writes them as Climpact CSV files to
`OUT/NAME/`: `indices/`, `qc/`, `thres/` and `trend/`, in the layout of Climpact for R. The
defaults are those of this site.

`station_file` is a [station file](guide:format-station-file): year, month, day, PR, TX,
TN.

[[cli-command:run]]

### Example {#run-example}

```
$ climpact run sydney.txt --out results --lat -33.86 --lon 151.21 --base-start 1961 --base-end 1990 --plots
$ ls results/sydney
indices  plots  qc  thres  trend
```

## `climpact batch` {#batch}

Runs every station of a [batch metadata file](guide:format-batch-metadata), as
`climpact run` does, several at once. The index settings of each station come from the
metadata file. A station that fails is reported in `OUT/NAME.errors.txt` and the batch
carries on.

[[cli-command:batch]]

### Example {#batch-example}

```
$ climpact batch stations.txt data/ --out results --workers 4
```

## `climpact convert` {#convert}

Turns a spreadsheet or a CSV export into station files. It reads `.csv`, `.txt` and
`.xlsx` files with the columns in any order. A row can be a day, or a month with a column
for each day. Climpact for R has no such command.

Run it first without `--out`: it shows how it reads the file and the first days, and writes
nothing. It finds the columns, the units and the missing codes from the column names and the
values. Read the lines that start with "Check": they say what it assumed. **It asks when it
can't know**, for example whether 01/02/1961 is in January or February, and names the option
that answers.

With `--out` it writes `NAME.txt` for each station, ready for `climpact run` and for this
site, and `NAME.conversion.json`, a record of the source file and how it was read.

[[cli-command:convert]]

### Example {#convert-example}

```
$ climpact convert sydney.xlsx
$ climpact convert sydney.xlsx --date-order dmy --out stations --save-mapping ours.json
```

Read other files with the same columns in the same way:

```
$ climpact convert perth.xlsx hobart.xlsx --mapping ours.json --out stations
```

Join one file per variable into one station:

```
$ climpact convert rain.csv tmax.csv tmin.csv --combine --name sydney --out stations
```

### What it refuses {#convert-refuses}

- A cell that is not a number, a date or a missing code. The message gives its row and
  column, so correct the file or add the code with `--missing`. Repeat `--missing` for each
  code. `--missing prcp=-99` is a code for the rain only.
- Rows with too many or too few values. Decimal commas in a file separated by commas do this,
  and so do blank values in a file separated by spaces. If the separator was found wrongly,
  give it with `--delimiter`.
- Excel dates that are partly text. The spreadsheet program has probably swapped day and
  month in the others. Import the original file again, with the date column as text.
- Old Excel files (`.xls`). Save them as `.xlsx`.

A blank cell is always missing, never zero. If a workbook has formulas, save it in the
spreadsheet program first, so that it holds their results.

## `climpact stations search` {#stations-search}

Finds stations in GHCN-Daily, NOAA's public archive of daily rain and temperature. Use it when
you have no record of your own, or to compare one with a station nearby. Climpact for R has no
such command. This site does the same without the command line: see
[Stations from NOAA](guide:station-file#stations-from-noaa).

**The archive is uneven.** The United States, Mexico and Canada have thousands of records of
30 years or more. More than half of the countries have fewer than ten. A national weather
service often holds more than it has shared.

The first search downloads the list of stations (48 MB) and keeps it for a month. Without an
internet connection, a search uses the list you have and gives its date.

[[cli-command:stations search]]

### Example {#stations-search-example}

```
$ climpact stations search oxford --country "United Kingdom"
$ climpact stations search --near 9.03 38.75 --within 300 --years 1961-1990
$ climpact stations search --country Kenya --variables prcp
```

The years in the table are the first and the last with a value, and there can be gaps between
them. Two stations in the list can be the same place, with different ids: compare their years.

## `climpact stations get` {#stations-get}

Downloads stations by their id and shows how complete each one is, for the whole record and
for the base period. With `--out` it also writes a [station file](guide:format-station-file)
for each, ready for `climpact run` and for this site, and `NAME_ID.source.json`, which holds
the source, the date, the coordinates and the citation.

[[cli-command:stations get]]

### Example {#stations-get-example}

```
$ climpact stations get UK000056225
$ climpact stations get UK000056225 --start 1961 --end 2020 --out stations
```

### What to know about the data {#stations-get-data}

- **Values that failed NOAA's own checks are left missing.** The command says how many.
- NOAA corrects and extends records, so a download next year can differ. Keep the
  `.source.json` file with your results.
- A change of instrument or site stays in the data. Look at the station's
  [quality checks](guide:quality-control) before you use its trends.
- Cite GHCN-Daily in your work, with the text the command prints. Records that other countries
  gave to NOAA may be for research, education and other non-commercial use only.

## `climpact gridded-thresholds` {#gridded-thresholds}

Calculates the base-period percentile thresholds of every cell of a grid of daily TX, TN
and precipitation, or [some of them](guide:format-gridded-inputs#some-variables), and writes
them to one netCDF file. Use it to calculate the percentile
indices of data with no day in the base period, such as a projection: see
[thresholds from another period](guide:gridded#thresholds-from-another-period). The input
files are described in [Gridded input files](guide:format-gridded-inputs).

[[cli-command:gridded-thresholds]]

### Example {#gridded-thresholds-example}

```
$ climpact gridded-thresholds 'historical/tasmax_*.nc' 'historical/tasmin_*.nc' 'historical/pr_*.nc' --out thresholds.nc --base-start 1981 --base-end 2010
```

## `climpact gridded-indices` {#gridded-indices}

Calculates the indices of every cell of a grid of daily TX, TN and precipitation, or those
that [some of them](guide:format-gridded-inputs#some-variables) allow, and writes one netCDF file per index and frequency, in the layout of Climpact for R's netCDF
wrapper. With `--trends` it also writes `trends.nc`, the trend of every cell, which
Climpact for R does not have.

[[cli-command:gridded-indices]]

### Example {#gridded-indices-example}

```
$ climpact gridded-indices climpact.sampledata.gridded.1991-2010.nc --out grid --base-start 1991 --base-end 2010 --workers 4
$ ls grid
cdd_ANN_climpact_historical_NA_1991-2010.nc  csdi_ANN_climpact_historical_NA_1991-2010.nc  …
```

## `climpact sector-correlation` {#sector-correlation}

Correlates yearly sector data, such as crop yields, with the yearly temperatures and
indices of a station already calculated with `climpact run`, and writes the correlation
files of Climpact for R to `OUT/NAME/corr/`. The sector file is described in
[Sector data file](guide:format-sector-data). Years without a value are left out of an
index's correlation, and years with more than 15 days missing have no temperatures.
`--r-compatible` treats both as Climpact for R does (see
[Missing years](guide:sector#missing-years)).

[[cli-command:sector-correlation]]

### Example {#sector-correlation-example}

```
$ climpact run sydney.txt --out results
$ climpact sector-correlation sydney.txt wheat_yield_nsw_1922-1999.csv --out results --plots
```

## `climpact figure` {#figure}

Draws a figure for a paper from stations already calculated with `climpact run` or
`climpact batch`: a panel (a), (b), (c) for each index at each station, at a journal's one
or two columns' width, with Sen's slope per decade and its 95% interval above each panel.
The line of the slope is dashed when the interval includes zero. The panels share the
years, and those of the same index share the values' axis. It prints a caption to start
from. "Figure for a paper" in a workspace of several stations makes the same file. Climpact
for R has no such command.

[[cli-command:figure]]

### Example {#figure-example}

```
$ climpact figure figure1.pdf --out results --station sydney oxford --index TXx PRCPTOT
```

## `climpact return-levels` {#return-levels}

Says how heavy the 1-in-50-year day of rain is, or how hot the hottest day, for stations
already calculated with `climpact run` or `climpact batch`. It fits a distribution (GEV) to
the yearly values of TXx, Rx1day and Rx5day, prints each level, and writes them to
`OUT/STATION/extremes/STATION_return_levels.csv`.

**These levels are not a substitute for engineering design standards.** They describe one
station's record. Design standards pool many stations, check the records and add margins.

[[cli-command:return-levels]]

```
$ climpact return-levels --out outputs --station sydney --index Rx1day --period 10 50 100
sydney, Rx1day (mm): 80 years with a value, 1936-2015
  1 in  10 years    175.8   95% interval 155.0 to 210.5
  1 in  50 years    262.2   95% interval 213.7 to 373.7
  1 in 100 years    306.0   95% interval 238.5 to 476.5
```

- **Read the interval, not only the level.** A 1-in-50-year level is one that has a 1 in 50
  chance of being passed in any year. It does not come once every 50 years.
- **Short records are refused.** A station needs 30 years with a value, and no return period
  is longer than twice those years.
- **When the yearly values have a trend**, the levels are given twice: for the whole record,
  and in the climate of its last year.
- **Years are calendar years**, so a wet season that crosses the new year is divided between
  two of them.

## `climpact modules` {#modules}

Lists the quality-control, homogeneity and index modules installed, built in or added by
a plugin, with the options each takes.

Climpact for R has no homogeneity check. Here, besides `none`, the default, one
homogeneity module is built in: `detect` looks for
breaks in a station's annual and monthly mean TX and TN and its annual precipitation with
Pettitt's test, the SNHT and RHtests' PMF and PMT, and writes them to the station's
`homogeneity` folder. It reports breaks only: the indices are calculated from the data as
they are. Its options choose the tests, the variables, the series, the confidence level,
the shortest segment, and a station history file whose events are listed next to the
breaks near them.

```
$ climpact run sydney.txt --out results --homogeneity detect
$ climpact run sydney.txt --out results --homogeneity detect --module-option detect.methods=pmf,pmt
```

[[cli-command:modules]]

## Plugins {#plugins}

A Python package can add modules to Climpact through three entry points: `climpact.qc`
(quality checks), `climpact.homogeneity` (a homogeneity test whose adjusted data are used
for the indices) and `climpact.indices` (more indices). Once the package is installed,
`climpact modules` lists them, and `--qc`, `--homogeneity` and `--indices` select them for
`climpact run` and `climpact batch`. `--module-option` and `--module-options` set their
options.

```
$ climpact modules
$ climpact run sydney.txt --out results --qc climpact,my_checks --module-option my_checks.limit=45
```
