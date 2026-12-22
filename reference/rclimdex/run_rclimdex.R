# Run RClimDex 2.0's quality control and index calculation on one station file, without its
# Tcl/Tk windows.
#
#   Rscript run_rclimdex.R <run> <station file> <N|S>
#
# RClimDex's source files are in /rclimdex. The functions its two buttons call
# (QualityControl, ClimdexInput, IndicesCalculation) are run as they are, with the settings
# the windows would give: base period 1971-2000, every index, and user thresholds that match
# an index of Climpact where there is one. Only the log window and the PDF plots are
# replaced.
suppressPackageStartupMessages({
  library(climdex.pcic)
  library(PCICt)
})
library <- function(...) invisible() # tcltk is not in the image
for (f in c("ecui.r", "ecqc.r", "rclimdexpatch.r", "daysopthreshold.r", "rclimdex.r")) {
  source(file.path("/rclimdex", f))
}
rm(library)
AddLog <- function(message, ...) cat("LOG:", unclass(message), "\n")
WriteTimeSeries <- function(...) invisible()

args <- commandArgs(TRUE)
work <- "/tmp/rclimdex/"
for (d in c("indices", "log")) dir.create(paste0(work, d), recursive = TRUE)

parameter <- list(
  file.loc = work, station = args[1], std.tmp = 3, missing.mark = "-99.9",
  bp.first = 1971, bp.last = 2000,
  lat = if (args[3] == "N") 1 else 2, # the Northern/Southern Hemisphere button
  cal.type = 1, # gregorian
  tmax.upper = 30, tmax.lower = 10, tmin.upper = 25, tmin.lower = 2, prcp.threshold = 30
)
selections <- c(
  "txx", "txn", "tnx", "tnn", "tx10p", "tx90p", "tn10p", "tn90p", "rx1day", "rx5day", "dtr",
  "prcptot", "r10mm", "r20mm", "wsdi", "csdi", "su", "fd", "tr", "id", "cdd", "cwd", "gsl",
  "sdii", "r95p", "r99p", "summ", "fdmm", "trmm", "idmm", "rnnmm"
)
parameter[selections] <- 1
rclimdex.env$parameter <- parameter

rclimdex.env$data <- read.table(args[2], header = FALSE) # as RClimDex's ReadTable
names(rclimdex.env$data) <- c("year", "month", "day", "prcp", "tmax", "tmin")
QualityControl()
IndicesCalculation(ClimdexInput())

files <- list.files(paste0(work, "indices"), full.names = TRUE)
invisible(file.copy(files, "/out", overwrite = TRUE))
