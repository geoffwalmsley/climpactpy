title: Temperature in-base quantiles must contain 10th and 90th percentiles
summary: A thresholds file was given for data that already include years of the base period. Leave the thresholds file out.
hint: Error in check.quantile.validity(quantiles, present.var.list, days.in.base)

## What it means {#meaning}

Gridded indices can get their thresholds in two ways:

- **from the data**, when the data include the base period;
- **from a thresholds file**, when they do not, as for a projection of 2050 to 2080.

This message appears when both are true: `thresholds.files` names a file, and the data also
have years of the base period. For those years Climpact needs thresholds that leave out one
year at a time, and a thresholds file does not have them.

Nothing is wrong with your thresholds file.

## How to fix it {#fix}

- **Your data include the base period:** set `thresholds.files=NULL` in
  `climpact.ncdf.wrapper.r`, and keep `base.range`. The thresholds are calculated from the
  data. You do not need the thresholds script.
- **Your data overlap the base period only in part**, for example data from 2000 with a base
  period of 1981 to 2010. Either add the earlier years to the data and use no thresholds
  file, or start the data after the base period.

Historical data and a projection of the same model need two runs:

1. the historical data, with `thresholds.files=NULL`;
2. the projection, with the thresholds file made from the historical data.

Use the same `base.range` in both.

## In this app {#here}

`climpact gridded-indices` has the same rule. It stops before calculating, and says that a
thresholds file can only be used for data outside the base period. See
[Thresholds from another period](guide:gridded#thresholds-from-another-period).
