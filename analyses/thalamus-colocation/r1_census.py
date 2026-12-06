"""Report 1: thalamic nuclei, the types in them, and how specific those types are.

    packages/cell-positions/.venv/bin/python analyses/thalamus-colocation/r1_census.py

For each dataset and level (supertype, cluster): the TH census (cell-positions
census), and the nuclei clustered by their neuronal type composition (cosine
distance between share vectors, average linkage), set beside the MBA groups.
Then which (type, structure) pairs are specific in both datasets. Writes
results/r1_*.json.
"""

from __future__ import annotations

import sys

import numpy as np
from scipy.cluster.hierarchy import dendrogram, linkage
from scipy.spatial.distance import pdist

sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
from common import DATASETS, REGION, is_neuronal, load, profile, structure_counts, write

from cell_positions import scoring

LEVELS = ("supertype", "cluster")
MIN_STRUCTURE_NEURONS = 200


def composition_tree(ds, prof, census: dict) -> dict:
    """Nuclei clustered by the neuronal types in them."""
    structures = [s["structure"] for s in census["structures"]]
    types, counts = structure_counts(ds, prof, structures)
    neur = np.array([is_neuronal(ds.name(t)) for t in types])
    counts = counts[neur]
    big = counts.sum(axis=0) >= MIN_STRUCTURE_NEURONS
    kept = [s for s, b in zip(structures, big, strict=True) if b]
    share = (counts[:, big] / counts[:, big].sum(axis=0)).T
    dist = pdist(share, metric="cosine")
    z = linkage(dist, method="average")
    d = dendrogram(z, labels=kept, no_plot=True)
    sim = 1 - np.clip(dist, 0, 1)
    n = len(kept)
    full = np.ones((n, n))
    iu = np.triu_indices(n, 1)
    full[iu] = sim
    full[(iu[1], iu[0])] = sim
    return {"structures": kept, "left_out": [s for s, b in zip(structures, big, strict=True) if not b],
            "linkage": z.round(5).tolist(), "order": d["ivl"], "similarity": full.round(4).tolist(),
            "min_neurons": MIN_STRUCTURE_NEURONS}


def main() -> int:
    by = {}
    for dataset in DATASETS:
        for level in LEVELS:
            ds = load(dataset, level)
            prof = profile(ds, level)
            census = scoring.run_census(ds, prof, REGION)
            census["tree"] = composition_tree(ds, prof, census)
            for r in census["rows"]:
                r["neuronal"] = is_neuronal(r["label"])
            write(f"r1_census.{dataset}.{level}.json", census)
            by[(dataset, level)] = census
            cats = {}
            for r in census["rows"]:
                cats[r["category"]] = cats.get(r["category"], 0) + 1
            print(dataset, level, census["profile_id"], len(census["structures"]), "structures,",
                  len(census["groups"]), "groups,", cats, flush=True)

    a, b = list(DATASETS)
    for level in LEVELS:
        rows = {}
        for dataset in (a, b):
            for r in by[(dataset, level)]["rows"]:
                rows.setdefault((r["type"], r["structure"]), {})[dataset] = r
        out = []
        for (t, s), d in sorted(rows.items()):
            ra, rb = d.get(a), d.get(b)
            ref = ra or rb
            out.append({"type": t, "label": ref["label"], "structure": s, "neuronal": ref["neuronal"],
                        a: None if ra is None else {k: ra[k] for k in ("category", "frac_type", "n_in", "n_type")},
                        b: None if rb is None else {k: rb[k] for k in ("category", "frac_type", "n_in", "n_type")}})
        both = sum(1 for r in out if r[a] and r[b] and r[a]["category"] == r[b]["category"] == "specific")
        spec_a = sum(1 for r in out if r[a] and r[a]["category"] == "specific")
        spec_b = sum(1 for r in out if r[b] and r[b]["category"] == "specific")
        write(f"r1_compare.{level}.json", {"level": level, "datasets": [a, b], "rows": out})
        print(level, f"specific: {a} {spec_a}, {b} {spec_b}, both {both}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
