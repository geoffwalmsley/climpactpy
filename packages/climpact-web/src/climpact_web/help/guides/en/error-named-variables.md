title: At least one input file doesn't contain any of the named variables
summary: The names of the variables in the script are not the names in your netCDF file. Look them up in the file and copy them exactly.
hint: Error in create.file.metadata(f, variable.name.map)

## What it means {#meaning}

A netCDF file gives each variable a name, and data providers choose different ones: maximum
temperature is `tasmax` in CMIP6, `mx2t` in ERA5 and `tmax` in many others. The script looks for
the names in its `vars` setting. At least one of your files has none of them.

## How to fix it {#fix}

1. List what is in the file: `ncdump -h yourfile.nc`, or in R
   `names(ncdf4::nc_open("yourfile.nc")$var)`.
2. Copy the names into the script, on the **right** of each equals sign:

    `vars=c(prec="pr", tmax="tasmax", tmin="tasmin")`

    Leave `prec`, `tmax` and `tmin` on the left as they are. Capitals matter.
3. Check that **every** file in `infiles` has at least one of them. A file of something else,
   such as elevation, gives this message too.

Then check the units. Two messages can follow:

- `Units K and kg m-2 d-1 are not convertible`: two names are swapped, and a temperature is
  read as precipitation.
- `No such file or directory`: the path in the script is wrong. It is relative to the folder R
  was started in, so give the full path.

## In this app {#here}

Give the names with `--tmax`, `--tmin` and `--prec`:

```
climpact gridded-indices data.nc --tmax tmax --tmin tmin --prec precip --out results
```

If a name is not in the files, the message says which, and lists the variables that are. On
the Gridded pages of the version on your own computer, you choose the variables from that
list. [Gridded input files](guide:format-gridded-inputs) has the units that are read.
