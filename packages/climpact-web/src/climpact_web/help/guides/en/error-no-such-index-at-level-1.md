title: no such index at level 1
summary: The gridded thresholds script needs maximum temperature, minimum temperature and precipitation together. One or two of them are not enough.
hint: 'list' object cannot be coerced to type 'double' · subscript out of bounds

## What it means {#meaning}

`climpact.ncdf.thresholds.wrapper.r` calculates the thresholds of all three variables. It
does not check that you gave all three, so it stops later, with a message that does not say
so. In version 3.4.3:

| Variables given | Message |
| --- | --- |
| One, or precipitation and one temperature | `Error in y[[d$q.path]] : no such index at level 1` |
| Both temperatures, no precipitation | `'list' object cannot be coerced to type 'double'` |

People also report `Error in data.list$tmin[ind, x] : subscript out of bounds`. We did not
see this one in version 3.4.3. For most of them, giving all three variables solved it.

## How to fix it {#fix}

- **Give all three variables** in `vars`, with the files that hold them in `input.files`:
  `vars=c(tmax="tasmax", tmin="tasmin", prec="pr")`.
- **You only have temperature?** Make a precipitation variable of zeros on the same grid and
  days. The temperature thresholds are not affected. Do not use the precipitation thresholds
  in that file, and say in its name that they are not real.
- **You may not need a thresholds file.** It is only for data outside the base period. If your
  data include the base period, set `thresholds.files=NULL` and run
  `climpact.ncdf.wrapper.r` alone. That script does work with one or two variables, and
  calculates the indices they allow.

If you did give all three, check that their files cover the same days and have the same
`calendar` in the time axis; `ncdump -h` shows it. When they differ, the message is
`all.the.same(ts.list) is not TRUE`. A file with 365 days in every year must say `noleap` or
`365_day`.

## In this app {#here}

`climpact gridded-thresholds` and `climpact gridded-indices` also need all three variables.
They name the variable that is missing, before they calculate anything. Calculating indices
from one or two variables is [planned](https://github.com/geoffwalmsley/climpactpy/issues/443).
See [Gridded input files](guide:format-gridded-inputs).
