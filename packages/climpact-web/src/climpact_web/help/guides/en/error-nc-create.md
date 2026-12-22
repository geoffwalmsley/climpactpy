title: Error in nc_create!
summary: The netCDF result could not be written. Usually the output folder does not exist, you may not write to it, or an old result is in the way.
hint: Error in R_nc4_create: Permission denied (creation mode was 4096)

## What it means {#meaning}

Climpact finished reading your data and could not make a result file. "Permission denied"
appears even when the real reason is that the folder does not exist.

We saw this message in three cases:

- **The folder does not exist.** The thresholds script does not make the folder in
  `output.file`.
- **You may not write to the folder**, for example a system folder or a shared drive. The
  indices script makes the folder in `outdir`, but only where you may write.
- **A file with the same name is there and cannot be replaced**, because it belongs to someone
  else or is read-only.

## How to fix it {#fix}

1. Make the output folder yourself, and give its full path: not `./www/output/gridded/`, but
   `/home/you/results/`.
2. Try to save any small file there, to see that you may write to it.
3. Delete or rename the results of the earlier run.

A related message, `'names' attribute [6] must be the same length as the vector`, is about the
**name** of the results. `file.template` must have six parts between underscores:
`var_daily_climpact.sample_historical_NA_1991-2010.nc`.

## In this app {#here}

`climpact gridded-thresholds` and `climpact gridded-indices` make the output folder if they
can. If not, they name the folder and say why. On the Gridded pages of the version on your
own computer, the results go to a folder of the app.
