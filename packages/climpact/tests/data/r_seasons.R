# Prints climdex.pcic 1.2-0's seasonal indices (December to February, March to May, June to
# August, September to November) of a reference station, for tests/test_seasons.py; the
# output is stored in tests/data/r_seasons.txt (C99 hex floats, NA for missing).
# Run in the R reference image (reference/r):
#   docker run --rm --platform linux/amd64 -v $CLIMPACT_DIR:/climpact:ro -v $PWD/packages/climpact/tests/data:/probe:ro \
#     -v $PWD/reference/input:/input:ro --entrypoint Rscript climpact-r-ref:3.4.3-amd64 /probe/r_seasons.R \
#     > packages/climpact/tests/data/r_seasons.txt
# The station is Dublin (Phoenix Park), 1961-2020, base period 1971-2000: it has missing days
# in many seasons. climdex.pcic allows 6 missing days in a season; the run sets 4, the
# limit of Climpact for Python (15 x 3 / 12, rounded; #405). The line "mask6" is the TX
# mask with climdex.pcic's own 6, to show where the two limits differ.
# Lines: "seasons" (climdex.pcic's names, in its order), then one per index. The four
# percentile indices are printed twice: climdex.pcic's own, and "climpact_<name>" with
# Climpact's percent.days.op.threshold (server/climpact.etsci-functions.r), which Climpact
# uses for the monthly and annual ones.
suppressMessages(library(climdex.pcic))
h <- function(x) ifelse(is.na(x), "NA", sprintf("%a", as.numeric(x)))
d <- read.table("/input/dublin_phoenix_park_1961-2020.txt", col.names = c("year", "month", "day", "prec", "tmax", "tmin"))
for (v in c("prec", "tmax", "tmin")) d[[v]][d[[v]] == -99.9] <- NA
dates <- as.PCICt(sprintf("%04d-%02d-%02d", d$year, d$month, d$day), cal = "gregorian")
input <- function(seasonal) climdexInput.raw(
  tmax = d$tmax, tmin = d$tmin, prec = d$prec, tmax.dates = dates, tmin.dates = dates, prec.dates = dates,
  base.range = c(1971, 2000), prec.qtiles = c(0.95, 0.99), temp.qtiles = c(0.05, 0.1, 0.5, 0.9, 0.95),
  northern.hemisphere = TRUE, max.missing.days = c(annual = 15, monthly = 3, seasonal = seasonal))
ci <- input(4)
cat("seasons", gsub(" ", "_", levels(ci@date.factors$seasonal)), "\n")
cat("mask6", h(input(6)@namasks$seasonal$tmax), "\n")
for (name in c("txx", "txn", "tnx", "tnn", "dtr", "rx1day", "rx5day", "tx10p", "tx90p", "tn10p", "tn90p")) {
  x <- get(paste0("climdex.", name))(ci, freq = "seasonal")
  x[is.infinite(x)] <- NA  # a season with no data: Climpact turns -Inf into NA
  cat(name, h(x), "\n")
}
src <- readLines("/climpact/server/climpact.etsci-functions.r")
a <- grep("^get.years <- function", src); b <- grep("^climdex.tn10p <- function", src) - 1
# Climpact's override of percent.days.op.threshold, evaluated inside the climdex.pcic namespace
percent.days.op.threshold <- eval(parse(text = src[a:b])[[2]])
environment(percent.days.op.threshold) <- asNamespace("climdex.pcic")
f <- "seasonal"
for (spec in list(c("tx10p", "tmax", "q10", "<"), c("tx90p", "tmax", "q90", ">"), c("tn10p", "tmin", "q10", "<"), c("tn90p", "tmin", "q90", ">"))) {
  v <- spec[2]; q <- spec[3]
  x <- percent.days.op.threshold(ci@data[[v]], ci@dates, ci@jdays, ci@date.factors[[f]], ci@quantiles[[v]]$outbase[[q]],
                                 ci@quantiles[[v]]$inbase[[q]], ci@base.range, spec[4], ci@max.missing.days[f]) * ci@namasks[[f]][[v]]
  cat(paste0("climpact_", spec[1]), h(x), "\n")
}
