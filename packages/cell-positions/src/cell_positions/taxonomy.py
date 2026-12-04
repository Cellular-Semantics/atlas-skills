"""Allen-style cell-type taxonomies: labels in a source → term accessions.

Two tables, as the ABC Atlas ships them for the whole mouse brain taxonomy
(WMB-taxonomy/<release>/):

- membership (``cluster_to_cluster_annotation_membership.csv``): one row per
  cluster and level: ``cluster_alias``, ``cluster_annotation_term_label`` (the
  accession), ``cluster_annotation_term_name`` (e.g. ``0709 Lamp5 Gaba_1``) and
  ``cluster_annotation_term_set_name`` (the level: class, subclass, ...).
- terms (``cluster_annotation_term.csv``): ``label``, ``parent_term_label``,
  ``cluster_annotation_term_set_name``.

``cluster_alias`` is an integer ID of its own, *not* the number at the front of
the cluster's name: alias 704 is cluster 0709. Either route reaches the same
accession when used correctly; mixing them up does not fail, it silently gives
every cell another cluster.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd

METHODS = ("alias_membership", "label_name", "label_prefix", "column")

_LEADING_NUMBER = re.compile(r"^\s*(\d+)\b")


class Taxonomy:
    def __init__(self, membership: pd.DataFrame, terms: pd.DataFrame):
        self.membership = membership
        self.terms = terms
        self._parent = dict(zip(terms["label"], terms["parent_term_label"], strict=True))
        self._level = dict(zip(terms["label"], terms["cluster_annotation_term_set_name"], strict=True))
        self._name = dict(zip(terms["label"], terms["name"], strict=True))

    @classmethod
    def from_files(cls, membership: Path | str, terms: Path | str) -> Taxonomy:
        m = pd.read_csv(membership, dtype=str)
        t = pd.read_csv(terms, dtype=str)
        return cls(m, t)

    def levels(self) -> list[str]:
        return list(dict.fromkeys(self.membership["cluster_annotation_term_set_name"]))

    def labels(self, level: str | None = None) -> set[str]:
        if level is None:
            return set(self._level)
        return {lab for lab, lev in self._level.items() if lev == level}

    def level_of(self, label: str) -> str | None:
        return self._level.get(label)

    def name_of(self, label: str) -> str | None:
        return self._name.get(label)

    def ancestor(self, label: str, level: str) -> str | None:
        """The term at ``level`` above (or equal to) ``label``; None if there is none."""
        seen = set()
        while isinstance(label, str) and label not in seen:
            if self._level.get(label) == level:
                return label
            seen.add(label)
            label = self._parent.get(label)
        return None

    def _rows(self, level: str) -> pd.DataFrame:
        rows = self.membership[self.membership["cluster_annotation_term_set_name"] == level]
        if rows.empty:
            raise ValueError(f"taxonomy has no level {level!r}; levels are {', '.join(self.levels())}")
        return rows

    def lookup_table(self, method: str, level: str) -> dict[str, str]:
        """Source value (as a string) → accession at ``level``, for ``method``."""
        if method == "column":
            return {lab: lab for lab in self.labels(level)}
        rows = self._rows(level).drop_duplicates("cluster_annotation_term_label" if method != "alias_membership" else "cluster_alias")
        if method == "alias_membership":
            return dict(zip(rows["cluster_alias"].astype(str), rows["cluster_annotation_term_label"], strict=True))
        if method == "label_name":
            return dict(zip(rows["cluster_annotation_term_name"], rows["cluster_annotation_term_label"], strict=True))
        if method == "label_prefix":
            out: dict[str, str] = {}
            for name, label in zip(rows["cluster_annotation_term_name"], rows["cluster_annotation_term_label"], strict=True):
                m = _LEADING_NUMBER.match(name)
                if m:
                    out[str(int(m.group(1)))] = label
            return out
        raise ValueError(f"unknown accession method {method!r}; use one of {', '.join(METHODS)}")

    def map(self, values: pd.Series, method: str, level: str) -> np.ndarray:
        """Accession per value (object array); None where the value maps to nothing."""
        table = self.lookup_table(method, level)
        keys = values.astype("string")
        if method == "label_prefix":
            keys = keys.str.extract(_LEADING_NUMBER.pattern, expand=False)
            keys = keys.where(keys.isna(), keys.str.lstrip("0").replace("", "0"))
        elif method == "alias_membership":
            # "704", "704.0" (a float column) and " 704" all mean alias 704.
            num = pd.to_numeric(keys, errors="coerce")
            keys = num.where(num == num.round()).astype("Int64").astype("string")
        mapped = keys.map(table)
        return mapped.astype(object).where(mapped.notna(), None).to_numpy()
