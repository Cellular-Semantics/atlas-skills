"""Report 5: discrete domains shifted against their nucleus. Registration, or biology?

    packages/cell-positions/.venv/bin/python analyses/thalamus-colocation/r5_shift.py [--examples]
        [--types ACCESSION ...] [--datasets ID ...]

Report 4 finds each type's domain in each section's own coordinates, where CCF
registration error does not reach. The registration error sits in the other
half of the comparison: which structure each cell is painted with. So in each
section a nucleus also has a shape in native coordinates (the cells painted
with it), and a domain offset from that shape by registration error lines up
with it once moved by that error.

Per type, dataset, section and side (L, R, or M for a domain across the
midline), with cell counts:

- purity(v): of the CCF-registered cells inside the type's domain moved by v,
  the fraction painted with the type's main structure. Cells without CCF are
  left out of both counts, since they can never be painted with it. The shift
  is the shortest v, at most MAX_SHIFT_UM long, whose purity is within
  PURITY_TOL of the best; so a domain already inside is not dragged deeper.
  Where two or more shortest shifts tie, the direction is undetermined and the
  entry is kept for purity and shift size only. It is a ceiling: any domain
  gets purer moved inwards. Whether the move is registration is the next
  question.
- The shift in CCF axes (AP, DV, ML; ML positive lateral on L and R, plain CCF
  ML on M), through a linear fit of the section's native coordinates to its
  cells' CCF coordinates, so sections can be compared. Entries with no fit
  (fewer than 50 registered cells), no side (none of the type's cells in the
  component registered) or a tied direction have no CCF shift, and the moved
  share, moved-section count and direction statistics all use only the
  entries that have one.

One brain is enough to tell the two readings apart. Registration error
differs between sections; biology does not. A type whose domain needs a
small shift in some sections, none in others, or shifts that point different
ways, is offset by registration (``registration_corrected``). One that pokes
out on the same side in most sections is ``systematic_offset``: the type
extends past the boundary, or the CCF boundary is off; positions alone cannot
tell those apart. A verdict on directions needs MIN_MOVED distinct moved
sections: the two sides of one section share its registration, so they do not
count twice. Where several datasets have the type, each one's verdict is
listed beside the others (``others``): datasets registered independently
should not share a registration offset, so a type aligned in one and
corrected in another supports the correction.

A first version also estimated the registration from neighbouring types'
domains. It read about 0 µm in most sections, since in a partitioned nucleus
the other sub-zones line up with it whatever the registration, and was
dropped. Thresholds are this report's own, set by eye and checked against the
two-brain pairs (``r5_validate.py``). Writes results/r5_shift.json.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

import numpy as np
from scipy import ndimage, signal

sys.path.insert(0, str(Path(__file__).parent))
from common import DATASETS, is_neuronal, load, profile, read, write
from r4_discrete import GRID_UM, Section, classify, type_profile

from cell_positions import scoring
from cell_positions.ccf import MIDLINE_ML_UM

LEVEL = "cluster"
MAX_SHIFT_UM = 250.0
PURITY_TOL = 0.02
ALIGNED = 0.75
TAIL_UM = 180.0  # upper quartile of the measured registration tail (datasets/README.md)
STILL_UM = 30.0  # a section shift at or below this counts as none
MIN_MOVED = 3  # sections that need a shift, for a verdict on their directions
CONSISTENT = 0.7  # mean resultant length of the shift directions
MOSTLY = 2 / 3  # share of sections (by cells) that need a shift
R = round(MAX_SHIFT_UM / GRID_UM)
#: Every shift on the (2R+1) x (2R+1) grid, in the order scan() returns them; only those in the disc are tried.
SHIFTS = (np.stack(np.meshgrid(np.arange(-R, R + 1), np.arange(-R, R + 1), indexing="ij"), -1) * GRID_UM).reshape(-1, 2)
MAG = np.hypot(SHIFTS[:, 0], SHIFTS[:, 1])
IN_DISC = MAG <= MAX_SHIFT_UM + 1e-6
#: A domain component is across the midline (M) when each side holds at least this share of its type cells.
MIDLINE_SHARE = 0.25
ZERO = int(np.flatnonzero(MAG == 0)[0])

EXAMPLES = [
    "2586 MH Tac2 Glut_2", "2614 AD Serpinb7 Glut_1", "2616 AV Col27a1 Glut_1", "1604 RT-ZI Gnb3 Gaba_5",
    "1593 RT-ZI Gnb3 Gaba_1", "2650 TH Prkcd Grin2c Glut_2", "2621 PVT-PT Ntrk1 Glut_2", "2615 AV Col27a1 Glut_",
]


def count_image(S: Section, mask: np.ndarray) -> np.ndarray:
    img = np.zeros(S.shape, dtype=np.float32)
    np.add.at(img, (S.pix[mask, 0], S.pix[mask, 1]), 1.0)
    return img


def scan(img: np.ndarray, dom: np.ndarray) -> np.ndarray:
    """Count of img under the domain moved by each of SHIFTS."""
    ys, xs = np.nonzero(dom)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    win = np.pad(img, R)[y0:y1 + 2 * R, x0:x1 + 2 * R]
    return np.rint(signal.correlate(win, dom[y0:y1, x0:x1].astype(float), mode="valid", method="fft")).ravel()


def own_shift(main: np.ndarray, all_: np.ndarray) -> tuple[int, bool, np.ndarray]:
    """The chosen shift's index, whether its direction is tied with another as short, and purity per shift."""
    with np.errstate(invalid="ignore", divide="ignore"):
        pur = np.where(all_ > 0, main / all_, np.nan)
    # Shifts that move the domain off the tissue drop most of its cells: require half.
    ok = IN_DISC & np.isfinite(pur) & (all_ >= 0.5 * all_[ZERO])
    best = np.nanmax(np.where(ok, pur, np.nan))
    cand = np.flatnonzero(ok & (pur >= best - PURITY_TOL))
    short = cand[MAG[cand] == MAG[cand].min()]
    # Among equally short shifts the purest; an exact tie leaves the direction undetermined.
    top = short[pur[short] == pur[short].max()]
    return int(top[0]), len(top) > 1, pur


