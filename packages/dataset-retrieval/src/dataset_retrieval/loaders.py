"""Load expression data in the usual shapes into one AnnData and write an h5ad.

Deterministic only: it reads what is there and reports what it did (orientation chosen,
genes dropped, cells without metadata). It does not normalise, filter or subsample.

Supported: h5ad, 10x mtx bundles (directory or the three files), 10x .h5 (CellRanger v2
and v3), loom, dense csv/tsv tables, and Seurat .rds through the shipped R script.
`.mat` and Allen-style HDF5 are reported as `unsupported_format`.
"""

from __future__ import annotations

import csv
import gzip
import re
import shutil
import subprocess
import tempfile
import warnings
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

import anndata as ad
import h5py
import numpy as np
import pandas as pd
import scipy.io
import scipy.sparse as sp

from .common import (
    EXIT_BAD_INPUT,
    EXIT_R,
    EXIT_UNSUPPORTED,
    Blocker,
)

FORMATS = ("auto", "h5ad", "mtx", "10x_h5", "loom", "csv", "tsv", "rds")
GENES_IN = ("rows", "cols", "auto")

_ENSEMBL = re.compile(r"^ENS[A-Z]{0,6}[GTP]\d{6,}(\.\d+)?$")
_BARCODE = re.compile(r"^[ACGTN]{10,}([-_.]\d+)?$|[ACGT]{12,}(-\d+)?$")
_CELLISH = re.compile(
    r"^(cell|sample|nucle[iu]s|nuc|neuron|barcode|well)[-_. ]?\d+|^GSM\d+", re.I
)
_SYMBOLISH = re.compile(r"^[A-Za-z][A-Za-z0-9\-._@]{0,24}$")


@dataclass
class Loaded:
    """One input after reading, before merging."""

    adata: ad.AnnData
    fmt: str
    source: str
    sample: str | None = None
    notes: list[str] = field(default_factory=list)


# --- format detection ----------------------------------------------------------------


def _opener(path: Path):
    return gzip.open if path.suffix == ".gz" else open


def _bare_suffix(path: Path) -> str:
    name = path.name.lower()
    if name.endswith(".gz"):
        name = name[:-3]
    return Path(name).suffix


def sniff_h5(path: Path) -> str:
    """'10x_h5', 'h5ad' or 'hdf5' (anything else, e.g. Allen-style) for an HDF5 file."""
    try:
        with h5py.File(path, "r") as f:
            keys = set(f.keys())
            if "matrix" in keys and {"barcodes", "data", "indices", "indptr"} <= set(
                f["matrix"].keys()
            ):
                return "10x_h5"
            if {"X", "obs", "var"} <= keys or ({"obs", "var"} <= keys and "raw" in keys):
                return "h5ad"
            for k in keys:
                g = f[k]
                if isinstance(g, h5py.Group) and {
                    "barcodes",
                    "indptr",
                    "indices",
                    "data",
                } <= set(g.keys()):
                    return "10x_h5"
            return "hdf5"
    except OSError as exc:
        raise Blocker(
            "unreadable_input",
            f"cannot open {path} as HDF5: {exc}",
            EXIT_BAD_INPUT,
            path=str(path),
        ) from exc


def detect_format(path: Path) -> str:
    """Format of one input path: h5ad mtx 10x_h5 loom csv tsv rds, or a blocker."""
    if path.is_dir():
        if list(path.glob("*matrix.mtx*")):
            return "mtx"
        raise Blocker(
            "unreadable_input",
            f"{path} is a directory with no *matrix.mtx[.gz]",
            EXIT_BAD_INPUT,
            path=str(path),
        )
    suf = _bare_suffix(path)
    if suf == ".h5ad":
        return "h5ad"
    if suf in (".h5", ".hdf5", ".hdf"):
        kind = sniff_h5(path)
        if kind == "hdf5":
            raise Blocker(
                "unsupported_format",
                f"{path.name} is HDF5 but neither 10x nor h5ad (Allen-style or custom layout)",
                EXIT_UNSUPPORTED,
                detected="hdf5",
                path=str(path),
            )
        return kind
    if suf == ".mtx":
        return "mtx"
    if suf == ".loom":
        return "loom"
    if suf == ".mat":
        raise Blocker(
            "unsupported_format",
            f"{path.name} is a MATLAB .mat file; convert it to csv/mtx/h5ad first",
            EXIT_UNSUPPORTED,
            detected="mat",
            path=str(path),
        )
    if suf in (".rds", ".rdata", ".robj"):
        return "rds"
    if suf == ".csv":
        return "csv"
    if suf in (".tsv", ".txt", ".tab"):
        return "tsv"
    raise Blocker(
        "unsupported_format",
        f"cannot tell the format of {path.name}",
        EXIT_UNSUPPORTED,
        detected=suf or "unknown",
        path=str(path),
    )


