# Prints zyp 0.11-1's trends of pre-whitened series (zyp.trend.vector, methods "zhang" and
# "yuepilon") for tests/test_prewhitening.py; the output is stored in
# tests/data/r_prewhitening.txt (C99 hex floats, NA for missing).
# Run in the R reference image (reference/r), from the repository root:
#   docker run --rm --platform linux/amd64 \
#     -v $PWD/packages/climpact/tests/data:/probe:ro -v $PWD/reference/output:/output:ro \
#     --entrypoint Rscript climpact-r-ref:3.4.3-amd64 /probe/r_prewhitening.R \
#     | grep -v '^WARNING' > packages/climpact/tests/data/r_prewhitening.txt
# Series, each written out as a "y" line (the doubles R read: its read.csv does not
# always round a 15-digit decimal as Python does, so the test takes them from here):
#   every annual index file of the reference runs below (reference/output/<run>), the
#   plotted column (val, duration or sl for the indices with dates, else the second one),
#   -99.9 as missing, when Climpact would give it a trend (min_trend_data: at least 10
#   values and 70% of the years); and synthetic series:
#   ar1:      80 values with lag-1 autocorrelation about 0.6 and a trend;
#   ar1gaps:  the same with 9 values missing;
#   noise:    60 independent values (zhang leaves the series as it is below 0.05);
#   negative: 60 values with negative autocorrelation;
#   counts:   70 day counts with many ties and a trend;
#   flat:     a constant series (acf is NaN: no result);
#   zeros:    mostly zeros (fewer than 3 non-zero values: no result).
# Each "trend" line: method, then lbound, trend, ubound, sig, autocor, nruns, tau and the
# number of values the test was made on.
suppressMessages({library(zyp); library(Kendall)})
h <- function(x) ifelse(is.na(x), "NA", sprintf("%a", x))
RUNS <- c("sydney", "dublin", "potsdam")
min_trend_data <- function(y) {
  valid <- sum(!is.na(y))
  length(y) > 0 && valid / length(y) >= 0.7 && valid >= 10
}
used <- function(y, method) {
  # The number of values Kendall and zyp.sen were given: those of the series, or of the
  # pre-whitened one, which loses the first value and the value after each gap.
  n <- length(y)
  r <- zyp.trend.vector(y, method = method)
  if (is.na(r[["trend"]])) return(NA)
  if (method == "zhang" && acf(y, lag.max = 1, plot = FALSE, na.action = na.pass)$acf[2] < 0.05)
    return(sum(!is.na(y)))
  sum(!is.na(y[2:n] - y[1:(n - 1)]))
}
emit <- function(name, y) {
  cat("y", name, h(y), "\n")
  for (method in c("zhang", "yuepilon")) {
    r <- suppressWarnings(zyp.trend.vector(y, method = method))
    cat("trend", name, method,
        h(c(r[["lbound"]], r[["trend"]], r[["ubound"]], r[["sig"]], r[["autocor"]],
            r[["nruns"]], r[["tau"]], used(y, method))), "\n")
  }
}
for (run in RUNS) {
  files <- sort(list.files(file.path("/output", run), pattern = "_ANN\\.csv$",
                           recursive = TRUE, full.names = TRUE))
  files <- files[grepl("/indices/", files)]
  for (file in files) {
    table <- read.csv(file, skip = 7, header = TRUE, check.names = FALSE,
                      strip.white = TRUE)
    column <- intersect(c("val", "duration", "sl"), names(table))
    y <- as.numeric(table[[if (length(column)) column[1] else 2]])
    y[!is.na(y) & y == -99.9] <- NA
    index <- sub("_ANN\\.csv$", "", sub(".*[0-9]{4}-[0-9]{4}_", "", basename(file)))
    if (min_trend_data(y)) emit(paste0(run, "/", index), y)
  }
}
set.seed(410)
ar1 <- round(as.numeric(arima.sim(list(ar = 0.6), n = 80)) + 0.03 * (1:80), 2)
emit("ar1", ar1)
gaps <- ar1
gaps[c(3, 10, 11, 12, 30, 45, 46, 70, 79)] <- NA
emit("ar1gaps", gaps)
emit("noise", round(rnorm(60, 15, 2), 1))
emit("negative", round(as.numeric(arima.sim(list(ar = -0.5), n = 60)), 2))
emit("counts", as.numeric(rpois(70, 3 + 0.05 * (1:70))))
emit("flat", rep(2, 30))
emit("zeros", c(rep(0, 28), 1, 2))
