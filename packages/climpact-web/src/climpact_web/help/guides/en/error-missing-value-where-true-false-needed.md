title: missing value where TRUE/FALSE needed
summary: In the gridded script, the list of indices has a name that Climpact does not know, or an index that your variables cannot give.
hint: Error in if (cdx.meta$var.name[i] == "rxdday")

## What it means {#meaning}

The message mentions `rxdday`, but the problem is rarely that index. The script goes through the
list in its `indices` setting and finds one that it cannot calculate. We saw it for:

- **a name that is not an index**, such as a spelling mistake;
- **an index that needs a variable you did not give**: `tx90p` with only precipitation, for
  example.

## How to fix it {#fix}

- **Set `indices=NULL`** and run again. Climpact then calculates every index your variables
  allow. If that works, the list was the problem.
- **Copy the names** from the `Short.name` column of `server/climate.indices.csv`. The
  [index reference](url:help:index_reference) here has the same names.
- **Leave out what your variables cannot give.** With precipitation only, that is everything
  based on temperature, including SPEI and the heatwaves.

If `indices=NULL` gives the same message, the list is not the cause. Try the script with the
sample grid that comes with Climpact. If that works, compare your file's variables, units and
time axis with the sample's.

A different message, `rows.per.slice >= 1 is not TRUE`, is about the size of the grid. Raise
`maxvals` in the script, for example from 10 to 20.

## In this app {#here}

An unknown name in `climpact gridded-indices --indices` stops with that name and the list of
names you can use. An index that needs a variable you do not have stops with both names:
`spei needs maximum temperature and minimum temperature, which these data do not have`. Without
`--indices`, the command calculates the indices your variables allow. On the Gridded pages you
choose the indices from a list, which has only those your variables allow.