# --- small helpers -------------------------------------------------------------------


def _csr(mat: Any) -> sp.csr_matrix:
    m = sp.csr_matrix(mat)
    if np.issubdtype(m.dtype, np.integer):
        if m.nnz == 0 or int(np.abs(m.data).max()) < 2**31:
            m = m.astype(np.int32)
    elif m.dtype != np.float32:
        m = m.astype(np.float32)
    return m


def _unique_names(adata: ad.AnnData) -> int:
    """Make var_names unique; return how many were duplicates."""
    dup = int(adata.var_names.duplicated().sum())
    if dup:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            adata.var_names_make_unique()
    return dup


def _read_labels(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, sep="\t", header=None, dtype=str, compression="infer").fillna("")


def _features_frame(feat: pd.DataFrame) -> tuple[pd.Index, pd.DataFrame]:
    """var_names and var from a genes.tsv (1-2 col) or features.tsv (3 col)."""
    ncol = feat.shape[1]
    if ncol == 1:
        return pd.Index(feat[0].values), pd.DataFrame(index=pd.Index(feat[0].values))
    names = pd.Index(feat[1].where(feat[1] != "", feat[0]).values)
    var = pd.DataFrame({"gene_ids": feat[0].values}, index=names)
    if ncol >= 3:
        var["feature_types"] = feat[2].values
    return names, var


# --- mtx -------------------------------------------------------------------------------


@dataclass
class MtxBundle:
    matrix: Path
    barcodes: Path
    features: Path
    prefix: str


def _sibling(directory: Path, prefix: str, stems: tuple[str, ...]) -> Path | None:
    for stem in stems:
        for ext in (".tsv.gz", ".tsv", ".txt.gz", ".txt", ".csv.gz", ".csv"):
            p = directory / f"{prefix}{stem}{ext}"
            if p.exists():
                return p
    return None


def find_mtx_bundles(paths: list[Path]) -> list[MtxBundle]:
    """Group matrix + barcodes + features/genes files by shared prefix and directory."""
    matrices: list[Path] = []
    for p in paths:
        if p.is_dir():
            matrices.extend(sorted(p.glob("*matrix.mtx*")))
        elif re.search(r"matrix\.mtx(\.gz)?$", p.name, re.I) or _bare_suffix(p) == ".mtx":
            matrices.append(p)
    bundles = []
    seen: set[Path] = set()
    for m in matrices:
        if m in seen:
            continue
        seen.add(m)
        mm = re.match(r"^(.*?)matrix\.mtx(\.gz)?$", m.name, re.I)
        prefix = mm.group(1) if mm else m.stem + "_"
        bc = _sibling(m.parent, prefix, ("barcodes", "cells"))
        ft = _sibling(m.parent, prefix, ("features", "genes"))
        if bc is None or ft is None:
            missing = [n for n, v in (("barcodes", bc), ("features/genes", ft)) if v is None]
            raise Blocker(
                "unreadable_input",
                f"{m.name}: no {' or '.join(missing)} file with prefix {prefix!r} beside it",
                EXIT_BAD_INPUT,
                path=str(m),
            )
        bundles.append(MtxBundle(m, bc, ft, prefix))
    return bundles


def read_mtx_bundle(b: MtxBundle, genes_in: str = "auto") -> Loaded:
    notes: list[str] = []
    barcodes = _read_labels(b.barcodes)[0]
    feat = _read_labels(b.features)
    names, var = _features_frame(feat)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        mat = scipy.io.mmread(str(b.matrix))
    mat = sp.csr_matrix(mat)
    nb, nf = len(barcodes), len(names)
    if mat.shape == (nf, nb) and genes_in != "cols":
        mat = mat.T
    elif mat.shape == (nb, nf) and genes_in != "rows":
        pass
    elif mat.shape == (nf, nb) or mat.shape == (nb, nf):
        # --genes-in contradicts the shapes; the label counts win
        mat = mat.T if mat.shape == (nf, nb) else mat
        notes.append("--genes-in disagreed with the label counts; used the label counts")
    else:
        raise Blocker(
            "shape_mismatch",
            f"{b.matrix.name} is {mat.shape} but there are {nf} features and {nb} barcodes",
            EXIT_BAD_INPUT,
            matrix_shape=list(mat.shape),
            n_features=nf,
            n_barcodes=nb,
        )
    obs = pd.DataFrame(index=pd.Index(barcodes.values))
    a = ad.AnnData(X=_csr(mat), obs=obs, var=var)
    dup = _unique_names(a)
    if dup:
        notes.append(f"{dup} duplicate gene names made unique")
    return Loaded(a, "mtx", str(b.matrix), notes=notes)


