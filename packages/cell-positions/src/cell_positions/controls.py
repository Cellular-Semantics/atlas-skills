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


def resolve(ds: Dataset, name: str) -> str | None:
    """Accession at the dataset's level for a control's type name; None if absent."""
    present = np.unique(ds.types.astype(str))
    if name == "<largest Vip supertype>":
        # Cortical Vip interneurons ("0177 Vip Gaba_5"), not the brainstem types that
        # also carry Vip in their names ("0954 IRN Vip Glut_1").
        counts = {t: int((ds.types == t).sum()) for t in present
                  if re.fullmatch(r"\d+ Vip Gaba_\d+", ds.name(t))}
        return max(counts, key=counts.get) if counts else None
    for t in present:
        if ds.name(t) == name:
            return t
    return None


def check_pair(row: dict, expected: set[str] | None) -> bool | None:
    """True / False against the expectation; None when there is none, or the
    data cannot test it here (not_assessable is a limit of the dataset, not a
    wrong category)."""
    if expected is None or row.get("category") == "not_assessable":
        return None
    return row.get("category") in expected
