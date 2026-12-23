title: Coming from RClimDex or Climpact for R
summary: What stays the same, what differs and how to bring your files, if you have used RClimDex or Climpact for R. Their results and ours, compared on the same stations.

## In short {#short}

- **Your station files work unchanged.** All three programs read the same six columns.
- **From Climpact for R**: the index files have the same names, layout and values.
- **From RClimDex 2.0**: 24 of its 29 indices are the same. RX5day is dated differently, and
  TX10p, TX90p, TN10p and TN90p are days there and percentages here.
- **Read [the differences](guide:coming-from-r#rclimdex-differences) before you join old and
  new results in one series.**

## Bringing your files {#files}

| You have | What to do |
| --- | --- |
| A station file (`.txt` or `.csv`) | Add it on [Add stations](url:stations:add), as it is. [Spreadsheets](guide:station-file#other-files) work too |
| RClimDex's checked file (`.indcal.csv`) | Add it the same way. It has your corrections, and the values RClimDex removed are missing |
| Climpact for R's batch metadata file | Add it with the station files. See [the format](guide:format-batch-metadata) |
| A sector data file | Use it on the station's Sector page. See [the format](guide:format-sector-data) |
| netCDF grids | See [Gridded data](guide:gridded) |
| Index files you calculated before | Keep them to compare. They cannot be loaded |

## Where each step is now {#steps}

| Climpact for R | RClimDex | Here |
| --- | --- | --- |
| Step 1, Load | Run Quality Control, choose the file | [Add stations](guide:station-file#adding-a-station) |
| Step 2, Check data quality | Run Quality Control | The station's [Quality](guide:quality-control) page. The checks start by themselves |
| Step 3, Calculate indices | Run Indices Calculation | The station's [Indices](guide:indices) page |
| Step 4, Compare with sector data | – | The station's [Sector](guide:sector) page |
| Process multiple stations, `climpact.batch.stations.r` | Several files at once | Add all the files together, or [`climpact batch`](guide:command-line#batch) |
| `climpact.ncdf.wrapper.r` | – | [Gridded](guide:gridded), or [`climpact gridded-indices`](guide:command-line#gridded-indices) |

The base period, the index settings and the limits of the checks belong to the workspace,
so they are the same for all its stations. RClimDex suggests 1961 to 1990 as the base
period. Climpact for R and this version suggest **1971 to 2000**: change it if you want to
continue an older series.

## Compared with Climpact for R {#climpact-r}

The tests compare every file Climpact for R 3.4.3 wrote for 14 stations, from Yakutsk to
Darwin, and for some difficult made-up data. All the index, threshold, trend and quality
check files have the same text here, apart from the date of calculation. The
[files R wrote](https://github.com/geoffwalmsley/climpactpy/tree/main/reference/output) are
public, and [how they are compared](https://github.com/geoffwalmsley/climpactpy/blob/main/TECHNICAL.md#parity-testing)
is in the technical notes.

A few results differ on purpose:

- **Correlations with sector data.** Climpact for R correlates a missing index year as the
  number -99.9, and uses the mean temperature of years with many days missing. Here those
  years are left out. See
  [Missing years](guide:sector#missing-years). `climpact sector-correlation --r-compatible`
  gives R's numbers.
- **A station without any heatwave** has 0 heatwaves. Climpact for R gives it missing values.
- **A heatwave already under way when the season starts** is counted. Climpact for R can
  leave it out.
- **Percentile indices of a short base period.** If the data start or end inside the base
  period, Climpact for R can give more than 100% of days. Here they cannot.
- **Where Climpact for R stops with an error** on unusual data, this version leaves the value
  missing and goes on.

Only the first changes a result in these tests. The
[full list](https://github.com/geoffwalmsley/climpactpy/blob/main/TECHNICAL.md#differences-between-python-and-r-and-how-they-are-handled)
has every difference, however small. Older versions of Climpact for R can give other
results, because some of its indices changed between versions. The EHF heatwave indices, for
example, changed in 3.4 and 3.4.3.

## Compared with RClimDex {#rclimdex}

We ran the code of RClimDex 2.0 on 14 stations and compared every index in every year and
month. A [test](https://github.com/geoffwalmsley/climpactpy/blob/main/packages/climpact/tests/test_rclimdex.py)
repeats the comparison on every change, and the
[files RClimDex wrote](https://github.com/geoffwalmsley/climpactpy/tree/main/reference/rclimdex)
are public. We have not tested older versions.

### What differs {#rclimdex-differences}

- **TX10p, TX90p, TN10p and TN90p are days in RClimDex 2.0, and percentages here.** Its
  manual says percent, but its files have the number of days. To see which you have, look at
  the mean over the base period: about 10 is percent, and about 37 is days. To convert,
  divide by the days with data in that year or month and multiply by 100. The values are then
  the same.
- **RX5day is dated differently.** RClimDex counts five days of rain in the month where they
  end; Climpact for R and this version, in the month of the middle day. One monthly value in
  six differs, but only 10 of 860 annual ones, for rain around the new year.
- **R95p, R99p and the percentile indices** can differ if the first or last years of the base
  period have no data. RClimDex then shortens the base period, and says so in its log. Here it
  stays as you set it. Set the shorter period, and the results are the same.

### What it does to your data {#rclimdex-data}

RClimDex **changes** the data it calculates with. This version only lists what looks
wrong, as Climpact for R does.

| In the file | RClimDex | Here |
| --- | --- | --- |
| Rain below 0 mm | removed | listed under [Values too large](guide:quality-control#values-too-large), and used |
| Maximum below minimum | both removed | listed under [Minimum at or above maximum](guide:quality-control#maximum-below-minimum), and used |
| Temperature beyond ±70 °C | removed | listed from ±50 °C, a limit you can change, and used |
| A date that appears twice | the first row is used | the last row is used, and the repeat is listed |

So correct your file after the checks, or bring RClimDex's `.indcal.csv`.

## RClimDex's index names {#names}

RClimDex 1.8-1 and older wrote FD0, SU25, TR20 and ID0 for FD, SU, TR and ID.

| RClimDex | Here | Note |
| --- | --- | --- |
| FD, SU, ID, TR | [fd](index:fd), [su](index:su), [id](index:id), [tr](index:tr) | the same |
| GSL | [gsl](index:gsl) | the same |
| TXx, TXn, TNx, TNn | [txx](index:txx), [txn](index:txn), [tnx](index:tnx), [tnn](index:tnn) | the same |
| TX10p, TX90p, TN10p, TN90p | [tx10p](index:tx10p), [tx90p](index:tx90p), [tn10p](index:tn10p), [tn90p](index:tn90p) | percent here, [days in RClimDex 2.0](guide:coming-from-r#rclimdex-differences) |
| WSDI, CSDI | [wsdi](index:wsdi), [csdi](index:csdi) | the same |
| DTR | [dtr](index:dtr) | the same |
| RX1day | [rx1day](index:rx1day) | the same |
| RX5day | [rx5day](index:rx5day) | [dated by the middle day](guide:coming-from-r#rclimdex-differences) here |
| SDII, PRCPTOT, CDD, CWD | [sdii](index:sdii), [prcptot](index:prcptot), [cdd](index:cdd), [cwd](index:cwd) | the same |
| R10, R20, Rnn | [r10mm](index:r10mm), [r20mm](index:r20mm), [rnnmm](index:rnnmm) | the same |
| R95p, R99p (mm) | [r95p](index:r95p), [r99p](index:r99p) | the same. **[r95ptot](index:r95ptot) and [r99ptot](index:r99ptot) are something else**: a percentage of the year's rain |
| TMAXmean, TMINmean | [txm](index:txm), [tnm](index:tnm) | the same |
| SU, ID, TR or FD with your own threshold | [Your own index](guide:indices#your-own-index) | SU30 is TX > 30 °C. [txge30](index:txge30) is TX ≥ 30 °C, which gives more days |

RClimDex puts the months and the year in one file (`oxford_TXX.csv`, with columns `jan` to
`dec` and `annual`). Here they are two files, `oxford_txx_MON.csv` and `oxford_txx_ANN.csv`.
RClimDex also rounds: PRCPTOT, SDII, R95p and R99p to one decimal, DTR and the mean
temperatures to two.

RClimDex 2.0 does not calculate trends, and older versions used least squares. The trends
here are [Sen's slope](guide:trends#sens-slope), as in Climpact for R, so they can differ
from the ones in an older report.

If you use the R package climdex.pcic: its `climdex.r95ptot` is the total in millimetres,
which is `r95p` here.

## What you gain, and what you do not {#limits}

[What Climpact for R does not have](guide:about#not-in-r) lists the additions, such as
break detection and trends of many stations side by side. There is nothing to
install, or one command on [your own computer](guide:command-line#install).

There are reasons to stay with the R programs:

- They are the original software, written with the expert teams that defined the indices,
  and many published studies used them. This version has one maintainer and no
  [endorsement](guide:about#independent) from WMO or ET-SCI.
- The plots here are drawn differently, and the quality check plots are on the page only:
  there is no `QC_PLOTS.pdf`.
- RClimDex removes impossible values by itself. Here you correct the file.
- Results in this version that Climpact for R does not have, such as breaks, cannot be
  repeated in R by a reader or reviewer.

If Climpact for R stops on a file and you want to stay with it, [Error messages](url:help:errors)
explains the common ones.

Try one station you know before you move. If a result differs and this page does not
say why, please [report it](guide:about#get-help).