# --- 10x h5 ----------------------------------------------------------------------------


def _decode(arr: np.ndarray) -> list[str]:
    return [v.decode() if isinstance(v, bytes) else str(v) for v in arr]


def read_10x_h5(path: Path) -> Loaded:
    notes: list[str] = []
    with h5py.File(path, "r") as f:
        if "matrix" in f:
            g = f["matrix"]
            layout = "v3"
        else:
            genomes = [
                k
                for k in f.keys()
                if isinstance(f[k], h5py.Group) and {"barcodes", "indptr"} <= set(f[k].keys())
            ]
            if not genomes:
                raise Blocker("unreadable_input", f"{path.name} has no 10x matrix group")
            g = f[genomes[0]]
            layout = "v2"
            if len(genomes) > 1:
                notes.append(f"{len(genomes)} genomes in the file; read only {genomes[0]}")
        shape = tuple(int(v) for v in g["shape"][:2])  # genes x cells
        csc = sp.csc_matrix((g["data"][:], g["indices"][:], g["indptr"][:]), shape=shape)
        barcodes = _decode(g["barcodes"][:])
        if layout == "v3":
            ft = g["features"]
            ids = _decode(ft["id"][:])
            gene_names = _decode(ft["name"][:]) if "name" in ft else ids
            ftypes = _decode(ft["feature_type"][:]) if "feature_type" in ft else None
        else:
            ids = _decode(g["genes"][:])
            gene_names = _decode(g["gene_names"][:]) if "gene_names" in g else ids
            ftypes = None
    var = pd.DataFrame({"gene_ids": ids}, index=pd.Index(gene_names))
    if ftypes is not None:
        var["feature_types"] = ftypes
    a = ad.AnnData(X=_csr(csc.T), obs=pd.DataFrame(index=pd.Index(barcodes)), var=var)
    dup = _unique_names(a)
    if dup:
        notes.append(f"{dup} duplicate gene names made unique")
    notes.append(f"CellRanger {layout} layout")
    return Loaded(a, "10x_h5", str(path), notes=notes)


# --- loom ------------------------------------------------------------------------------


_LOOM_CELL_KEYS = ("CellID", "obs_names", "Cell", "cell_id", "Barcode", "barcode", "cells")
_LOOM_GENE_KEYS = ("Gene", "var_names", "Gene_name", "gene_names", "Symbol", "Accession")


def _loom_attrs(group: h5py.Group, n: int) -> pd.DataFrame:
    cols = {}
    for k in group.keys():
        ds = group[k]
        if isinstance(ds, h5py.Dataset) and ds.ndim == 1 and ds.shape[0] == n:
            v = ds[:]
            cols[k] = _decode(v) if v.dtype.kind in "SO" else v
    return pd.DataFrame(cols)


def read_loom(path: Path) -> Loaded:
    """Loom is HDF5 with /matrix as genes x cells; read here without the loompy package."""
    notes: list[str] = []
    try:
        f = h5py.File(path, "r")
    except OSError as exc:
        raise Blocker(
            "unreadable_input", f"cannot open {path.name} as HDF5: {exc}", EXIT_BAD_INPUT
        ) from exc
    with f:
        if not {"matrix", "row_attrs", "col_attrs"} <= set(f.keys()):
            raise Blocker(
                "unreadable_input",
                f"{path.name} lacks matrix/row_attrs/col_attrs; not a loom file",
                EXIT_BAD_INPUT,
                path=str(path),
            )
        mat = f["matrix"]
        n_genes, n_cells = (int(v) for v in mat.shape)
        blocks = []
        for start in range(0, n_genes, 2000):
            blocks.append(sp.csr_matrix(mat[start : start + 2000, :]))
        gxc = sp.vstack(blocks).tocsr()
        obs = _loom_attrs(f["col_attrs"], n_cells)
        var = _loom_attrs(f["row_attrs"], n_genes)
    cell_key = next((k for k in _LOOM_CELL_KEYS if k in obs.columns), None)
    gene_key = next((k for k in _LOOM_GENE_KEYS if k in var.columns), None)
    obs.index = pd.Index(
        obs[cell_key].astype(str) if cell_key else [str(i) for i in range(n_cells)]
    )
    var.index = pd.Index(
        var[gene_key].astype(str) if gene_key else [str(i) for i in range(n_genes)]
    )
    if cell_key is None:
        notes.append("no CellID-like attribute; cells are numbered")
    if gene_key is None:
        notes.append("no Gene-like attribute; genes are numbered")
    a = ad.AnnData(
        X=_csr(gxc.T),
        obs=obs.drop(columns=[cell_key] if cell_key else []),
        var=var.drop(columns=[gene_key] if gene_key else []),
    )
    dup = _unique_names(a)
    if dup:
        notes.append(f"{dup} duplicate gene names made unique")
    return Loaded(a, "loom", str(path), notes=notes)


