# Changelog

All notable changes to `climpact` and `climpact-web`, which are released together with one
version number ([RELEASING.md](RELEASING.md)). Versions follow
[Semantic Versioning](https://semver.org/); the format follows
[Keep a Changelog](https://keepachangelog.com/).

## Unreleased

## 0.4.0 - 2026-12-30

The web app now opens on **Explore**, a map of the world's weather stations: choose one and
see how its climate has changed, with no data of your own. It also finds public records in
NOAA's archive and reads spreadsheets as they are. For a paper there are indices over a season
of your own, trends that allow for autocorrelation, a map and a table of the trends, figures
ready for a journal, a methods text with its references, and return levels.

**Sector comparisons change** (#428). A year with more than 15 days missing no longer has a
mean temperature or a number of days above 30 °C in the scatter plots: Climpact for R averages
the days there are, so a year with only its summer looks very hot. A sector file that skips a
year is detrended by year instead of by row. **Calculate again any comparison of a station or
a sector file with such years.** The Sydney sample's results are the same. `--r-compatible`
gives R's numbers.

### Upgrading the hosted site

- **Paste `deploy/cloudflare/rate-limit.txt` into the rate-limiting rule again** (runbook
  E6): it has three more lines, two for the addresses that fetch a record (#399) and one for
  Explore's first visit to a station (#469). The new rule also works with 0.3.0, so it can be
  pasted first.
- **Paste both cache rules again** (runbook E7): `deploy/cloudflare/cache-static.txt` and
  `deploy/cloudflare/cache-bypass.txt` each have one more line, so that Cloudflare keeps the
  stations of Explore's map (`/explore/stations.json`) for an hour. Change the two together.
  Until then the site works, and every visitor's map asks the server for the list.
- `compose.yaml` has a new service, `station-proxy`, which lets the worker reach
  `www.ncei.noaa.gov` and nothing else (#398). The deploy starts it. The worker downloads the
  list of stations (48 MB) at its first start, so Explore's map is empty for the first minute
  or so, and it keeps at most 1 GB of records.
- No setting needs changing: the new ones in `.env.example` have defaults. The usage totals
  (#379) stay off until `CLIMPACT_WEB_USAGE_COUNTS=true` is set (runbook, "Usage totals").
- Workspaces and results are kept, and 0.3.0 works with the upgraded database if a deploy
  rolls back (#457).

### climpact

- **Indices over a season of your own** (#405, #406), such as November to March or a crop's
  growing season: what users of Climpact for R asked for most, and R does not have.
  `climpact run --season nov mar` and `climpact batch --season nov mar` write a file per
  index for the season (`sydney_txx_NDJFM.csv`) and their trends (`sydney_trend_NDJFM.csv`),
  with plots and report pages, and change no other file. In Python,
  `IndexParams(season=Season(11, 3))` and `Results.seasonal`; `Season` is a new public name.
  A season is 2 to 11 whole months, named `2000/01` when it crosses the new year. For gridded
  data (#409), `climpact gridded-indices --season nov mar` writes a netCDF file per index for
  the season (`txx_NDJFM_...nc`, a step per season), and `--trends` adds their trends to
  `trends.nc` (not yet on the web app's map, #472).
- **Trends that allow for one year resembling the next** (#410). Sen's slope and its 95%
  interval, as in Climpact for R, find too many significant trends in a series where one year
  resembles the next. `climpact run --trend-method zhang`, `climpact batch --trend-method
  zhang` and `IndexParams(trend_method="zhang")` also write
  `<station>_trend_prewhitened.csv`: each yearly trend with the lag-1 autocorrelation removed
  first (the `zhang` method of the R package zyp, matched bit for bit), with its p-value,
  whether the series was pre-whitened, and the number of years the test used. The plots, the
  PDF report and `Results.trends` then use these trends and say so. Off by default; the trend
  file and every other table are unchanged.
- **Figures ready for a journal** (#413). `climpact figure` draws the chosen indices at the
  chosen stations as panels (a), (b), (c), one or two columns wide, as PDF, SVG or a 600 dpi
  PNG: shared axes, Sen's slope and its interval, no text under 7 points, and a caption to
  start from. Climpact for R's plots are a page each, for the screen.
- **Return levels** (#416): how heavy the 1-in-50-year day of rain is, and how hot the hottest
  day. `climpact return-levels --out outputs` fits a GEV distribution to the yearly TXx, Rx1day
  and Rx5day of stations already run, and gives each level with its 95% profile likelihood
  interval, never without. It refuses records of fewer than 30 years and return periods longer
  than twice the record, and when the yearly values have a trend it also gives the levels in the
  climate of the last year. Checked against R's extRemes. They describe one station's record and
  are not a substitute for engineering design standards. Climpact for R has none.
- **Climpact for Python has a DOI** (#378): [10.5281/zenodo.25517932](https://doi.org/10.5281/zenodo.25517932) leads to the
  latest version on Zenodo, and each version from 0.3.0 on has its own. "Copy citation", "Copy
  methods text" and "How to cite it" give it instead of the repository's address.
- `climpact stations` keeps its copy when a new download can't be read, and follows no
  redirect to another server (#398).
- **Python 3.15** is supported and tested (#451).
- **A new install with uv works again** (#494). Since numpy 2.6.0 came out on 2026-12-28,
  `uv pip install climpact` took it with a beta of numba from 2025, and `climpact` stopped at
  "module 'numpy' has no attribute 'row_stack'". `numba>=0.64` is now a dependency, so numba
  chooses a numpy it supports. `pip install` was not affected.

### climpact-web

- **Explore** (#469): a map of the world's weather stations, and a station's climate at a
  glance. The header's first link shows every station of NOAA's archive (GHCN-Daily) with at
  least 30 years of daily rain and temperature, coloured by the length of its record. Choosing
  one gets its record and says in plain words how its temperature, heat, cold and rain have
  changed: the last ten years against 1961–1990, warming stripes, a chart and Sen's slope
  behind each number, its records and a usual year. "Open in a workspace" takes the station on
  to the quality checks, every index and the files. A summary is calculated once, with the
  default settings, and kept for every visitor for 30 days. On the hosted site it takes none of
  a visitor's daily calculations: it has limits of its own, and checks once a visit that a
  person is asking.
- **A new first page** (#475) that leads into Explore. It asks one question, "How has the
  climate changed in your town?", over the map, with one search: type a town, a city or a
  station and the map opens on the station there whose record says most. A place near you
  (from the browser's time zone; nothing is asked), a station at random and four stations to
  start with are beside it. Below, "Do your own analysis" starts a workspace from public
  records, which need no data of your own, or from your own files. "Upload your data" is at
  the end of the header on every page. The page's first-run tour is gone.
- **Find a station** (#399, #398): the web app searches NOAA's archive of daily records
  (GHCN-Daily) by town, station, coordinates or country, on a list and a map. It shows a
  record's gaps against the base period before you choose it, and gets up to 10 stations at a
  time into the review table. Their source and citation are on Quality, in the methods text,
  in `climpact_run.json` and in the workspace file. A local install downloads the list of
  stations (48 MB) when you ask it to; the hosted site keeps its own up to date.
- **Add stations reads spreadsheets and other files** (#396): Excel workbooks, CSV exports and
  text files with the columns in any order, dates in one column, a row a month, several stations
  in a file or a file for each variable. It shows the file beside how Climpact reads it, says why, and
  asks what the file can't settle, such as whether 01/02/1961 is in January or February. Later
  files with the same columns are read the same way. Files in Climpact's own format go
  straight to the table, as before. `climpact_run.json` and the workspace file record how each
  file was made (`converted_from`).
- **Replace file takes a corrected spreadsheet or CSV export** (#465), when a file with the same
  columns was added to the workspace before. It took only files in Climpact's own format.
- **The review table's "12 of 30 base years"** counts only years with at most 15 days
  missing, for the variable with the fewest (#396). It counted every year between the first and
  the last.
- **A season of your own** (#408): "Season" in a workspace's index settings, such as November
  to March. The Indices, the trends of all stations and "Overlay the series" then have a choice
  between Annual and the season, and an index's page shows it beside Annual and Monthly. The
  files of all stations have the season's rows too (`TXx_NDJFM`), with a new last column,
  `season`. Without a season, every page and file is as before.
- **Allow for autocorrelation** (#474), in a workspace's index settings, uses the trends with
  the lag-1 autocorrelation removed (#410, above). Every page that calls a trend significant
  names the method, and the trends of all stations have a new last column, `autocorrelation`.
- **A methods text and its references** (#414), on the Files of a workspace and of each
  station: paragraphs for a paper that say what was calculated (the stations, their years and
  variables, the quality thresholds, the break tests, the base period, the settings that are
  not the default, and the trends), and the works they cite as BibTeX and RIS for Zotero and
  other reference managers. It is built from `climpact_run.json` with fixed sentences and names
  only what was done. It replaces the one sentence of "Copy methods text".
  `climpact_run.json` now also has each station's variables, its own index settings and
  whether it was tested for breaks.
- **Figure for a paper** (#413), under Compare an index's interval plot, makes the same file
  as `climpact figure` (above) from the indices and stations you choose.
- **A trend table for a paper** (#415). "Table for a paper", beside the trend grid's CSV,
  shows the grid as a paper prints it: a station a row, an index a column, Sen's slope per
  decade with its 95% interval and an asterisk when the interval excludes zero, and a caption
  and notes that say the years, the method and the software. Copy it into Word or a
  spreadsheet, or download it for Word, Excel, LaTeX or as CSV.
- **A map of the trends** (#412) under a workspace's trend grid: the index selected in the
  grid, at each station's place. A triangle points up for an increase and down for a
  decrease, is larger for a larger trend, and is filled when the trend is significant, so
  the map also reads in black and white. Stations close together are drawn apart, with a
  line to each one's place. Save it as a PNG or an SVG, with its title and key, for a paper
  or a report. It needs no internet connection.
- **Compare an index opens at once with more than eight stations** (#489). Every page that
  compares stations calculated all their trends again: about 9 seconds a page with ten
  stations. Now only the first page does, in about 6 seconds.
- **Gridded runs without all three variables** (#447). A grid of precipitation alone, or of
  temperatures alone, can now be calculated on the Gridded pages. On Set-up, choose "Not in my
  data" for the variable you do not have; Climpact chooses it for you when nothing in the files
  could be that variable. The page says which indices are left out and why, and offers only the
  others. A thresholds file needs only the thresholds of the variables you have, and is now
  checked before the run starts. `run.json` lists the indices left out (`indices_left_out`).
- **Quality's "Large day-to-day change" shows every change** (#464). Only the first row had its
  temperatures; the others said "missing". The daily chart and the CSV files were right.
- **A hosted site can count how it is used, without tracking people** (#379). With
  `CLIMPACT_WEB_USAGE_COUNTS=true` it keeps five totals a week: the workspaces with their first
  calculated indices, the workspaces changed on two or more days, the stations added from
  people's own files, the files that could not be read by kind of problem, and the workspaces
  whose results were downloaded. Nothing in them says who, which station or where. The sample
  data do not count. It is off by default, and the help says what is counted while it is on.
  `climpact-web manage usage` prints the totals. A copy on your own computer counts nothing.
- **A teaching pack** (#391): a half-day exercise from a station file to a trend you can defend,
  with two stations with planted problems, trainer's notes with the answers, and how to
  install Climpact on many computers without the internet. It is in
  [docs/teaching](docs/teaching/README.md).

## 0.3.0 - 2026-12-22

Climpact for Python goes beyond Climpact for R: it looks for breaks in a station's series,
finds and downloads public station records, reads spreadsheets, and can be used from Python.
Rain-only stations are judged on what they measure, and the help has a guide for people coming
from RClimDex or Climpact for R. This release also has a **security** fix for anyone hosting
the web app.

**Sector correlations change** (#404). An index's correlation now leaves out the years
without a value. Until 0.2.0 a missing index value was correlated as the number -99.9, as
Climpact R does, which could create a correlation from the missing years alone or hide a
real one: for Sydney and its sample wheat yields, frost days (0 in every year) correlated
at -0.25. **Calculate again any sector correlation of a station with missing years.**

### Upgrading the hosted site

- **Paste `deploy/cloudflare/rate-limit.txt` into the rate-limiting rule again** (runbook
  E6): it has one more line, for the break detection settings (#367). The new rule also works
  with 0.2.0, so it can be pasted first.
- Nothing else is needed. No setting changes, workspaces and results are kept, and 0.2.0 works
  with the upgraded database if a deploy rolls back (#452).

### climpact

- Sector correlation (#404): missing years are left out, and the correlation table has the
  number of years used and the 95% interval (`years`, `lower`, `upper`) after R's columns.
  An index with fewer than 10 years, or that does not vary, has no correlation.
  `--r-compatible` gives R's numbers and R's table.
- Homogeneity break detection (#34): the built-in homogeneity module `detect`
  (`--homogeneity detect`) tests the annual and monthly mean TX and TN and the annual PRCP
  of a station with Pettitt's test, the SNHT and RHtestsV4's PMFred and PMTred, and writes
  the breaks it finds, with the station history near them, to `homogeneity/`. It reports
  breaks only and leaves the data unchanged. Climpact R has no homogeneity check; the
  tests match R's `trend` package and RHtestsV4 on the 14 reference stations.
- Python API (#384): `climpact.calculate` takes a station file or a pandas DataFrame and gives
  the indices, their trends and the tables of the files. `climpact.__all__` is the public API,
  which stays stable from one minor version to the next. See
  [Using Climpact from Python](docs/python.md) and its four notebooks.
- `climpact convert` (#395) turns spreadsheets and CSV exports into station files: columns in
  any order, decimal commas, inches, °F or tenths, one date column, a row per month, one
  file per variable. It shows how it read the file, and asks when it can't know, such as
  day/month or month/day. `.xlsx` files need `pip install
  'climpact[excel]'`.
- `climpact stations search` and `climpact stations get` (#397) find public daily records in
  GHCN-Daily, NOAA's archive, by name, country, distance, variables and years, show how
  complete they are, and write them as station files with their source and citation.
  New dependency: platformdirs.
- Errors that say what to fix (#444). `climpact run` stops with one line, such as "line 5: 5
  values, expected 6", where it printed a Python traceback, and names a one-column date or
  semicolons. -999, -9999 and similar values are still used as data, as in Climpact R, but now
  with a warning. `climpact gridded-thresholds` makes the output folder, and a wrong variable
  name lists the variables the files have.
- `climpact gridded-indices` and `climpact gridded-thresholds` work on a grid with one or two
  of maximum temperature, minimum temperature and precipitation (#443): they calculate what
  the variables allow, and list what they leave out. Climpact R does so for the indices
  (all four new reference runs match it), but its thresholds script needs all three.
  `--prec ''` leaves a variable out. In Python, `GriddedInput.files` and `names` hold only
  the variables there are (`GriddedInput.variables`).
- The PDF report of a station that measures only rain, or only temperature, no longer counts
  the other variables as missing days or lists checks that could not run, and says what the
  file does not have (#400).
- The PDF report's cover says "Climpact for Python" and that the project is independent
  (#376).

### climpact-web

- **Security:** Django 6.0.11 is now the minimum (#430). It fixes seven advisories, one of
  them critical (CVE-2026-132092). Anyone hosting the app should upgrade.
- Possible breaks (#365, #367): each station's checks also look for breaks in its series, and
  its Quality page shows them on a chart with the tests that found them. The Stations table
  has a Possible breaks column, and Workspace settings has the tests, variables, level and
  shortest segment, a station history file, and a switch to turn it off. The data and the
  indices do not change.
- A workspace saved to a file by this version holds its break detection settings, and 0.2.0
  cannot open it. Files saved by 0.2.0 open as before (#367).
- About Climpact for Python (#376): a help page on who makes it, how it relates to Climpact
  for R and what Climpact for R does not have. Every page's footer says that the project is
  independent, not affiliated with or endorsed by WMO, ET-SCI or the authors of Climpact
  for R.
- Getting help (#377): the help says how to report a file that doesn't work or a result that
  looks wrong, and the "Something went wrong" page links to the form.
- Citing (#378): "Copy citation" and "Copy methods text" name Climpact for Python, its
  version and its address, and the help says how to cite it. `CITATION.cff` gives the
  reference on GitHub.
- Add stations (#438) says how much of the base period a file covers ("12 of 30 base years")
  beside its missing data. Until now it said "under a year in the base period" of every file
  that did not cover all of it.
- Coming from RClimDex or Climpact for R (#381): a guide to bringing your files, where each
  step is, RClimDex's index names, and every result that differs. RClimDex 2.0 was run on 14
  stations for it: 24 of its 29 indices are the same, and its TX10p, TX90p, TN10p and TN90p are
  days, not percent.
- Add stations warns about -999, -9999 and similar values, and says so when a file has
  semicolons between its values or the date in one column (#444).
- Error messages (#382): ten help pages on the common errors of Climpact for R, such as "line 1
  did not have 13 elements" and "Error in nc_create!": what each means, how to fix the file or
  the script, and what this app does with the same file.
- Ready for a second language (#385). The app is still in English only.
  [Translating the web app](docs/translating.md) says what is needed for Spanish, French or
  Portuguese, and who checks it. Charts, numbers and the help's addresses work in other
  languages, and the CSV files stay the same in all of them.
- Rain-only stations (#400): a station that measures only rain, or only temperature, is judged
  on what it measures. A complete rain record is "Ready" with 0% missing, where it was "Fix
  first" with 66.7% missing, and the indices that need the other variables are one closed line
  instead of a warning.
- Works with Django 6.1 too, and with dj-database-url 2.1, so that both packages can be
  published on conda-forge (#383).

## 0.2.0 - 2026-11-23

The web app is redesigned around **workspaces** for people who already know Climpact: a
workspace holds one station or a whole network, with its settings, quality checks, indices,
comparisons and files together. `climpact` gains gridded trends, multi-file gridded inputs
and a documented command line.

### Upgrading the hosted site

- **The upgrade deletes the stations and batches people have open** (decided on #231):
  they don't fit the workspace model, and their files go after the retention period. Its
  migrations can't be undone by deploying 0.1.3 again, so take a database dump first
  (`deploy/README.md` › "Backups" › "A dump by hand").
- **Paste `deploy/cloudflare/rate-limit.txt` into the rate-limiting rule again** (runbook
  E6): every job-starting address moved (#256, #271, #310, #360). Until then the old rule
  counts addresses that only redirect, and nothing that starts a job.
- New settings, with defaults that suit climpact.app: `CLIMPACT_WEB_WORKSPACE_EXPIRY` (on
  when hosted), `CLIMPACT_WEB_SPECULATIVE_MAX_QUEUED` (3) and `CLIMPACT_WEB_PUBLIC_URL`
  (`https://climpact.app` in `compose.yaml`). `CLIMPACT_WEB_MAX_DAILY_JOBS_PER_IP` now
  defaults to 50 (was 30), and the jobs of one change count as one.

### climpact

- Gridded trends (#290, #348): a gridded run can also write `trends.nc` (`--trends` on the
  command line), each cell's Sen's slope per decade, its 95% interval and base-period
  mean, and the grid mean, for annual and monthly indices. R's gridded code has no
  counterpart.
- A gridded variable split across many files (by year, say) is joined along time (#291).
- The command line's options have help text and metavars, and `climpact.cli.build_parser`
  is public, so the web help can document it (#319).

### Web app: workspaces

- Workspaces (#231, #253): a station or batch belongs to a workspace, which expires as a
  whole after its last change when hosted, and stays until deleted locally. The jobs a
  station shows are kept as long as it is.
- Workspace settings (#254): the base period, the quality thresholds and the index
  settings belong to the workspace. A change recalculates every station in it, as one
  change, and "Undo the change" puts the settings and the earlier results back while the
  recalculation is on the way. A station's own values from a metadata file stay its own.
- Add stations (#233, #271, #351): one page takes one station file, many, a
  metadata file or a zip, shows a review table checked in one pass, and adds them. It
  replaces the old New station and batch forms, whose addresses redirect to `/add/`. A
  quota refusal on one station makes nothing.
- A batch fills its workspace (#255, #311): every station of a batch is a station of the
  workspace, with its state (waiting, calculating, done, not run, failed and why).
- Addresses (#256): a workspace is `/w/<id>/` and a station's pages are under it
  (`/w/<id>/<station>/quality`, `.../indices`, `.../indices/<index>`). Old
  `/station/<id>/…` and `/batch/<id>/…` links redirect while their station is kept.
- The landing page, Get started and Workspaces, which lists every workspace of this
  browser, replace "Your calculations" (#242). A workspace's overview lists its stations
  and their verdicts, and a workspace with one station opens straight on it (#234, #298).
- Compare trends across stations in a trend grid, and overlay one index's series at every
  station (#238, #276, #279, #315).
- Files (#239, #269, #274, #307): one place for every download, with all-station CSVs and
  `climpact_run.json`, a record of what the results were made from. Hosted, a workspace
  can be kept 7 more days or deleted there.
- Save a workspace to a file and open it again, on this computer or another (#240). Copy
  a station to another workspace (#241).

### Web app: the station pages

- Quality is a short worklist with a verdict (Ready, Usable, Fix first), shown as list and
  detail with charts and per-check columns (#174, #202, #222, #235, #264, #308).
- Indices is one dense table across the whole window, with short names beside the codes,
  a detail pane, and a page per index with axes, the interval band and the annual values
  (#175, #200, #218, #236, #237, #263, #286).
- Calculation starts with the defaults while you look at the quality checks, and settings
  are adjusted and recalculated rather than resetting the station (#178, #179). Out-of-date
  results say so, and their header and downloads match what is shown (#223); a run that made
  no index table says there is nothing to show (#268).
- Inputs (the file, the station's details, the base period, the thresholds and the index
  settings) are one panel of sheets, and a new station has one setup page (#198, #199,
  #201).
- The charts are interactive again (#283); the read-out rounds an anomaly once (#349).
- Fixes: the web app labels TMge10 "TM of at least 10 °C" (R's catalogue says TX, but
  it counts TM days; #217); Enter in Add stations' review
  form checks the table and never adds (#318).

### Web app: look and help

- A new design for experts (`DESIGN.md`, #172, #232): colour tokens in light and dark,
  section headers with Help, a site header that stays in view, a phone layout, and one way
  of writing numbers and units (minus signs, decimals, coordinates) everywhere (#173,
  #189, #196, #197, #203, #226, #227, #284).
- The help is documentation (#177, #319, #325, #337, #342): a help frame with contents,
  a page per index, the command line and the file formats, which search engines may index
  on the hosted site (`/sitemap.xml`, `/robots.txt`); the guides follow Add stations and the
  workspace.
- Gridded runs (#289–#296, #301, #320, #321, #330): a list of runs and a run page with Map,
  Files and Set-up; a set-up page with a summary panel that chooses files from a folder
  listing; a map with an index rail, every cell, a coastline and a cell pane, with Base
  mean, Anomaly and Trend views and the grid mean, for annual and monthly files; the run's
  stages while it calculates and what to change when it fails. Local runs stay until
  forgotten. Gridded runs stay off on the hosted site.
- The English message catalogue is kept current (#205).

### Hosting

- The Cloudflare rate limit counts the new job-starting addresses (#310, #360), and a test
  fails when a job-starting view isn't counted. `compose.yaml` and `.env.example` name the
  same settings, which a test checks.
- Turnstile (#169): the "checking that you are a person" texts moved to `data-text-*`,
  since Turnstile reads `data-retry` as its own setting.

### Development

- The tests run in parallel with pytest-xdist (#181), and the browser accessibility checks
  are left out of the default run and faster (#180, #182).
- Pull requests that change the web app's look show screenshots, published to the
  `pr-screenshots` branch (`scripts/pr-screenshots.sh`).

## 0.1.3 - 2026-11-16

Changes to the hosted web app and the deployment docs. `climpact` itself is unchanged.

- Content Security Policy (#164): every page's policy now carries a per-request nonce in
  `script-src`, which Cloudflare copies onto the scripts it adds at the edge (its bot
  detection), so they run without violations; still no `'unsafe-inline'`. In hosted mode
  the policy also allows Cloudflare Web Analytics' beacon (new setting
  `CLIMPACT_WEB_CF_WEB_ANALYTICS`, default `true`; set `false` if the zone's Web
  Analytics is off).
- Turnstile (#163): a form sent before Cloudflare's check has finished is no longer
  refused with "Not accepted" (as with the sample's "Details look right" button on step
  1). The form waits, says it is checking that you are a person, and is sent as soon as
  the check finishes; if the check fails it says so and offers to try again.
- Operations (#127): the runbook (`deploy/README.md`) gains *Alerts* (DigitalOcean uptime
  check on `/healthz`, memory, disk and CPU alerts, a $15 billing alert), *Backups* (the
  decision: none, and a by-hand dump before a risky migration), *Credentials* (every
  secret, where it lives and how to rotate it) and *Operating the server* (rotating
  secrets, resizing, rebuilding from nothing). New Cloudflare skip rule
  `deploy/cloudflare/waf-skip-healthz.txt` so the uptime check is never challenged, and
  `deploy/check-edge.sh` checks that `/healthz` answers and is not cached.

## 0.1.2 - 2026-11-16

Changes to the web app and the deployment. `climpact` itself is unchanged.

- Content Security Policy (#137): every page of `climpact-web` (local and hosted) sends an
  enforced policy with no inline scripts or styles and no `eval`. The theme script, the
  chart skeleton's no-JS style and the `style=` attributes moved to files and classes, and
  htmx runs with eval and script tags off. Turnstile's `https://challenges.cloudflare.com`
  is allowed only when its keys are set. New setting `CLIMPACT_WEB_CSP_REPORT_ONLY`
  (default `false`): `true` reports violations in the browser console without blocking.
- Deploy on release (#126): publishing a final GitHub Release deploys it to climpact.app.
  The release workflow's new `deploy` job sends a signed request through the Cloudflare
  Tunnel to a deploy hook on the Droplet, which runs `deploy/update.sh` (fetch, pull,
  migrate, start, health check, automatic rollback) and waits until `/healthz` reports the
  new version. `update.sh` replaces `climpact-use`. The worker now gets 120 s to hand back
  its running job when stopped.

## 0.1.1 - 2026-11-16

Changes to the hosted web app (`climpact-web` in hosted mode, and its image). `climpact`
itself and the local `climpact-web` are unchanged.

- Abuse limits for the hosted site (#125), all off in local mode: Cloudflare Turnstile on
  the forms that upload a file or start a job (on when `CLIMPACT_WEB_TURNSTILE_SITE_KEY`
  and `_SECRET_KEY` are set); per-visitor quotas on jobs waiting or running and on jobs
  started in 24 hours, counted by Cloudflare's `CF-Connecting-IP`; no new jobs while the
  queue is full or the disk is low; a wall-clock limit on one job (60 minutes). Refusals
  show a plain page and are logged with the address and the reason. New settings:
  `CLIMPACT_WEB_MAX_ACTIVE_JOBS_PER_IP`, `_MAX_DAILY_JOBS_PER_IP`, `_MAX_QUEUED_JOBS`,
  `_MIN_FREE_DISK_GB`, `_JOB_TIME_LIMIT_MINUTES`. A database migration
  (`jobs/0002_abuse_limits`) runs on upgrade.
- Hosted mode sends `Strict-Transport-Security` with `includeSubDomains`, and every answer
  without its own `Cache-Control` is marked `private`, so Cloudflare never caches a
  visitor's downloads (#124).
- Deployment: `deploy/compose.yaml` passes the new settings and puts `web` on the
  `egress` network (for Turnstile's check), `deploy/.env.example` sends HSTS for a year,
  and the runbook covers the Cloudflare edge settings and the Turnstile keys.

## 0.1.0 - 2026-11-15

The first release on PyPI. The same code as 0.1.0rc1, which was published to TestPyPI
and checked; see that entry for what it contains.

## 0.1.0rc1 - 2026-11-15

The first release: the Python port of Climpact 3.4.3 and its web app.

- `climpact`: the Climpact indices of daily climate extremes for stations (single and
  batch runs), quality control, thresholds, trends, sector correlation and gridded
  (netCDF) data, written as Climpact's output files, with plots and a PDF report (the
  `plots` extra). Checked against R Climpact reference runs (see TECHNICAL.md for the
  parity status and the differences from R).
- `climpact-web`: the browser app for station, batch and gridded runs, on your own
  computer (`climpact-web`) or hosted (the `ghcr.io/geoffwalmsley/climpact-web` image).
- The core's distribution is named `climpact` (it was `climpactpy` during development,
  never published) and outputs credit "Climpact for Python X.Y.Z (port of Climpact
  3.4.3)". The gridded default file name template is now
  `var_daily_climpact_historical_NA_<first year>-<last year>.nc`.
