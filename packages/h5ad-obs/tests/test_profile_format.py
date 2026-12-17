"""Pin the profile, in both renderings, at its declared format.

The author-annotation-columns benchmark scores a picker against 185 committed
text profiles. If what this package prints changes, those fixtures stop being
what a fresh run would see, and a score against them measures the old inputs.
These tests fail on any such change. When one does:

1. bump `PROFILE_FORMAT` in `profile.py` and the `profile_format` const and
   title in `schemas/profile.schema.json`;
2. regenerate these fixtures: `python tests/test_profile_format.py --write`;
3. regenerate the benchmark's profiles and re-score
   (`evals/author-annotation-columns/benchmark.py --all --profiles-only
   --force-profiles`).
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from h5ad_obs import PROFILE_FORMAT, as_text, profile_frame

FIXTURES = Path(__file__).parent / "fixtures"


def frame() -> pd.DataFrame:
    """Every behaviour the profile reports, on a deterministic table."""
    n = 3000  # more than the default scan, so estimates and spread sampling show
    rng = np.random.default_rng(7)
    ages = [str(6 + i % 30) for i in range(n)]
    ages[5] = "Not applicable"
    return pd.DataFrame({
        "cell_type": pd.Categorical([["T cell", "B cell", "NK cell"][i % 3] for i in range(n)]),
        "dissection": pd.Categorical(["V1"] * n),
        "unused_level": pd.Categorical(["a"] * n, categories=["a", "b"]),
        "age_pcw": pd.Categorical(ages),
        "leiden": pd.Categorical([str(i % 12) for i in range(n)]),
        "donor_id": [f"donor{i // 300}" for i in range(n)],
        "percent_mito": rng.random(n).round(6),
        "n_genes": rng.integers(200, 5000, n),
        "batch": np.repeat(np.arange(4), n // 4),
        "is_primary": np.array([i % 2 == 0 for i in range(n)]),
        "note": [None if i % 3 else "x" for i in range(n)],
    }, index=pd.Index([f"cell{i}" for i in range(n)], name="cell_id"))


def current() -> tuple[str, str]:
    prof = profile_frame(frame(), source="fixture")
    return json.dumps(prof, indent=2, default=str) + "\n", as_text(prof) + "\n"


def paths():
    return (FIXTURES / f"profile_format_{PROFILE_FORMAT}.json",
            FIXTURES / f"profile_format_{PROFILE_FORMAT}.txt")


def test_json_profile_is_unchanged_at_this_format():
    js, _ = current()
    assert js == paths()[0].read_text(), __doc__


def test_text_profile_is_unchanged_at_this_format():
    _, txt = current()
    assert txt == paths()[1].read_text(), __doc__


def test_the_schema_declares_this_format():
    from h5ad_obs.schema import schema
    assert schema("profile")["properties"]["profile_format"]["const"] == PROFILE_FORMAT
    assert f"format {PROFILE_FORMAT}" in schema("profile")["title"]


if __name__ == "__main__" and "--write" in sys.argv:
    js, txt = current()
    FIXTURES.mkdir(exist_ok=True)
    paths()[0].write_text(js)
    paths()[1].write_text(txt)
    print(f"wrote {paths()[0].name} and {paths()[1].name}")