# --- dense tables ------------------------------------------------------------------------

_NA = {"", "NA", "NaN", "nan", "N/A", "null", "NULL"}


def _sniff_delim(path: Path, fmt: str) -> str:
    if fmt == "csv":
        return ","
    if fmt == "tsv" and _bare_suffix(path) == ".tsv":
        return "\t"
    with _opener(path)(path, "rt") as fh:  # type: ignore[operator]
        head = fh.readline()
    counts = {d: head.count(d) for d in ("\t", ",", ";", " ")}
    best = max(counts, key=lambda k: counts[k])
    if counts[best] == 0:
        raise Blocker(
            "unreadable_input", f"{path.name}: no delimiter found in the header", EXIT_BAD_INPUT
        )
    return best


def _label_scores(labels: list[str]) -> dict[str, float]:
    n = max(len(labels), 1)
    ens = sum(bool(_ENSEMBL.match(x)) for x in labels) / n
    bar = sum(bool(_BARCODE.search(x)) or bool(_CELLISH.match(x)) for x in labels) / n
    sym = sum(bool(_SYMBOLISH.match(x)) for x in labels) / n
    return {"ensembl": ens, "cell": bar, "symbol": sym}


def decide_orientation(
    row_labels: list[str], col_labels: list[str], n_rows_total: int | None = None
) -> tuple[str, str]:
    """Which axis of a dense table holds genes. Returns ('rows'|'cols', basis).

    `auto` rule, first match wins, judged on a sample of each axis's labels:
      1. one axis is mostly (>=80%) Ensembl ids -> that axis is genes
      2. one axis is mostly (>=50%) barcode- or cell-id-like -> the other is genes
      3. otherwise the longer axis is genes (a usual atlas has more genes than cells in a
         bulk-like or smart-seq table, and rows > columns is the common gene-by-cell dump)
    Override with --genes-in when the guess is wrong.
    """
    r, c = _label_scores(row_labels), _label_scores(col_labels)
    if r["ensembl"] >= 0.8 and c["ensembl"] < 0.8:
        return "rows", "row labels are Ensembl ids"
    if c["ensembl"] >= 0.8 and r["ensembl"] < 0.8:
        return "cols", "column labels are Ensembl ids"
    if c["cell"] >= 0.5 and r["cell"] < 0.5:
        return "rows", "column labels look like cell barcodes or ids"
    if r["cell"] >= 0.5 and c["cell"] < 0.5:
        return "cols", "row labels look like cell barcodes or ids"
    n_rows = n_rows_total if n_rows_total is not None else len(row_labels)
    if n_rows >= len(col_labels):
        return "rows", "fallback: more rows than columns"
    return "cols", "fallback: more columns than rows"


def _split(line: str, delim: str) -> list[str]:
    if delim == ",":
        return next(csv.reader([line]))
    parts = line.rstrip("\r\n").split(delim)
    return [p.strip('"') for p in parts]


def _to_float(vals: list[str]) -> tuple[np.ndarray, int]:
    try:
        return np.asarray(vals, dtype=np.float64), 0
    except ValueError:
        out = np.zeros(len(vals), dtype=np.float64)
        bad = 0
        for i, v in enumerate(vals):
            v = v.strip('"')
            if v in _NA:
                bad += 1
                continue
            out[i] = float(v)
        return out, bad


def read_dense_table(path: Path, fmt: str = "csv", genes_in: str = "auto") -> Loaded:
    delim = _sniff_delim(path, fmt)
    notes: list[str] = []
    with _opener(path)(path, "rt", newline="") as fh:  # type: ignore[operator]
        header = _split(fh.readline(), delim)
        sample_rows = []
        for _ in range(200):
            line = fh.readline()
            if not line:
                break
            sample_rows.append(_split(line, delim))
    if not sample_rows:
        raise Blocker(
            "unreadable_input", f"{path.name} has a header but no rows", EXIT_BAD_INPUT
        )
    width = len(sample_rows[0])
    lacks_corner = width == len(header) + 1  # R write.table: header omits the corner cell
    col_labels = header if lacks_corner else header[1:]
    first_labels = [r[0] for r in sample_rows]
    if genes_in == "auto":
        total_rows = _count_rows(path)
        genes_in_axis, basis = decide_orientation(first_labels, col_labels, total_rows)
        notes.append(f"genes in {genes_in_axis} ({basis})")
    else:
        genes_in_axis = genes_in
        notes.append(f"genes in {genes_in_axis} (--genes-in)")

    if genes_in_axis == "rows":
        a, bad, annot = _stream_genes_in_rows(path, delim, col_labels, lacks_corner)
        if annot:
            notes.append(f"non-numeric rows became obs columns: {annot}")
    else:
        a, bad = _chunked_genes_in_cols(path, delim, lacks_corner, header)
    if bad:
        notes.append(f"{bad} empty or NA cells read as 0")
    dup = _unique_names(a)
    if dup:
        notes.append(f"{dup} duplicate gene names made unique")
    return Loaded(a, "csv" if delim == "," else "tsv", str(path), notes=notes)


