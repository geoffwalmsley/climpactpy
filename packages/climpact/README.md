# climpact

Climpact for Python: a Python port of [Climpact](https://github.com/ARCCSS-extremes/climpact),
the R software for calculating indices of daily climate extremes (the ETCCDI and ET-SCI
indices) for station and gridded data. It reproduces the R Climpact output files, checked
against R reference runs. Its plots and reports name themselves "Climpact for Python"
with the version of R Climpact they port.

Climpact for Python is an independent open-source project. It is not affiliated with or
endorsed by WMO, ET-SCI or the authors of Climpact for R.

```sh
pip install climpact            # the core: indices, quality control, CSV and netCDF outputs
pip install 'climpact[plots]'   # with matplotlib, for the plots and the PDF report
pip install 'climpact[excel]'   # with openpyxl, to read .xlsx files
```

Python 3.12 or later. The package is imported as `climpact` and installs the `climpact`
command:

```sh
climpact --version
climpact convert station.xlsx --out stations   # a spreadsheet or CSV export to a station file
climpact stations search oxford                # public records to download (GHCN-Daily)
climpact run station.txt --out outputs --lat -33.86 --lon 151.21
climpact --help
```

From Python, with a station file or a pandas DataFrame:

```python
import climpact

oxford = climpact.calculate("oxford.txt", latitude=51.77, longitude=-1.27)
oxford.annual["txx"]  # the hottest day of each year
oxford.trends  # Sen's slope per decade of every annual index
```

[Using Climpact from Python](https://github.com/geoffwalmsley/climpactpy/blob/main/docs/python.md)
has the API and four notebooks.

The browser app is a separate package, [climpact-web](https://pypi.org/project/climpact-web/).

See the [repository](https://github.com/geoffwalmsley/climpactpy) for usage, and the
[technical notes](https://github.com/geoffwalmsley/climpactpy/blob/main/TECHNICAL.md) for
the parity testing and the differences from R Climpact. Licensed under the GNU GPL,
version 3 or later, like R Climpact.