def native_to_ccf(xy: np.ndarray, ccf: np.ndarray) -> np.ndarray | None:
    """The linear part (2 x 3) of a least-squares fit of native µm to CCF µm."""
    if len(xy) < 50:
        return None
    X = np.c_[xy, np.ones(len(xy))]
    coef, *_ = np.linalg.lstsq(X, ccf, rcond=None)
    return coef[:2]


def hemisphere_domains(S: Section, dom: np.ndarray, pix_t: np.ndarray, ml_t: np.ndarray) -> dict[str, np.ndarray]:
    """The domain split by side, each component by its type cells' CCF ML.

    L or R; M where each side holds at least MIDLINE_SHARE of the component's
    type cells; unknown where none of them is registered, so that no part of
    the domain is dropped.
    """
    lab, nc = ndimage.label(dom)
    out: dict[str, np.ndarray] = {}
    comp = lab[pix_t[:, 0], pix_t[:, 1]]
    for c in range(1, nc + 1):
        ml = ml_t[(comp == c) & np.isfinite(ml_t)]
        if len(ml) == 0:
            h = "unknown"
        else:
            left = float(np.mean(ml < MIDLINE_ML_UM))
            h = "M" if min(left, 1 - left) >= MIDLINE_SHARE else ("L" if left > 0.5 else "R")
        out[h] = out.get(h, np.zeros_like(dom)) | (lab == c)
    return out


def run_dataset(dataset: str, wanted: list[str]) -> list[dict]:
    ds = load(dataset, LEVEL)
    prof = profile(ds, LEVEL)
    main_names = scoring._terms(ds).names_at(ds.parcellation_index, prof.region_level)
    present = set(np.unique(ds.types.astype(str)))
    sections, sec_of, fits, alls, mains = {}, {}, {}, {}, {}
    for s in np.unique(ds.section):
        m = np.flatnonzero(ds.section == s)
        sec_of[s] = m
        sections[s] = Section(ds.native_um[m])
        h = ds.has_ccf[m]
        fits[s] = native_to_ccf(ds.native_um[m][h], ds.ccf_um[m][h])
    rows = []
    for t in wanted:
        if t not in present:
            continue
        r = type_profile(ds, sections, sec_of, None, t, main_names, keep_map=True)
        if not r or r["main_structure"] is None or r["main_structure"].endswith("unassigned"):
            continue
        maps = r.pop("_maps")
        r.pop("profile")
        r["kind"] = classify(r)
        st = r["main_structure"]
        secs = []
        for s, S, dom, tt in maps:
            if not dom.any():
                continue
            m = sec_of[s]
            if s not in alls:
                alls[s] = count_image(S, ds.has_ccf[m])
            if (s, st) not in mains:
                mains[(s, st)] = count_image(S, ds.has_ccf[m] & (main_names[m] == st))
            ml_t = np.where(ds.has_ccf[m][tt], ds.ccf_um[m][tt][:, 2], np.nan)
            for hemi, hdom in hemisphere_domains(S, dom, S.pix[tt], ml_t).items():
                main, all_ = scan(mains[(s, st)], hdom), scan(alls[s], hdom)
                if all_[ZERO] == 0:
                    continue
                k, tied, pur = own_shift(main, all_)
                x = {"section": str(s), "hemisphere": hemi, "n_in0": int(all_[ZERO]), "main_in0": int(main[ZERO]),
                     "purity0": round(float(pur[ZERO]), 4), "shift_um": SHIFTS[k].tolist(),
                     "shift_mag_um": round(float(MAG[k]), 0), "direction_tied": tied,
                     "purity": round(float(pur[k]), 4), "n_in": int(all_[k]), "main_in": int(main[k])}
                if fits[s] is not None and hemi != "unknown" and not tied:
                    v = SHIFTS[k] @ fits[s]  # (AP, DV, ML)
                    if hemi == "L":
                        v = v * np.array([1, 1, -1])  # ML positive lateral on both sides
                    x["shift_ccf_um"] = v.round(0).tolist()
                secs.append(x)
        if not secs:
            continue
        r = dict(r, dataset=dataset, sections=secs)
        summarise(r)
        rows.append(r)
        print(f"  {dataset[:6]} {r['label'][:30]:30} {r['kind']:8} {st:6} {r['verdict']:22} p0 {r['purity0']} "
              f"-> {r['purity_shifted']} @{r['shift_median_um']} moved {r['moved_frac']} R {r['direction_consistency']}",
              flush=True)
    del ds
    return rows