def _count_rows(path: Path) -> int:
    with _opener(path)(path, "rt") as fh:  # type: ignore[operator]
        return max(sum(1 for _ in fh) - 1, 0)


def _stream_genes_in_rows(
    path: Path, delim: str, cells: list[str], lacks_corner: bool
) -> tuple[ad.AnnData, int, list[str]]:
    """Stream rows (= genes) into CSR without ever holding the dense table."""
    n_cells = len(cells)
    genes: list[str] = []
    indptr = [0]
    indices: list[np.ndarray] = []
    data: list[np.ndarray] = []
    nnz = 0
    bad = 0
    all_int = True
    annotations: dict[str, list[str]] = {}
    with _opener(path)(path, "rt", newline="") as fh:  # type: ignore[operator]
        fh.readline()
        for line in fh:
            if not line.strip():
                continue
            parts = _split(line, delim)
            try:
                vals, nb = _to_float(parts[1 : 1 + n_cells])
            except ValueError:
                # a per-cell annotation row (e.g. "CellType") inside the matrix file
                annotations[parts[0]] = (parts[1 : 1 + n_cells] + [""] * n_cells)[:n_cells]
                continue
            genes.append(parts[0])
            bad += nb
            if len(vals) < n_cells:
                vals = np.pad(vals, (0, n_cells - len(vals)))
            nz = np.flatnonzero(vals)
            v = vals[nz]
            if all_int and v.size and not np.array_equal(v, np.round(v)):
                all_int = False
            indices.append(nz.astype(np.int32))
            data.append(v)
            nnz += nz.size
            indptr.append(nnz)
    if not genes:
        raise Blocker(
            "unreadable_input",
            f"{path.name}: no numeric rows found; is the table delimited as expected?",
            EXIT_BAD_INPUT,
        )
    flat_i = np.concatenate(indices) if indices else np.empty(0, np.int32)
    flat_d = np.concatenate(data) if data else np.empty(0)
    gxc = sp.csr_matrix(
        (flat_d.astype(np.int32 if all_int else np.float32), flat_i, np.asarray(indptr)),
        shape=(len(genes), n_cells),
    )
    a = ad.AnnData(
        X=gxc.T.tocsr(),
        obs=pd.DataFrame(index=pd.Index(cells)),
        var=pd.DataFrame(index=pd.Index(genes)),
    )
    for label, vals in annotations.items():
        a.obs[label] = vals
    return a, bad, list(annotations)


def _chunked_genes_in_cols(
    path: Path, delim: str, lacks_corner: bool, header: list[str]
) -> tuple[ad.AnnData, int]:
    """Rows are cells. Read in chunks; non-numeric columns become obs columns."""
    blocks: list[sp.csr_matrix] = []
    obs_parts: list[pd.DataFrame] = []
    index_parts: list[pd.Index] = []
    gene_cols: list[str] | None = None
    other_cols: list[str] = []
    all_int = True
    names = ["__cell__", *header] if lacks_corner else ["__cell__", *header[1:]]
    reader = pd.read_csv(
        path,
        sep=delim,
        header=0,
        names=names,
        index_col=0,
        chunksize=2000,
        compression="infer",
        low_memory=False,
    )
    for chunk in reader:
        if gene_cols is None:
            num = chunk.select_dtypes(include="number").columns
            gene_cols = [c for c in chunk.columns if c in set(num)]
            other_cols = [c for c in chunk.columns if c not in set(gene_cols)]
        vals = chunk[gene_cols].to_numpy(dtype=np.float64, na_value=0.0)
        vals = np.nan_to_num(vals)
        if all_int and not np.array_equal(vals, np.round(vals)):
            all_int = False
        blocks.append(sp.csr_matrix(vals))
        index_parts.append(chunk.index.astype(str))
        if other_cols:
            obs_parts.append(chunk[other_cols])
    if gene_cols is None:
        raise Blocker("unreadable_input", f"{path.name} has no rows", EXIT_BAD_INPUT)
    X = sp.vstack(blocks).tocsr().astype(np.int32 if all_int else np.float32)
    index = index_parts[0].append(index_parts[1:]) if len(index_parts) > 1 else index_parts[0]
    obs = pd.concat(obs_parts) if obs_parts else pd.DataFrame(index=index)
    obs.index = index
    a = ad.AnnData(X=X, obs=obs, var=pd.DataFrame(index=pd.Index(gene_cols)))
    return a, 0


