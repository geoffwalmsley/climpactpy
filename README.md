<div align="center">

# Climpact for Python

**Indices of daily climate extremes: from station records to heatwave, drought and heavy-rain indices, in your browser or from the command line.**

[![CI](https://github.com/geoffwalmsley/climpactpy/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/geoffwalmsley/climpactpy/actions/workflows/ci.yml)
[![PyPI: climpact](https://img.shields.io/pypi/v/climpact?label=climpact&color=0a5aa8)](https://pypi.org/project/climpact/)
[![PyPI: climpact-web](https://img.shields.io/pypi/v/climpact-web?label=climpact-web&color=0a5aa8)](https://pypi.org/project/climpact-web/)
[![Python versions](https://img.shields.io/pypi/pyversions/climpact)](https://pypi.org/project/climpact/)
[![R parity](https://img.shields.io/badge/R%20parity-1%2C921%2F1%2C921%20files%20identical-brightgreen)](TECHNICAL.md#parity-testing)
[![Container image](https://img.shields.io/badge/ghcr.io-climpact--web-0a5aa8?logo=docker&logoColor=white)](https://github.com/geoffwalmsley/climpactpy/pkgs/container/climpact-web)
[![DOI](https://img.shields.io/badge/DOI-10.5281%2Fzenodo.25517932-0a5aa8)](https://doi.org/10.5281/zenodo.25517932)
[![License: GPL v3](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](LICENSE)

[**Try it at climpact.app**](https://climpact.app) · [Install](#installing) · [Command line](#command-line) · [Technical notes](TECHNICAL.md) · [Changelog](CHANGELOG.md)

<img src="docs/images/workspace.jpg" alt="A workspace of four Australian stations: each station's quality verdict and number of significant trends, and a grid of their trends per decade for eleven indices, coloured where the trend is significant" width="860">

</div>

Climpact for Python is a port of [Climpact](https://github.com/ARCCSS-extremes/climpact), the R
software national meteorological services use to calculate the climate-extremes indices
defined by the WMO Expert Team on Sector-specific Climate Indices (ET-SCI). It keeps the
science and the output files of Climpact v3.4.3, so results can be compared with existing
Climpact work, and adds a modern web app and a scriptable command line.

> Climpact for Python is an independent open-source project. It is not affiliated with or
> endorsed by WMO, ET-SCI or the authors of Climpact for R.

## Highlights

- **The same results as Climpact for R.** Every output file of 18 reference runs is
  text-identical to R's (1,921 of 1,921), and every variable of R's gridded thresholds and
  index netCDF files is bit-identical in twelve reference runs (1,040 of 1,040), checked on
  every pull request. See [Parity testing](TECHNICAL.md#parity-testing), and
  [Coming from RClimDex or Climpact for R](https://climpact.app/help/coming-from-r/) for what
  differs.
- **All the indices.** 80 ET-SCI indices per station, including Tx90/Tn90 and EHF heatwaves,
  SPI and SPEI, with quality control, base-period thresholds, Sen's-slope trends and sector
  correlation.
- **A workspace for your stations.** Drop one station file or a whole network, check the
  quality, read every index's trend, and compare the trends across stations. Settings
  belong to the workspace, so a change recalculates every station at once. It runs offline
  on your own computer, or hosted.
- **Fast and scriptable.** An 80-year station takes about 5 seconds. Batches run one station
  per CPU core, and gridded netCDF data are processed cell by cell in bounded memory.
- **Files that drop into existing workflows.** CSV files in Climpact R's exact layout, R-style
  plots, a zip in R's folder structure, a PDF report for each station, all-station CSVs of
  the indices and trends, and a record of what each result was made from.
- **Accessible.** Built to WCAG 2.1 AA and tested automatically on every page, with light and dark themes and layouts that
  work on a phone.

## The web app

Use the hosted app at **[climpact.app](https://climpact.app)**, or run it on your own computer
with `climpact-web`, which also processes gridded data and needs no internet connection.
A workspace holds your stations and their settings; each station has its Quality, Indices
and Files. Save a workspace to a file to keep it or open it on another computer.

<table>
  <tr>
    <td width="50%"><img src="docs/images/add-stations.jpg" alt="Add stations: four station files and a metadata file read into a review table of names, coordinates, periods and missing data"><br><sub><b>Add stations.</b> One file or a whole network, as Climpact text files, spreadsheets or CSV exports. Check the names and coordinates in a table before anything runs.</sub></td>
    <td width="50%"><img src="docs/images/quality.jpg" alt="Quality for Sydney Observatory Hill: the verdict Usable, the coverage of each variable by year, and the checks listed with the one selected shown on a chart"><br><sub><b>Check quality.</b> A verdict (Ready, Usable, Fix first), coverage by year, and each check's flagged values on a chart and in a table. Your data is never changed.</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/indices.jpg" alt="Indices for Sydney Observatory Hill: 80 indices in a table sorted by the size of their trend, with themes on the left and the selected index's chart on the right"><br><sub><b>Every index at a glance.</b> 80 indices with their trend per decade, 95% interval and a sparkline, filtered by theme, with the selected one beside the table.</sub></td>
    <td width="50%"><img src="docs/images/index-page.jpg" alt="The TR Tropical nights page: annual values from 1936 to 2015 with the running mean and Sen's slope, the trend's statistics and the annual values table"><br><sub><b>Explore an index.</b> An interactive chart with the base period, running mean and Sen's slope, anomalies, monthly values, the trend's statistics and downloads.</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/overlay-dark.jpg" alt="TXx Hottest day at each of the four stations on one chart, in the dark theme"><br><sub><b>Compare stations.</b> A trend grid across the workspace, and one index's series at every station. Light and dark themes throughout.</sub></td>
    <td width="50%"><img src="docs/images/gridded-map.jpg" alt="A gridded run's map of TXx in 2010 on the sample grid, with the index list on the left and the selected cell's series and trend on the right"><br><sub><b>Gridded data.</b> A map of any index and year, its base-period mean, anomaly or trend, and the series of any cell or of the whole grid.</sub></td>
  </tr>
</table>

## Installing

```sh
pip install 'climpact[plots]'   # the core and the `climpact` command (plots: matplotlib)
pip install climpact-web        # the browser app, run with `climpact-web`
```

Python 3.12 or later. To host the web app, use the container image
[`ghcr.io/geoffwalmsley/climpact-web`](https://github.com/geoffwalmsley/climpactpy/pkgs/container/climpact-web).
Both packages and the image are released together, with one version number, from GitHub
Releases (see [RELEASING.md](RELEASING.md) and [CHANGELOG.md](CHANGELOG.md)).

## Quick start

Start the web app; it opens in your browser:

```sh
climpact-web                      # options: --no-browser, --port, --host, --data-dir
```

Press **See an example** to open Climpact's Sydney Observatory Hill record, already checked
and calculated, or **Get started** to add your own stations. With no file of your own, **Find a
station** searches NOAA's public archive (GHCN-Daily) by place and gets the records you choose. **Help** has a guide to each
page, a page per index, the file formats and the command line.

## Command line

The `climpact` command calculates everything the web app does and writes the same files.

```sh
# One station: quality control, indices, thresholds and trends (125 CSV files)
climpact run station.txt --out outputs --lat -33.86 --lon 151.21

# ...with R-style plots, a zip of the results and a PDF report
climpact run station.txt --out outputs --lat -33.86 --lon 151.21 --plots --zip --report

# ...and the indices over a season of your own as well, here November to March
climpact run station.txt --out outputs --lat -33.86 --lon 151.21 --season nov mar

# ...and trends that allow for one year resembling the next (in a file of their own, the plots and the report)
climpact run station.txt --out outputs --lat -33.86 --lon 151.21 --trend-method zhang

# A spreadsheet or CSV export turned into a station file (.xlsx: pip install 'climpact[excel]')
climpact convert station.xlsx --out station_files/

# No data of your own: find and download public records (GHCN-Daily, NOAA)
climpact stations search oxford --country "United Kingdom"
climpact stations get UK000056225 --out station_files/

# Every station of a Climpact R batch metadata file, one per CPU core
climpact batch metadata.txt station_files/ --out outputs

# Correlate yearly sector data (e.g. crop yields) with a station already run
climpact sector-correlation station.txt wheat_yield.csv --out outputs

# A figure for a paper from stations already run: panels (a), (b), (c), two columns wide
climpact figure figure1.pdf --out outputs --station sydney oxford --index TXx PRCPTOT

# How heavy the 1-in-50-year day of rain is, with its 95% interval, for the stations already run
climpact return-levels --out outputs

# Gridded netCDF data: base-period thresholds, then every index of every cell
climpact gridded-thresholds tasmax.nc tasmin.nc pr.nc --out thresholds.nc
climpact gridded-indices tasmax.nc tasmin.nc pr.nc --out indices/ --workers 4
# ...and trends.nc: each cell's Sen's slope per decade, its 95% interval and base-period mean
climpact gridded-indices tasmax.nc tasmin.nc pr.nc --out indices/ --trends
# Precipitation alone, or temperature alone: the indices that need no other variable
climpact gridded-indices pr.nc --out indices/
# A variable split by year: give its files, or a quoted pattern; they are joined along time
climpact gridded-indices 'tasmax_day_*.nc' 'tasmin_day_*.nc' 'pr_day_*.nc' --out indices/
```

Station files are the standard Climpact / RClimDex text format: one line per day with year,
month, day, precipitation (mm), maximum and minimum temperature (°C), and `-99.9` for missing
values. Defaults follow the Climpact app (base period 1971-2000); `climpact <command> --help`
lists every option.

Quality control, homogeneity and index calculation are separate modules, and other packages
can add their own as plugins: `climpact modules` lists those installed, and `--qc`,
`--homogeneity` and `--indices` select them (see
[Modules and plugins](TECHNICAL.md#modules-and-plugins)). Climpact R has no homogeneity
check; `--homogeneity detect` looks for breaks in the annual and monthly TX and TN and the
annual PRCP with the Pettitt, SNHT and RHtests (PMF, PMT) tests, and writes them to
`homogeneity/` without changing the data (see
[Homogeneity break detection](TECHNICAL.md#homogeneity-break-detection)).

## Python

```python
import climpact

oxford = climpact.calculate("oxford.txt", latitude=51.77, longitude=-1.27)  # or a DataFrame
oxford.annual["txx"]  # the hottest day of each year
oxford.trends  # Sen's slope per decade of every annual index, with its 95% interval
```

[Using Climpact from Python](docs/python.md) has the API, four notebooks, and when to use
xclim or icclim instead.

## Teaching

The [teaching pack](docs/teaching/README.md) is a half-day exercise for people who keep station
records: two stations with problems planted in them, the trainer's notes with the answers, and how
to set up a room without the internet.

## Getting help and contributing

[SUPPORT.md](SUPPORT.md) says where to ask and what to expect. To report a file that doesn't
work or a result that looks wrong, open an
[issue](https://github.com/geoffwalmsley/climpactpy/issues/new/choose). To change the code or
add a plugin, see [CONTRIBUTING.md](CONTRIBUTING.md).

## Citing

Give the name, the version you used and the DOI, which leads to the latest version. Each version
from 0.3.0 on also has [a DOI of its own](https://doi.org/10.5281/zenodo.25517932), under *Versions*.
GitHub's *Cite this repository* button gives the reference from
[CITATION.cff](CITATION.cff):

> Walmsley, G. Climpact for Python (version X.Y.Z). https://doi.org/10.5281/zenodo.25517932

Please also cite [Climpact for R](https://github.com/ARCCSS-extremes/climpact) and the paper
that defines the indices you use, such as
[Zhang et al. (2011)](https://doi.org/10.1002/wcc.147).

## Repository layout

The repository holds two Python packages, released together with one version number:

- `packages/climpact`: the core package (distribution `climpact` on PyPI, imported as
  `climpact`), with its tests and the R parity suite. It has no web dependencies:
  `pip install ./packages/climpact` installs only the core.
- `packages/climpact-web`: the web front end (distribution `climpact-web`, imported as
  `climpact_web`, Django + htmx), which depends on the core at the same version.

The repository keeps its name, `climpactpy`, which was also the core's distribution name
until #131. `reference/` holds the R reference outputs used for parity testing (see
[`reference/README.md`](reference/README.md)).

## Development

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/). The repository is a uv
workspace: `uv sync` makes one virtual environment (`.venv`) with both packages installed
in editable mode and the development tools, at the versions in `uv.lock`:

```sh
uv sync
uv run ruff check . && uv run ruff format --check .
uv run pytest                      # both packages' tests, including R parity
uv run pytest packages/climpact    # the core only
uv run pytest -m browser           # the browser accessibility checks (needs Chrome; left out above)
uv run climpact-web                # the web app from the working tree
```

Without uv, `pip install -e packages/climpact -e packages/climpact-web` and
`pip install --group packages/climpact/pyproject.toml:dev --group
packages/climpact-web/pyproject.toml:dev` (pip 25.1+) also work, but are not locked.

See [TECHNICAL.md](TECHNICAL.md) for the architecture, parity testing and every difference
between the Python and R implementations.

## Acknowledgements and licence

[Climpact](https://github.com/ARCCSS-extremes/climpact) (R) builds on the climdex.pcic and
climdex.pcic.ncdf packages of the [Pacific Climate Impacts Consortium](https://www.pacificclimate.org/).
The indices were defined by the WMO Expert Team on Sector-specific Climate Indices (ET-SCI);
their definitions are on the [Climpact website](https://climpact-sci.org/indices/).
Climpact for Python is released under the
[GNU General Public License v3.0 or later](LICENSE).
