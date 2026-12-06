"""Scoring profiles: every parameter that changes a co-location score, hashed.

A raw score means something only beside the grid, territory rule, ceiling
method and thresholds it was computed with, and the data it was computed on.
A profile holds all of them; its ``profile_id`` is the first 12 hex characters
of the SHA-256 of its canonical JSON. Every calibration table and result row
carries the id, and the scoring code refuses to mix ids. Normalised scores and
categories are what may be compared across datasets, and only between
profiles whose method parameters match (``same_method``).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field, fields, replace

#: Fields that identify the data rather than the method.
DATA_FIELDS = ("dataset_id", "data_sha256", "level")


@dataclass(frozen=True)
class Profile:
    # --- the data -------------------------------------------------------------
    dataset_id: str
    #: spec_sha256 from the dataset manifest: ties results to one conversion.
    data_sha256: str
    #: Taxonomy level the types are taken at (supertype, cluster, subclass ...).
    level: str
    coordinate_space: str = "ccf"

    # --- Layer 1: territory ---------------------------------------------------
    ladder_um: tuple[float, ...] = (50.0, 100.0, 200.0, 400.0)
    #: A territory is the smallest set of voxels holding this share of a type's cells.
    territory_fraction: float = 0.90
    #: Random split-halves averaged for each ceiling.
    ceiling_splits: int = 10
    #: Types with fewer cells take their parent's ceilings.
    ceiling_min_cells: int = 40
    #: A rung is reliable for a type when its split halves overlap at least this much (self-BC).
    reliable_self_bc: float = 0.50
    #: Diffuse: ceiling overlap below this at the type's rung ...
    diffuse_self_bc: float = 0.20
    #: ... or a territory covering more than this share of the sampled voxels.
    diffuse_territory_share: float = 0.50
    #: Normalised containment at or above this is "high"; below low is "absent".
    contain_high: float = 0.80
    contain_low: float = 0.30
    ci_alpha: float = 0.05
    seed: int = 0

    # --- Layer 2: neighbours --------------------------------------------------
    knn_k: int = 10
    radius_um: float = 30.0
    shift_um: float = 100.0
    n_shifts: int = 20
    min_pairs: int = 50
    #: |null_z| at or above this is a significant departure from the local baseline.
    z_call: float = 3.0
    #: With many cells a tiny effect is significant (D1/D2: CLQ 1.07, z 22); "enriched"
    #: also needs CLQ at least this (and "depleted" at most its inverse).
    clq_effect: float = 1.2

    # --- distance-from-region profiles ----------------------------------------
    region_level: str = "structure"
    bin_edges_um: tuple[float, ...] = field(default_factory=lambda: (
        *range(-1000, -500, 100), *range(-500, 500, 25), *range(500, 3001, 100)))
    tail_max_um: float = 500.0
    background_min_um: float = 1000.0
    secondary_min_cells: int = 30
    secondary_fold: float = 5.0
    region_min_cells: int = 50
    component_share: float = 0.05
    region_diffuse_fold: float = 3.0
    #: "confined" needs at least this share of the type inside the target or in its tail.
    confined_min_share: float = 0.5

    # --- region census ----------------------------------------------------------
    #: A (type, structure) pair is listed with at least this many of the type's cells there ...
    census_min_cells: int = 20
    #: ... and the type's density there at least this many times its tissue-wide share.
    census_min_enrichment: float = 5.0
    #: "specific" (to a structure, or to its group): at least this share of the type there.
    census_specific_share: float = 0.5
    #: "within_region": at least this share of the type somewhere in the region.
    census_within_share: float = 0.7

    def as_dict(self) -> dict:
        d = asdict(self)
        return {k: list(v) if isinstance(v, tuple) else v for k, v in d.items()}

    @property
    def profile_id(self) -> str:
        canon = json.dumps(self.as_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canon.encode()).hexdigest()[:12]

    def method(self) -> dict:
        return {k: v for k, v in self.as_dict().items() if k not in DATA_FIELDS}

    def same_method(self, other: Profile) -> bool:
        return self.method() == other.method()

    @classmethod
    def from_dict(cls, d: dict) -> Profile:
        known = {f.name for f in fields(cls)}
        unknown = set(d) - known - {"profile_id"}
        if unknown:
            raise ValueError(f"unknown profile fields {sorted(unknown)}")
        kw = {k: tuple(v) if isinstance(v, list) else v for k, v in d.items() if k in known}
        p = cls(**kw)
        if "profile_id" in d and d["profile_id"] != p.profile_id:
            raise ValueError(f"profile_id {d['profile_id']} does not match its parameters ({p.profile_id})")
        return p

    def with_overrides(self, **kw) -> Profile:
        return replace(self, **kw)


class ProfileMismatch(ValueError):
    """Results or calibrations from different profiles were mixed."""


def require_same(a: str, b: str, what: str) -> None:
    if a != b:
        raise ProfileMismatch(f"{what}: profile {a} is not {b}; raw scores from different profiles "
                              "cannot be compared or combined")