# --- rds -----------------------------------------------------------------------------------


def read_rds(path: Path) -> Loaded:
    rscript = shutil.which("Rscript")
    if rscript is None:
        raise Blocker(
            "r_unavailable",
            "Rscript is not on PATH; install R, or convert the .rds to h5ad/mtx elsewhere",
            EXIT_R,
            path=str(path),
        )
    script = resources.files("dataset_retrieval").joinpath("r/rds_to_h5ad.R")
    with tempfile.TemporaryDirectory(prefix="dr_rds_") as tmp:
        out = Path(tmp) / "converted.h5ad"
        with resources.as_file(script) as script_path:
            proc = subprocess.run(
                [rscript, "--vanilla", str(script_path), str(path), str(out)],
                capture_output=True,
                text=True,
            )
        info: dict[str, str] = {}
        for line in proc.stdout.splitlines():
            if line.startswith("DR_INFO\t"):
                _, k, v = [*line.split("\t", 2), ""][:3]
                info.setdefault(k, v.strip())
        if proc.returncode == 3:
            raise Blocker(
                "r_packages_missing",
                "R packages missing: " + info.get("missing_packages", "Seurat, SeuratDisk"),
                EXIT_R,
                missing=info.get("missing_packages", "").split(","),
            )
        if proc.returncode == 4:
            raise Blocker(
                "unsupported_format",
                f"the .rds holds an R object of class {info.get('unsupported_class', '?')}, "
                "not a Seurat object or count matrix",
                EXIT_UNSUPPORTED,
                detected=info.get("unsupported_class"),
            )
        if proc.returncode != 0 or not out.exists():
            raise Blocker(
                "r_failed",
                "R conversion failed",
                EXIT_R,
                stderr_tail=proc.stderr.strip().splitlines()[-8:],
            )
        a = ad.read_h5ad(out)
    notes = [f"R object class {info.get('class', '?')}; assays {info.get('assays', '?')}"]
    if "default_assay" in info:
        notes.append(f"default assay {info['default_assay']}")
    if "images" in info:
        notes.append(f"spatial images present ({info['images']}); may not be single-cell")
    if "note" in info:
        notes.append(info["note"])
    return Loaded(a, "rds", str(path), notes=notes)


# --- one input -----------------------------------------------------------------------------


def read_one(path: Path, fmt: str, genes_in: str) -> Loaded:
    if fmt == "h5ad":
        a = ad.read_h5ad(path)
        notes = []
        dup = _unique_names(a)
        if dup:
            notes.append(f"{dup} duplicate gene names made unique")
        return Loaded(a, "h5ad", str(path), notes=notes)
    if fmt == "10x_h5":
        return read_10x_h5(path)
    if fmt == "loom":
        return read_loom(path)
    if fmt in ("csv", "tsv"):
        return read_dense_table(path, fmt, genes_in)
    if fmt == "rds":
        return read_rds(path)
    raise Blocker("unsupported_format", f"no reader for {fmt}", EXIT_UNSUPPORTED, detected=fmt)


def _sample_from_prefix(prefix: str) -> str:
    return prefix.rstrip("_.-") or ""


def _gsm_or_prefix(prefixes: list[str]) -> list[str]:
    gsm = [m.group(1) if (m := re.match(r"^(GSM\d+)", p)) else None for p in prefixes]
    if all(gsm) and len(set(gsm)) == len(gsm):
        return [g for g in gsm if g]
    return [_sample_from_prefix(p) for p in prefixes]


