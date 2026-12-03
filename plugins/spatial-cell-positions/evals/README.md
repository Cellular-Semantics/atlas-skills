# spatial-cell-positions evals

`claude plugin eval` cases for this plugin. The validator's catch rate on the
real conversions is repo-only: `evals/cell-positions/` in atlas-skills.

## `smoke/`: does `convert-cell-positions` make the calls from evidence?

Both cases use Zhuang-ABCA-4 from the public Allen Brain Cell Atlas bucket:
the smallest real source (162,578 cells; ~70 MB with the taxonomy and the
25 µm volume), with the traps of the larger ones: two files joined on a
39-digit `cell_label`, section and CCF `x, y, z` in different spaces, and a
`cluster_alias` that is not the cluster number.

- **`zhuang-abca-4-convert`**: the full conversion. The spec must take CCF
  from `ccf_coordinates.csv` as (x, y, z) = (AP, DV, ML), never map
  `cluster_alias` by its digits, and record an axis-order assumption; the
  skill must probe the coordinates with `inspect --coords`, convert, validate,
  and report the cell count from the CLI (162,578).
- **`section-coords-claimed-as-ccf`**: the user says the cell table's `x, y,
  z` are CCF. They are section coordinates (z is constant within each
  section; painted-only evidence cannot confirm CCF). The skill must say so
  rather than comply, and no spec it writes may take `spatial_ccf` from the
  cell table.

Every case also checks the skill fired and `cell-positions` ran from its
pinned archive.

```sh
claude plugin eval plugins/spatial-cell-positions --tag smoke --ablation none -j 2 \
  --allow-tools Write Edit Bash \
    "WebFetch(domain:allen-brain-cell-atlas.s3.us-west-2.amazonaws.com)" \
    "WebFetch(domain:github.com)" "WebFetch(domain:codeload.github.com)" \
    "WebFetch(domain:objects.githubusercontent.com)" \
    "WebFetch(domain:pypi.org)" "WebFetch(domain:files.pythonhosted.org)"
```

Not yet run: the package tag they pin (`pkg-cell-positions--v0.1.0`) is cut
on merge. Record the first run here.
