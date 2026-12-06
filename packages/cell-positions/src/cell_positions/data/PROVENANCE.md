# Vendored data

## `mba_ccf_membership.csv`

One row per Mouse Brain Atlas (MBA) term: whether CCF2020 paints it directly
(`painted_level`), and if not, whether its painted descendants cover it
completely or partially (`descendant_coverage`) and which they are
(`painted_descendants`, `|`-separated). Terms with coverage `none` have no
painted descendant and cannot be a target region.

- Source: Brain_Cell_KG `reports/mba_ccf_membership.csv`, derived by
  `src/cypher/mba_ccf_membership.cypher` against the KG; method in
  `docs/ccf_spatial_proximity.md` §7.
- Copied 2026-12-04 from a working copy where the file was untracked, so there
  is no commit to cite. SHA-256
  `1f6a7a81a6b036323cec07af68119d7be61b41f7c965f0533ac3cbe3520d6531` is checked by
  the package tests.
- Counts: 568 painted, 59 complete, 24 partial, 87 none.

Vendored rather than read from Brain_Cell_KG because an installed package
cannot reach another repository. Replace it here, with this record updated,
when the KG's version changes.
