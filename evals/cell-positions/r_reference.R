# Reference values for r_reference.py, from adehabitatHR and spatstat.
# Usage: Rscript r_reference.R cells.csv pairs.csv out.json
# cells.csv: x, y (µm), label; pairs.csv: a, b. Needs adehabitatHR, spatstat, jsonlite.
suppressPackageStartupMessages({
  library(adehabitatHR); library(spatstat.geom); library(spatstat.explore); library(jsonlite); library(sp)
})
args <- commandArgs(trailingOnly = TRUE)
cells <- read.csv(args[1], stringsAsFactors = FALSE)
pairs <- read.csv(args[2], stringsAsFactors = FALSE)
types <- sort(unique(c(pairs$a, pairs$b)))
sub <- cells[cells$label %in% types, ]
spdf <- SpatialPointsDataFrame(sub[, c("x", "y")], data.frame(id = sub$label))
# kerneloverlap estimates every UD on one shared grid (same4all), given as a cell count.
ba <- kerneloverlap(spdf, method = "BA", percent = 90, grid = 200, h = "href", conditional = FALSE)
phr <- kerneloverlap(spdf, method = "PHR", percent = 90, grid = 200, h = "href", conditional = TRUE)
win <- owin(range(cells$x) + c(-1, 1), range(cells$y) + c(-1, 1))
X <- ppp(cells$x, cells$y, window = win, marks = factor(cells$label))
out <- lapply(seq_len(nrow(pairs)), function(k) {
  a <- pairs$a[k]; b <- pairs$b[k]
  G <- Gcross(X, i = a, j = b, r = c(0, 15, 30), correction = "none")
  # kerneloverlap's PHR: res[i, j] = sum(UD_j * HR_i), i.e. j inside i's home range.
  list(a = a, b = b, ba = ba[a, b], phr_a_in_b = phr[b, a], phr_b_in_a = phr[a, b],
       gcross_30 = G$raw[3])
})
write(toJSON(out, auto_unbox = TRUE, digits = 8), args[3])
