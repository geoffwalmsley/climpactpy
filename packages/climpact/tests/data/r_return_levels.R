# Prints extRemes' GEV fits and return levels of the reference runs' yearly maxima for
# tests/test_extremes.py; the output is stored in tests/data/r_return_levels.txt (C99 hex
# floats, NA for missing). extRemes is not in the reference image: it is installed here from
# the image's own CRAN snapshot (p3m.dev, 2026-09-18). From the repository root:
#   docker run --rm --platform linux/amd64 \
#     -v $PWD/packages/climpact/tests/data:/probe:ro -v $PWD/reference/output:/output:ro \
#     --entrypoint Rscript climpact-r-ref:3.4.3-amd64 /probe/r_return_levels.R \
#     2> /dev/null > packages/climpact/tests/data/r_return_levels.txt
# Series: the annual txx, rx1day and rx5day of every reference run with 30 values or more
# ("y" lines: year and value of the years that have one). Then for each:
#   fit:    fevd(method = "MLE"), stationary: location, scale, shape, negative log-likelihood
#   trend:  the same with the location linear in the year (years since the last one):
#           location in the last year, its slope, scale, shape, negative log-likelihood
#   profile: the return period and the 95% profile likelihood interval of its level, found
#           below with R's optim and uniroot
#   level:  the return period, the level, and extRemes' own interval
#           (ci.fevd(method = "proflik")), which reads it off a smoothed curve of the
#           profile, so it is the less exact of the two
#   last:   the return period and the level in the last year with the trend
install.packages("extRemes", quiet = TRUE)
suppressMessages(library(extRemes))
h <- function(x) paste(ifelse(is.na(x), "NA", sprintf("%a", x)), collapse = " ")
cat("#", R.version.string, "extRemes", as.character(packageVersion("extRemes")), "\n")
nll <- function(m, s, k, y) {
  z <- if (abs(k) < 1e-9) exp(-(y - m) / s) else { b <- 1 + k * (y - m) / s
    if (any(b <= 0)) return(1e10); b^(-1 / k) }
  sum(log(s) + z - (k + 1) * log(z))
}
# The 95% profile likelihood interval of the T-year level, with R's own optimisers.
profile <- function(y, T, best) {
  gumbel <- -log(1 - 1 / T)
  offset <- function(s, k) if (abs(k) < 1e-9) -s * log(gumbel) else s * (gumbel^-k - 1) / k
  at <- best$par[1] + offset(exp(best$par[2]), best$par[3])
  excess <- function(level) {
    # The scale is searched for as how far it is above the lowest that the values allow:
    # a simplex that meets that edge stops there, short of the best fit.
    edge <- function(k) max(0, k * (level - y)) * gumbel^k
    f <- function(p) {
      if (p[2] <= -1 || p[2] > 5) return(1e10)
      s <- edge(p[2]) + exp(p[1]); nll(level - offset(s, p[2]), s, p[2], y)
    }
    lowest <- min(sapply(c(best$par[3], 0.05, 0.25, 0.5), function(k) {
      start <- c(best$par[2], k)
      for (i in 1:3) start <- (o <- optim(start, f, control = list(reltol = 1e-13, maxit = 5000)))$par
      o$value
    }))
    2 * (lowest - best$value) - qchisq(0.95, 1)
  }
  step <- diff(range(y)) / 20
  end <- function(way) {
    far <- at
    for (i in 1:60) { far <- far + way * step * i; if (excess(far) > 0) break }
    if (excess(far) <= 0) return(NA)
    uniroot(excess, sort(c(at, far)), tol = 1e-8)$root
  }
  c(end(-1), end(1))
}
PERIODS <- c(2, 5, 10, 20, 50, 100)
for (run in sort(list.files("/output"))) for (index in c("txx", "rx1day", "rx5day")) {
  path <- Sys.glob(file.path("/output", run, "*", "indices", paste0("*_", index, "_ANN.csv")))
  if (length(path) != 1) next
  d <- read.csv(path, skip = 7, strip.white = TRUE)
  column <- intersect(c("val", index), names(d))[1]
  y <- d[[column]]; year <- d$time
  ok <- !is.na(y) & y != -99.9
  y <- y[ok]; year <- year[ok]
  if (length(y) < 30) next
  cat("series", run, index, "\n")
  cat("year", year, "\n")
  cat("y", h(y), "\n")
  fit <- try(fevd(y, type = "GEV", method = "MLE"), silent = TRUE)
  if (inherits(fit, "try-error")) { cat("fit NA NA NA NA\n"); next }
  cat("fit", h(c(fit$results$par, fit$results$value)), "\n")
  dat <- data.frame(y = y, t = year - max(year))
  moving <- try(fevd(y, dat, location.fun = ~t, type = "GEV", method = "MLE"), silent = TRUE)
  if (!inherits(moving, "try-error")) {
    cat("trend", h(c(moving$results$par, moving$results$value)), "\n")
    p <- moving$results$par
    for (T in PERIODS) cat("last", T, h(qevd(1 - 1 / T, p[1], p[3], p[4])), "\n")
  }
  best <- optim(c(fit$results$par[1], log(fit$results$par[2]), fit$results$par[3]),
    function(p) nll(p[1], exp(p[2]), p[3], y), control = list(reltol = 1e-14, maxit = 5000))
  for (T in PERIODS) {
    level <- as.numeric(return.level(fit, T))
    own <- profile(y, T, best)
    cat("profile", T, h(own), "\n")
    if (any(is.na(own))) next
    # extRemes' interval, searched for a little outside that one.
    wide <- diff(own)
    range <- c(max(own[1] - 0.15 * wide, min(y)), own[2] + 0.15 * wide)
    out <- try(suppressWarnings(ci(fit, alpha = 0.05, type = "return.level",
      return.period = T, method = "proflik", xrange = range, nint = 100)), silent = TRUE)
    bounds <- if (inherits(out, "try-error")) c(NA, NA) else as.numeric(out)[c(1, 3)]
    cat("level", T, h(c(level, bounds)), "\n")
  }
}
