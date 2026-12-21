"""Intermediate images of report 4's domain call for one type, for figure 1 of domain-calling.md.

    packages/cell-positions/.venv/bin/python analyses/thalamus-colocation/domain-calling/dump_steps.py ["2614 AD"]

Repeats r4_discrete.py's steps for the section holding most of the type's
cells and writes results/domain_steps.npz: the share surface, tissue mask,
domain before and after the patch filter, and signed distance from its edge.
"""

import sys
from pathlib import Path

import numpy as np
from scipy import ndimage

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import load
from r4_discrete import DOMAIN_FRAC, GRID_UM, MIN_SECTION_CELLS, Section, patch_min

A = Path(__file__).resolve().parent.parent
PREFIX = sys.argv[1] if len(sys.argv) > 1 else "2614 AD"
OUT = A / "results" / "domain_steps.npz"


def main() -> int:
    ds = load("yao2023-wmb-merfish", "cluster")
    t = next(t for t in np.unique(ds.types.astype(str)) if ds.name(t).startswith(PREFIX))
    is_t = ds.types.astype(str) == t
    secs, counts = np.unique(ds.section[is_t], return_counts=True)
    keep = counts >= MIN_SECTION_CELLS
    pmin = patch_min(counts[keep])
    at_cells, built = [], {}
    for s in secs[keep]:
        m = np.flatnonzero(ds.section == s)
        S = Section(ds.native_um[m])
        tt = is_t[m]
        share = np.where(S.tissue, S.smooth(tt) / np.maximum(S.all, 1e-9), 0.0)
        p = S.pix[tt]
        at_cells.append(share[p[:, 0], p[:, 1]])
        built[s] = (m, S, tt, share)
    ref = float(np.median(np.concatenate(at_cells)))
    s = secs[np.argmax(counts)]
    m, S, tt, share = built[s]
    raw = S.tissue & (share >= DOMAIN_FRAC * ref)
    lab, nc = ndimage.label(raw)
    p = S.pix[tt]
    per = np.bincount(lab[p[:, 0], p[:, 1]], minlength=nc + 1)
    kept = np.flatnonzero(per >= pmin)
    kept = kept[kept > 0]
    dom = np.isin(lab, kept)
    inner = ndimage.distance_transform_edt(dom) * GRID_UM
    outer = ndimage.distance_transform_edt(~dom) * GRID_UM
    dist = np.where(dom, -inner, outer)
    xy = ds.native_um[m]
    OUT.parent.mkdir(exist_ok=True)
    np.savez_compressed(OUT, label=ds.name(t), section=str(s), lo=S.lo, grid=GRID_UM, ref=ref, pmin=pmin,
                        share=share.astype(np.float32), tissue=S.tissue, raw=raw, dom=dom,
                        dist=dist.astype(np.float32), type_xy=xy[tt], all_xy=xy[~tt],
                        n_raw=nc, n_kept=len(kept))
    print(ds.name(t), s, "ref", round(ref, 4), "pmin", pmin, "patches", nc, "kept", len(kept))
    return 0


if __name__ == "__main__":
    sys.exit(main())
