"""Random rows from a CSV too large to read whole.

The ABC Atlas tables run to gigabytes and are often sorted by section, so the
first N rows come from one or two sections. Seeking to random byte offsets and
taking the next whole line gives a sample from the whole file at the cost of a
few thousand reads. Longer lines are slightly more likely to be picked; for
judging what columns hold, that bias does not matter.
"""

from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import pandas as pd

#: Below this size the file is read whole and sampled in memory.
SMALL_BYTES = 64 * 1024 * 1024


def sample_csv(path: Path | str, n: int, seed: int = 0, dtype=None, usecols=None) -> pd.DataFrame:
    path = Path(path)
    size = path.stat().st_size
    rng = np.random.default_rng(seed)
    if size <= SMALL_BYTES:
        df = pd.read_csv(path, dtype=dtype, usecols=usecols, low_memory=False)
        if len(df) <= n:
            return df
        return df.iloc[np.sort(rng.choice(len(df), n, replace=False))].reset_index(drop=True)

    with open(path, "rb") as f:
        header = f.readline()
        body_start = f.tell()
        offsets = np.sort(rng.integers(body_start, size, size=int(n * 1.1) + 10))
        starts: dict[int, bytes] = {}
        for off in offsets:
            f.seek(int(off))
            f.readline()  # the rest of the line the offset landed in
            pos = f.tell()
            if pos >= size or pos in starts:
                continue
            line = f.readline()
            if line.endswith(b"\n"):
                starts[pos] = line
    # Every offset is read before choosing, so the end of the file is sampled too.
    keys = sorted(starts)
    if len(keys) > n:
        keys = sorted(rng.choice(keys, n, replace=False).tolist())
    text = header + b"".join(starts[k] for k in keys)
    return pd.read_csv(io.BytesIO(text), dtype=dtype, usecols=usecols, low_memory=False)


def read_header(path: Path | str) -> list[str]:
    return list(pd.read_csv(path, nrows=0).columns)
