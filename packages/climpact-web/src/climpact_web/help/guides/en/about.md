title: About Climpact for Python
summary: Who makes this software, how it relates to Climpact for R, what Climpact for R does not have, and where to get help.

## An independent project {#independent}

Climpact for Python is an independent open-source project. It is not affiliated with or
endorsed by WMO, ET-SCI or the authors of Climpact for R.

This site, the `climpact` command and the Python packages are all Climpact for Python.
The source code is on [GitHub](https://github.com/geoffwalmsley/climpactpy), under the GNU
General Public License, version 3 or later.

## The original Climpact {#original}

[Climpact](https://climpact-sci.org/) is written in R. Its indices were defined by the WMO
Expert Team on Sector-specific Climate Indices (ET-SCI), and it builds on the climdex.pcic
package of the Pacific Climate Impacts Consortium. Its
[source code](https://github.com/ARCCSS-extremes/climpact) is open too. These pages call it
"Climpact for R".

Climpact for Python is based on its version 3.4.3. The index files, thresholds, trends and
quality checks are tested against that version on every change, and have the same names,
layout and values. Results from the two can be compared directly.

## What Climpact for R does not have {#not-in-r}

| Feature | Where it is |
| --- | --- |
| Break detection: four tests for sudden shifts in a series | [Quality](guide:quality-control#possible-breaks), and `--homogeneity detect` |
| A verdict on each station's data | Quality |
| Many stations in one workspace, with their trends side by side | The workspace's overview |
| Missing years left out of sector correlations, with a 95% interval for each | [Comparing with sector data](guide:sector#missing-years) |
| Trends, base-period means and grid means for gridded data | [Gridded data](guide:gridded#output-files), `trends.nc` |
| A PDF report for each station | The station's Files |
| Checks and indices added by other packages | [Plugins](guide:command-line#plugins) |

Name this software and its version when you report results from any of these. A reader
cannot repeat them with Climpact for R.

## Which one made a file {#which-one}

The index CSV files are the same as those of Climpact for R, so they do not say which
software wrote them. These do:

- `climpact_run.json`, in every zip from the site: the software, its version and the
  settings;
- the PDF report, on its cover and at the foot of every page;
- the plots, under the chart;
- the gridded thresholds and trends (`trends.nc`), in their attributes. The netCDF files of
  the indices have the attributes Climpact for R gives them, so keep `run.json` with them.

## Getting help {#get-help}

Look in [Questions and troubleshooting](guide:faq) first. If that does not solve it, open
an issue on
[GitHub](https://github.com/geoffwalmsley/climpactpy/issues/new/choose) (you need a free
account). There is a form for each case: a file that does not work, a result that looks
wrong, and an idea.

Issues are public, so do not attach data you are not allowed to share. A few lines with
made-up values, in the same layout as your file, are usually enough.

This is a small project, and replies can take a while. Wrong results come first.
