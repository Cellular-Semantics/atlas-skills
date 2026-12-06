"""Control pairs and regions, scored with every profile.

Expected categories are provisional (issue #66): if a profile puts a control
in an unexpected category, the profile is what is wrong, and the report says
so. Types are named as in the WMB taxonomy (CCN20230722) at supertype level and
resolved to accessions at run time; a control whose types are not in the
dataset is reported as missing, not dropped.
"""

from __future__ import annotations

import re

import numpy as np

from cell_positions.dataset import Dataset

#: (type a, type b, expected Layer 1 categories, expected Layer 2 categories or None)
PAIRS = [
    ("1153 CBX Purkinje Gaba_2", "1157 Bergmann NN_1", {"≈"}, {"enriched"}),
    ("0267 STR D1 Gaba_3", "0277 STR D2 Gaba_4", {"≈"}, None),
    ("1187 VLMC NN_1", "1186 ABC NN_1", {"≈", "partial"}, None),
    ("<largest Vip supertype>", "0030 L2/3 IT CTX Glut_2", {"a⊂b"}, None),
    ("1194 Microglia NN_1", "0030 L2/3 IT CTX Glut_2", {"diffuse"}, None),
    ("0030 L2/3 IT CTX Glut_2", "1153 CBX Purkinje Gaba_2", {"disjoint"}, None),
]

#: (type, target region, expected verdicts)
REGIONS = [
    ("0633 MH Tac2 Glut_2", "MH", {"confined", "confined_with_registration_tail"}),
    ("0267 STR D1 Gaba_3", "CP", {"confined", "confined_with_registration_tail"}),
    ("1194 Microglia NN_1", "CP", {"diffuse"}),
]


class Resolver:
    """Control type names to accessions at the dataset's level, None if absent.

    The types present and their cell counts are read from the cells once, not
    once per control name.
    """

    def __init__(self, ds: Dataset):
        present, counts = np.unique(ds.types.astype(str), return_counts=True)
        self.counts = dict(zip(present.tolist(), counts.tolist(), strict=True))
        self.by_name = {ds.name(t): t for t in self.counts}

    def __call__(self, name: str) -> str | None:
        if name == "<largest Vip supertype>":
            # Cortical Vip interneurons ("0177 Vip Gaba_5"), not the brainstem types that
            # also carry Vip in their names ("0954 IRN Vip Glut_1").
            vip = [t for n, t in self.by_name.items() if re.fullmatch(r"\d+ Vip Gaba_\d+", n)]
            return max(vip, key=self.counts.get) if vip else None
        return self.by_name.get(name)


def check_pair(row: dict, expected: set[str] | None) -> bool | None:
    """True / False against the expectation; None when there is none, or the
    data cannot test it here (not_assessable is a limit of the dataset, not a
    wrong category)."""
    if expected is None or row.get("category") == "not_assessable":
        return None
    return row.get("category") in expected