def read_inputs(
    paths: list[Path],
    fmt: str = "auto",
    genes_in: str = "auto",
    sample_names: list[str] | None = None,
) -> tuple[list[Loaded], str]:
    """Read every input. Several mtx bundles in a directory count as several inputs."""
    if fmt == "auto":
        kinds = {detect_format(p) for p in paths}
        if len(kinds) != 1:
            # mtx matrix + barcodes + features given as three files are one bundle
            mtxish = [
                p
                for p in paths
                if re.search(r"(matrix\.mtx|barcodes|features|genes)", p.name, re.I)
            ]
            if len(mtxish) == len(paths):
                kinds = {"mtx"}
            else:
                raise Blocker(
                    "mixed_formats",
                    f"inputs have different formats: {sorted(kinds)}; load them separately",
                    EXIT_BAD_INPUT,
                )
        fmt = kinds.pop()
    loaded: list[Loaded] = []
    if fmt == "mtx":
        bundles = find_mtx_bundles(paths)
        if not bundles:
            raise Blocker("unreadable_input", "no *matrix.mtx[.gz] found in the inputs")
        prefixes = [b.prefix for b in bundles]
        samples = _gsm_or_prefix(prefixes) if len(bundles) > 1 else [None]
        for b, s in zip(bundles, samples, strict=True):
            item = read_mtx_bundle(b, genes_in)
            item.sample = s or None
            loaded.append(item)
    else:
        for p in paths:
            if fmt == "h5ad" and p.suffix == ".h5" and sniff_h5(p) == "10x_h5":
                loaded.append(read_one(p, "10x_h5", genes_in))
            else:
                loaded.append(read_one(p, fmt, genes_in))
    if sample_names:
        if len(sample_names) != len(loaded):
            raise Blocker(
                "sample_names_mismatch",
                f"{len(sample_names)} --sample-names for {len(loaded)} inputs",
                EXIT_BAD_INPUT,
                n_inputs=len(loaded),
            )
        for item, s in zip(loaded, sample_names, strict=True):
            item.sample = s
    elif len(loaded) > 1:
        for i, item in enumerate(loaded):
            if not item.sample:
                item.sample = _sample_from_prefix(Path(item.source).stem) or f"sample{i + 1}"
        names = [i.sample for i in loaded]
        if len(set(names)) != len(names):
            for i, item in enumerate(loaded):
                item.sample = f"{item.sample}_{i + 1}"
    return loaded, fmt


# --- combining ---------------------------------------------------------------------------


def merge_samples(items: list[Loaded]) -> tuple[ad.AnnData, dict[str, Any], list[str]]:
    """Concatenate along cells; barcodes prefixed by sample; genes by intersection."""
    notes: list[str] = []
    if len(items) == 1:
        a = items[0].adata
        if items[0].sample:
            a.obs["sample"] = items[0].sample
        return a, {"genes_dropped": {}}, notes
    gene_sets = [set(i.adata.var_names) for i in items]
    common = set.intersection(*gene_sets)
    if not common:
        raise Blocker(
            "no_common_genes",
            "the inputs share no gene names; check whether some use Ensembl ids and some symbols",
            EXIT_BAD_INPUT,
        )
    first = items[0].adata
    order = [g for g in first.var_names if g in common]
    dropped: dict[str, int] = {}
    parts = []
    var_cols = first.var.loc[order]
    for it in items:
        a = it.adata[:, order].copy()
        dropped[it.sample or it.source] = int(len(it.adata.var_names) - len(order))
        a.obs_names = [f"{it.sample}_{b}" for b in a.obs_names]
        a.obs["sample"] = it.sample
        parts.append(a)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        merged = ad.concat(parts, join="inner", merge=None)
    merged.var = var_cols.loc[merged.var_names]
    merged.X = _csr(merged.X)
    if any(dropped.values()):
        notes.append(f"genes kept: {len(order)} (intersection); dropped per input: {dropped}")
    return merged, {"genes_dropped": dropped}, notes


def sum_matrices(items: list[Loaded]) -> tuple[ad.AnnData, dict[str, Any], list[str]]:
    """Add matrices that describe the same cells and genes (e.g. exon + intron counts)."""
    if len(items) < 2:
        raise Blocker("sum_needs_two", "--sum needs at least two inputs", EXIT_BAD_INPUT)
    notes: list[str] = []
    cells = set(items[0].adata.obs_names)
    genes = set(items[0].adata.var_names)
    for it in items[1:]:
        cells &= set(it.adata.obs_names)
        genes &= set(it.adata.var_names)
    if not cells or not genes:
        raise Blocker(
            "no_overlap",
            "the inputs share no cell barcodes or no gene names, so there is nothing to add",
            EXIT_BAD_INPUT,
            shared_cells=len(cells),
            shared_genes=len(genes),
        )
    first = items[0].adata
    cell_order = [c for c in first.obs_names if c in cells]
    gene_order = [g for g in first.var_names if g in genes]
    total = None
    dropped = {}
    for it in items:
        sub = it.adata[cell_order, gene_order]
        X = sp.csr_matrix(sub.X)
        total = X if total is None else total + X
        dropped[it.sample or it.source] = {
            "cells": it.adata.n_obs - len(cell_order),
            "genes": it.adata.n_vars - len(gene_order),
        }
    merged = ad.AnnData(
        X=_csr(total),
        obs=first.obs.loc[cell_order].copy(),
        var=first.var.loc[gene_order].copy(),
    )
    notes.append(
        f"summed {len(items)} matrices over {len(cell_order)} cells x {len(gene_order)} genes "
        f"(dropped per input: {dropped})"
    )
    return merged, {"genes_dropped": dropped}, notes


