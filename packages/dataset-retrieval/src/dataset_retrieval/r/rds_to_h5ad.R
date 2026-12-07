# Convert a Seurat .rds (or a bare sparse count matrix .rds) to h5ad via SeuratDisk.
# Usage: Rscript rds_to_h5ad.R INPUT.rds OUTPUT.h5ad
# Prints `DR_INFO<TAB>key<TAB>value` lines the Python side reads.
# Exit status: 0 ok, 3 R packages missing, 4 object is not a Seurat object or matrix.
args <- commandArgs(trailingOnly = TRUE)
input <- args[1]
output <- args[2]
info <- function(k, v) cat("DR_INFO\t", k, "\t", paste(v, collapse = ","), "\n", sep = "")

need <- c("Seurat", "SeuratObject", "SeuratDisk")
missing <- need[!vapply(need, requireNamespace, logical(1), quietly = TRUE)]
if (length(missing) > 0) {
  info("missing_packages", missing)
  quit(status = 3)
}
suppressMessages({
  library(Seurat)
  library(SeuratDisk)
})

obj <- readRDS(input)
info("class", class(obj))
if (inherits(obj, "Matrix") || is.matrix(obj)) {
  obj <- CreateSeuratObject(counts = obj)
}
if (!inherits(obj, "Seurat")) {
  info("unsupported_class", class(obj))
  quit(status = 4)
}

obj <- UpdateSeuratObject(obj)
info("assays", Assays(obj))
if (length(Images(obj)) > 0) {
  info("images", Images(obj))
  info("note", "object has spatial images (Visium-like); it may not be single-cell resolution")
}
if ("RNA" %in% Assays(obj)) {
  DefaultAssay(obj) <- "RNA"
}
assay <- DefaultAssay(obj)
info("default_assay", assay)

# factors -> character so the h5ad stores plain strings
obj@meta.data[] <- lapply(obj@meta.data, function(x) if (is.factor(x)) as.character(x) else x)

# Seurat v5 Assay5 -> v3/v4 Assay: SeuratDisk cannot write Assay5
tryCatch(
  {
    if (inherits(obj[[assay]], "Assay5")) {
      obj[[assay]] <- as(obj[[assay]], "Assay")
    }
  },
  error = function(e) info("note", paste("could not downgrade Assay5:", conditionMessage(e)))
)

reducs <- intersect(names(obj@reductions), c("umap", "pca"))
obj <- tryCatch(
  DietSeurat(obj, assays = assay, layers = c("counts", "data"), dimreducs = reducs, graphs = NULL),
  error = function(e) {
    DietSeurat(obj, assays = assay, counts = TRUE, data = TRUE, scale.data = FALSE,
               dimreducs = reducs, graphs = NULL)
  }
)

h5s <- sub("\\.h5ad$", ".h5seurat", output)
SaveH5Seurat(obj, filename = h5s, overwrite = TRUE)
Convert(h5s, dest = "h5ad", overwrite = TRUE)
unlink(h5s)
info("n_cells", ncol(obj))
info("n_genes", nrow(obj))
