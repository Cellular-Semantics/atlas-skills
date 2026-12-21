"""The Allen CCF annotation volume, indexed the way the ABC Atlas coordinates need.

ABC Atlas CCF coordinates are (AP, DV, ML) from the volume's corner. A cell's
voxel is ``round(coord_um / resolution_um)`` on each axis, straight into the
array, whose axes are also (AP, DV, ML). The NIfTI affine is not used: it maps
voxels to a centred RAS frame, not to these coordinates. ``floor`` instead of
``round`` costs about three points of agreement with the sources' own
parcellation indices, so round it is.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path

import numpy as np

AXES = ("AP", "DV", "ML")

#: CCF midline on the ML axis, µm. Used only to report hemisphere coverage.
MIDLINE_ML_UM = 5700.0
#: Each side needs at least this share of cells for coverage to count as both hemispheres.
BOTH_MIN = 0.20


class AnnotationVolume:
    def __init__(self, labels: np.ndarray, resolution_um: float, path: str | None = None):
        if labels.ndim != 3:
            raise ValueError(f"annotation volume must be 3-D, got shape {labels.shape}")
        self.labels = labels
        self.resolution_um = float(resolution_um)
        self.path = path

    @property
    def shape(self) -> tuple[int, int, int]:
        return tuple(int(s) for s in self.labels.shape)

    @property
    def extent_um(self) -> np.ndarray:
        """Upper bound of each axis in µm: the far edge of the last voxel."""
        return np.array(self.shape, dtype=float) * self.resolution_um

    def voxel_index(self, coords_um: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """``(index, in_bounds)`` for an n x 3 (AP, DV, ML) array. NaN rows are out of bounds."""
        coords_um = np.asarray(coords_um, dtype=float)
        finite = np.all(np.isfinite(coords_um), axis=1)
        idx = np.zeros(coords_um.shape, dtype=np.int64)
        idx[finite] = np.rint(coords_um[finite] / self.resolution_um).astype(np.int64)
        ok = finite & np.all((idx >= 0) & (idx < np.array(self.shape)), axis=1)
        return idx, ok

    def lookup(self, coords_um: np.ndarray) -> np.ndarray:
        """Label at each coordinate; -1 where out of bounds or NaN."""
        idx, ok = self.voxel_index(coords_um)
        out = np.full(len(idx), -1, dtype=np.int64)
        out[ok] = self.labels[idx[ok, 0], idx[ok, 1], idx[ok, 2]]
        return out


@cache
def _load(path: str) -> np.ndarray:
    import nibabel as nib

    return np.asarray(nib.load(path).dataobj)


def load_volume(path: Path | str, resolution_um: float) -> AnnotationVolume:
    """Read a NIfTI annotation volume. Cached per path: the 25 µm one is ~150 MB in memory."""
    return AnnotationVolume(_load(str(path)), resolution_um, str(path))


def both_hemispheres(below: float, both_min: float = BOTH_MIN) -> bool:
    """Whether a set of cells with ``below`` of them below the midline holds both hemispheres.

    A one-hemisphere series still puts ~5% of cells just past the midline
    (Zhuang-ABCA-1), so "both" needs a real share on each side.
    """
    return both_min <= below <= 1 - both_min


def hemisphere_coverage(ml_um: np.ndarray) -> dict:
    ml = ml_um[np.isfinite(ml_um)]
    if len(ml) == 0:
        return {"midline_ml_um": None, "fraction_below_midline": None, "hemispheres": None}
    below = float(np.mean(ml < MIDLINE_ML_UM))
    if both_hemispheres(below):
        sides = "both"
    else:
        sides = "below_midline" if below > 0.5 else "above_midline"
    return {"midline_ml_um": MIDLINE_ML_UM, "fraction_below_midline": round(below, 4),
            "hemispheres": sides}