def pooled(secs: list[dict], n: str, m: str) -> float | None:
    """Purity over sections: main-structure cells inside over all cells inside."""
    tot = sum(x[n] for x in secs)
    return round(sum(x[m] for x in secs) / tot, 4) if tot else None


def weighted_median(x: np.ndarray, w: np.ndarray) -> float:
    order = np.argsort(x)
    cw = np.cumsum(w[order])
    return float(x[order][np.searchsorted(cw, cw[-1] / 2)])


def summarise(r: dict) -> None:
    secs = r["sections"]
    w = np.array([max(x["n_in0"], 1) for x in secs], dtype=float)
    mags = np.array([x["shift_mag_um"] for x in secs])
    r["purity0"] = pooled(secs, "n_in0", "main_in0")
    r["purity_shifted"] = pooled(secs, "n_in", "main_in")
    r["shift_median_um"] = weighted_median(mags, w)
    # The moved share, moved-section count and directions all come from the entries with a CCF shift.
    directed = [i for i, x in enumerate(secs) if "shift_ccf_um" in x]
    moved = [i for i in directed if mags[i] > STILL_UM]
    r["n_sections"] = len({x["section"] for x in secs})
    r["n_entries"] = len(secs)
    r["n_directed"] = len(directed)
    r["n_moved"] = len({secs[i]["section"] for i in moved})
    r["moved_frac"] = round(float(w[moved].sum() / w[directed].sum()), 3) if directed else None
    if moved:
        u = np.array([np.array(secs[i]["shift_ccf_um"]) / max(np.linalg.norm(secs[i]["shift_ccf_um"]), 1e-9)
                      for i in moved])
        res = (u * w[moved, None]).sum(0) / w[moved].sum()
        r["direction_consistency"] = round(float(np.linalg.norm(res)), 3)
        r["mean_direction_ccf"] = (res / max(np.linalg.norm(res), 1e-9)).round(2).tolist()
    else:
        r["direction_consistency"] = None
        r["mean_direction_ccf"] = None
    p0, p1 = r["purity0"] or 0.0, r["purity_shifted"] or 0.0
    if r["kind"] != "discrete":
        v = "not_discrete"
    elif p0 >= ALIGNED:
        v = "aligned"
    elif p1 < ALIGNED or r["shift_median_um"] > TAIL_UM:
        v = "across_boundary"
    elif r["n_moved"] < MIN_MOVED:
        v = "corrected_unverified"
    elif r["direction_consistency"] >= CONSISTENT and r["moved_frac"] >= MOSTLY:
        v = "systematic_offset"
    else:
        v = "registration_corrected"
    r["verdict"] = v


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--examples", action="store_true")
    ap.add_argument("--types", nargs="*", default=[], help="extra cluster accessions")
    ap.add_argument("--datasets", nargs="*", default=list(DATASETS), help="one is enough")
    a = ap.parse_args()
    census = read(f"r1_census.yao2023-wmb-merfish.{LEVEL}.json")
    label_of = {r["type"]: r["label"] for r in census["rows"]}
    if a.examples:
        wanted = [t for t, lab in label_of.items() if any(lab.startswith(e) for e in EXAMPLES)]
    else:
        wanted = sorted(t for t, lab in label_of.items() if is_neuronal(lab))
    wanted += [t for t in a.types if t not in wanted]
    print(len(wanted), "types;", ", ".join(a.datasets), flush=True)
    rows = []
    for dataset in a.datasets:
        rows += run_dataset(dataset, wanted)
    keys = ("dataset", "verdict", "main_structure", "purity0", "purity_shifted", "shift_median_um",
            "moved_frac", "direction_consistency")
    by_type: dict[str, list[dict]] = {}
    for r in rows:
        by_type.setdefault(r["type"], []).append(r)
    for r in rows:
        r["others"] = [{k: o[k] for k in keys} for o in by_type[r["type"]] if o is not r]
    write("r5_shift.json", {"level": LEVEL, "datasets": a.datasets, "grid_um": GRID_UM,
                            "max_shift_um": MAX_SHIFT_UM, "purity_tol": PURITY_TOL, "aligned": ALIGNED,
                            "tail_um": TAIL_UM, "still_um": STILL_UM, "min_moved": MIN_MOVED,
                            "consistent": CONSISTENT, "mostly": MOSTLY, "rows": rows})
    for d in a.datasets:
        print(d, dict(Counter(r["verdict"] for r in rows if r["dataset"] == d)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
