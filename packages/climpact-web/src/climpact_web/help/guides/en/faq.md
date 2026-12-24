title: Questions and troubleshooting
summary: Answers to common questions, and what to do when something does not work.

## My file is refused {#file-refused}

Climpact lists each problem with the line of your file. The usual causes are a value
missing from a line, a blank or a code such as `N/A` instead of -99.9 (`NA` is accepted),
or a comma used as the decimal mark. Spreadsheets and CSV exports with other columns are
read too: see [Spreadsheets and other files](guide:station-file#other-files). See also
[Common problems](guide:station-file#common-problems). If the file looks right and is still
refused, [tell us](guide:about#get-help): it may be a layout Climpact should read.

## I have no data of my own {#no-data}

Use [Find a station](url:stations:find). It searches NOAA's public archive of daily records by
place, station or country, shows a record's gaps, and adds the stations you choose: see
[Stations from NOAA](guide:station-file#stations-from-noaa). Some countries have few public
records: ask your national weather service for theirs.

## I only want to see how a place has changed {#explore}

Open [Explore](url:explore:page). It is a map of every station in NOAA's archive with at
least 30 years of daily rain and temperature. Choose one to see how its heat, cold and rain
have changed, with a chart and the trend behind each number. "Open in a workspace" takes the
station on to the quality checks, every index and the files. Explore uses the default
settings, and nobody has checked the record for you: read
[Stations from NOAA](guide:station-file#stations-from-noaa) before you publish a number
from it.

## Some years have no index value {#years-missing}

A year needs at least 350 days of data (no more than 15 missing) and every month at least
all but 3 days. Look at the missing days per year in the
[quality checks](guide:quality-control#missing-days). See
[Missing data](guide:indices#missing-data).

## TX90p, WSDI and other indices are missing {#percentile-missing}

They need percentile thresholds from the base period. If less than a year of your base
period is in the file, they cannot be calculated. Choose a base period inside your data:
see [Choosing a base period](guide:base-period#coverage).

## CDD or CWD is missing in years with complete data {#cdd-missing}

A dry or wet spell that continues into the next year is counted in the year it ends, and
the years before are written as missing, so that no day is counted twice. A spell from
January 2000 to December 2002 gives 1,095 days in 2002 and nothing in 2000 and 2001.

## The growing season or heatwaves look wrong {#hemisphere}

Check the latitude: it decides the hemisphere, and with it the season used. Latitude 0
counts as the Southern Hemisphere.

## How long should the base period be? {#base-period-length}

30 years if possible: 1961-1990 for climate change assessment, 1991-2020 for monitoring.
See [Choosing a base period](guide:base-period#which-years-to-choose).

## Is a trend significant? {#trend-significant}

When its lower and upper bounds are both above zero, or both below. The trend file has no
p-value. See [Interpreting trends](guide:trends#confidence-bounds-and-significance).

## Are my results the same as Climpact for R? {#same-as-r}

Yes: the indices, thresholds, trends and quality checks are calculated to give the same
values as Climpact for R 3.4.3, and the files have the same names and layout. The plots are
drawn differently. A few features are not in Climpact for R: see
[What Climpact for R does not have](guide:about#not-in-r). For the few results that differ on
purpose, and for RClimDex, see [Coming from RClimDex or Climpact for R](guide:coming-from-r).

## What does this error in Climpact for R mean? {#r-errors}

[Error messages](url:help:errors) explains the common ones, such as "line 1 did not have 13
elements" and "Quantiles for tmax are missing", and how to fix the file behind them.

## Is this the official Climpact? {#official}

No. It is an independent project, not affiliated with or endorsed by WMO, ET-SCI or the
authors of Climpact for R. See [About Climpact for Python](guide:about).

## Where is my data kept? {#data-kept}

In the version on your own computer, everything stays on that computer. On a shared
server, your files and results are kept for a few days (the page tells you how long) and
are only visible in your browser session; you can delete them at any time.

[[usage-counts]]
This site counts a few things to see whether it is useful. For each week it keeps five
totals: the workspaces that got their first results, the workspaces changed on two or more
days, the stations added from people's own files, the files that could not be read (by kind
of problem), and the workspaces whose results were downloaded. A workspace made from public
records counts; the sample data do not. The totals don't say who you are, which station you
used or where it is. So that a workspace is counted only once, it keeps a note of what it was
counted for and of the first day it was changed, which is deleted with the workspace. The
version on your own computer counts nothing and sends us nothing.
[[/usage-counts]]

## The calculation is slow or seems stuck {#slow}

A station takes about 10 seconds with plots. The station's page shows the progress as it
goes. You can leave it and come back from [Workspaces](url:stations:workspaces). If a calculation stops
unexpectedly, the page says so and offers to try again. If it stops again, see
[Getting help](guide:about#get-help).

## Can I add my own indices? {#own-indices}

One custom index, counting days above or below a value you choose, is in the Index
settings, under a station's Your inputs: see [Your own index](guide:indices#your-own-index). New indices for the ET-SCI set are
agreed by the expert team.

## Where can I use the results? {#use-results}

The index files are CSV, so any spreadsheet or statistics program reads them. Remove the
-99.9 missing values before calculating with them.