def read_table_any(path: Path, key: str | None) -> pd.DataFrame:
    delim = _sniff_delim(path, "tsv" if _bare_suffix(path) != ".csv" else "csv")
    df = pd.read_csv(path, sep=delim, compression="infer", dtype=None, low_memory=False)
    if key:
        if key not in df.columns:
            raise Blocker(
                "metadata_key_missing",
                f"column {key!r} not in {path.name}",
                EXIT_BAD_INPUT,
                columns=list(map(str, df.columns))[:50],
            )
        df = df.set_index(key)
    else:
        df = df.set_index(df.columns[0])
    df.index = df.index.astype(str)
    return df


def join_metadata(
    adata: ad.AnnData, table_path: Path, key: str | None = None
) -> tuple[dict[str, Any], list[str]]:
    """Left-join a per-cell table onto obs. Returns a match report."""
    meta = read_table_any(table_path, key)
    meta = meta[~meta.index.duplicated(keep="first")]
    matched = adata.obs_names.isin(meta.index)
    n_match = int(matched.sum())
    notes: list[str] = []
    joined = meta.reindex(adata.obs_names)
    for col in list(joined.columns):
        new = f"{col}_metadata" if col in adata.obs.columns else col
        s = joined[col]
        if s.dtype == object:
            non_na = s.dropna()
            if len(non_na) and not all(isinstance(v, str) for v in non_na):
                s = s.map(lambda v: v if pd.isna(v) else str(v))
        adata.obs[new] = s.to_numpy()
    if n_match == 0:
        notes.append(
            "no metadata rows matched obs_names; check --metadata-key and barcode formatting "
            f"(obs example {adata.obs_names[0]!r}, table example {meta.index[0]!r})"
        )
    report = {
        "table": str(table_path),
        "key": key or "index",
        "cells_matched": n_match,
        "cells_unmatched": int(adata.n_obs - n_match),
        "table_rows_unused": int((~meta.index.isin(adata.obs_names)).sum()),
        "columns_added": [str(c) for c in joined.columns],
    }
    return report, notes


# --- entry point ------------------------------------------------------------------------


def load(
    paths: list[Path | str],
    out: Path | str,
    fmt: str = "auto",
    genes_in: str = "auto",
    metadata: Path | str | None = None,
    metadata_key: str | None = None,
    sum_inputs: bool = False,
    sample_names: list[str] | None = None,
) -> dict[str, Any]:
    ps = [Path(p) for p in paths]
    if not ps:
        raise Blocker("no_inputs", "give at least one input path", EXIT_BAD_INPUT)
    for p in ps:
        if not p.exists():
            raise Blocker(
                "unreadable_input", f"{p} does not exist", EXIT_BAD_INPUT, path=str(p)
            )
    try:
        items, resolved = read_inputs(ps, fmt, genes_in, None if sum_inputs else sample_names)
    except (ValueError, KeyError, OSError, pd.errors.ParserError) as exc:
        raise Blocker(
            "unreadable_input",
            f"could not read the inputs: {exc.__class__.__name__}: {exc}",
            EXIT_BAD_INPUT,
        ) from exc
    notes = [n for it in items for n in it.notes]
    if sum_inputs:
        adata, extra, more = sum_matrices(items)
    else:
        adata, extra, more = merge_samples(items)
    notes += more
    adata.obs_names = adata.obs_names.astype(str)
    adata.obs_names_make_unique()
    meta_report = None
    if metadata:
        meta_report, more = join_metadata(adata, Path(metadata), metadata_key)
        notes += more
    out_path = Path(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        adata.write_h5ad(out_path, compression="gzip")
    return {
        "out": str(out_path),
        "n_cells": int(adata.n_obs),
        "n_genes": int(adata.n_vars),
        "format": resolved,
        "inputs": [
            {
                "path": it.source,
                "format": it.fmt,
                "sample": it.sample,
                "n_cells": it.adata.n_obs,
            }
            for it in items
        ],
        "mode": "sum" if sum_inputs else ("merge" if len(items) > 1 else "single"),
        "genes_dropped": extra.get("genes_dropped", {}),
        "metadata_join": meta_report,
        "notes": notes,
    }
