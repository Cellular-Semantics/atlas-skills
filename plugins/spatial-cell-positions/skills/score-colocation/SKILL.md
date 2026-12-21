---
name: score-colocation
description: Test a literature claim about where two atlas cell types sit relative to each other ("X is found among Y", "X intermingles with Y", "X is adjacent to Y", "X and Y occupy the same region") or whether a type is confined to a brain region, against spatial transcriptomics data (MERFISH, e.g. Allen Brain Cell Atlas Yao 2023 or Zhuang ABCA-1..4) converted by convert-cell-positions. Picks the test the claim needs, checks the data can resolve it at the claim's scale, runs it, and writes a checked evidence record with the scale and caveats. Not for converting data (convert-cell-positions), whether one type forms a sharp-edged domain (call-domains), layers or laminar position, or expression.
---

# Skill: spatial co-location evidence for literature claims

## Purpose

A sentence such as "VIP interneurons are found among layer 2/3 pyramidal
cells" makes a spatial claim about two cell types. This skill turns it into
a test on a spatial atlas, runs the test with the `cell-positions` CLI, and
writes a record of the result that someone else can check: which relation
was tested, between which atlas types, at what scale, with what numbers, and
whether they support the claim.

The numbers are deterministic. The judgement is yours, and is in three
places: which relation the sentence asserts, which atlas types the authors'
names correspond to, and which taxonomy level to test at.

## Input contract

Takes a claim (the sentence, verbatim, and its source) and a dataset
converted by `convert-cell-positions` (an h5ad with `obsm["spatial_ccf"]`
for territory and region tests, `obsm["spatial"]` for neighbour tests).
Works with any taxonomy level the dataset's taxonomy has. Where the claim's
cell types do not map clearly to atlas types, ask the user; record every
mapping you made in the record's `rationale`.

## Output

A JSON array of records in a file ending **`.colocation-evidence.json`**,
schema `cell-positions schema colocation_evidence`. One record per claim:
the claim, `relation`, `type_a` and `type_b` as accession plus the
taxonomy's label (or, for a region, its MBA CURIE and the acronym the
region-profile row gives), `dataset_id`, `level`, `profile_id`,
`results_file`, `tests` (each with its result, scale and the numbers copied
from the results), `verdict` (`supports` | `contradicts` | `insufficient`),
`scale_um` (the coarsest of the tests' scales), `rationale`, `caveats`.

Check it with `cell-positions check-evidence FILE` before you report: every
accession, label, number, category and profile_id must be the results
file's, and the verdict must be the one the relation table gives. This
plugin's hook runs the check after each write.

## Command

```sh
uvx --from "cell-positions @ https://github.com/Cellular-Semantics/atlas-skills/archive/refs/tags/pkg-cell-positions--v0.5.0.tar.gz#subdirectory=packages/cell-positions" \
    cell-positions <subcommand> ...
```

Below, `cell-positions` stands for that whole command. Expects 0.4.0 or
later. Data root as for convert-cell-positions (`--data-root`,
`$CELL_POSITIONS_DATA`, else `datasets/data`).

## Before anything: will it fit in memory?

```sh
cell-positions resources DATA.h5ad
```

Estimates each command's peak memory from the dataset's cell count (about
1 GB per million cells for `calibrate`, `score` and `controls`, less for the
others, with a quarter added for headroom) and compares it with the memory
this process may use: the machine's, or a container's or batch job's limit
where one is visible. Two options matter:

- `--n-types N` before running `neighbour-matrix` over many types: its
  memory grows with the square of the number of types (3,000 types on Yao
  peaked at 8.4 GB).
- `--limit-gb G` inside a batch job when `limit_source` comes back `host`:
  the job's limit is not visible (an LSF job's `-M`, unless LSF uses
  cgroups), so give it.

Act on `status`:

- `ok`: go ahead.
- `tight`: more than is free now, though the machine has it. Tell the user
  before running; closing other programs usually frees enough. Run commands
  one at a time, not in parallel: the estimates are per command.
- `too_large` (exit 3): more than the machine's physical memory. Do not run
  it; say so, and suggest a machine with more memory or a smaller dataset
  (e.g. one ABCA brain rather than a merged set).

## Step 1: what relation does the claim assert?

`cell-positions relations` prints the table:

| The claim says | relation | tests |
|---|---|---|
| X among / within / scattered through Y | `among` | Layer 1: X's cells inside Y's territory, not the reverse |
| X intermingles / is intermixed with Y | `intermingles` | Layer 1 shared territory **and** Layer 2 neighbour enrichment |
| X adjacent to / borders / abuts Y | `adjacent` | Layer 1 low overlap **and** Layer 2 enrichment |
| X and Y in the same region / co-localise | `same_region` | Layer 1 overlap |
| X confined to / restricted to region R | `confined_to_region` | distance-from-region profile |

Direction matters: in `among`, type_a is the one said to be inside. If the
sentence is about cells *contacting* each other (synapses, wrapping), no
test here resolves it: say so and stop.

## Step 2: which atlas types, at which level?

Map the authors' names to atlas types by the taxonomy's names (e.g.
`0177 Vip Gaba_5`, `046 Vip Gaba`). Prefer the level whose types match the
authors' grain: "VIP interneurons" is a subclass (`046 Vip Gaba`), not one
of its 12 supertypes. Never type an accession from memory: take it from the
calibration (`types[].accession` beside `types[].name`) or let the CLI
resolve names (`--pair "046 Vip Gaba" "..."`). When the authors' type spans
several atlas types at every level, say so; do not pick one silently.

## Step 3: calibrate, then check the scale

```sh
cell-positions calibrate DATA.h5ad --level subclass -o cal.subclass.json
```

Once per dataset and level (about a minute for 3.7M cells). For each type it
records `reliable_um`: the finest grid at which two random halves of the
type still look alike. A pair is scored at the coarser of its two types'
`reliable_um`. Read it before scoring:

- `reliable_um` null: the type is too sparse to have a territory here.
  Try the parent level, or another dataset with more cells; otherwise the
  verdict is `insufficient`.
- `diffuse` true (microglia, astrocytes): spread through the brain; no
  territory relation is rated.
- A claim about something finer than the scale (a layer, a nucleus smaller
  than the grid) cannot be tested at that scale. Say so; the record carries
  `scale_um` so no one reads it finer.

## Step 4: run the tests

```sh
cell-positions score DATA.h5ad --calibration cal.subclass.json \
    --pair "TYPE A" "TYPE B" --layer 1 2 -o scores.json
cell-positions region-profile DATA.h5ad --level subclass --calibration cal.subclass.json \
    --type "TYPE A" --region MH -o region.json
```

Layer 2 takes a minute or two per dataset; run it only for `intermingles`
and `adjacent`. Read:

- **Layer 1** `category`: `a⊂b` (a inside b's territory), `b⊂a`, `≈` (each
  inside the other), `partial`, `disjoint`, `diffuse`, `not_assessable`.
  Normalised containments (`norm_contain_*`) are 0 at the level of a type
  spread like the tissue and 1 at the level of two resamples of one type;
  above 1 is "as close as resampling, or closer". `top_shared_regions` names
  where.
- **Layer 2** `category`: `enriched` (z ≥ 3 against cells randomly shifted
  ≤ 100 µm, and CLQ ≥ 1.2), `weakly_enriched` (significant, smaller effect),
  `neutral`, `weakly_depleted`, `depleted`, `not_assessable` (< 50 neighbour
  pairs). `section_clq_iqr` says how much sections disagree.
- **Region** `verdict`: `confined`, `confined_with_registration_tail`
  (excess just outside the boundary; across all types `tail_decay_um` has
  a median near 110 µm, interquartile range about 70-180 µm, so a tail in
  that range is registration), `confined_with_noise`, `multi_region` (named
  `secondary_regions`), `elsewhere` (concentrated, but not in this region),
  `scattered` (dense in the region, but less than half the type is in it or
  its tail, with the rest spread thinly), `diffuse`, `not_assessable`. Every
  `confined*` verdict means at least half the type is inside or in the tail. At structure level most `multi_region` types
  span neighbouring structures (cerebellar lobules, adjacent cortical
  areas) rather than separate sites: check whether a secondary region
  borders the main one before writing that the type occurs in two places.

## Step 5: write the record and check it

Write the record from the results file's own values: accessions, labels
(the taxonomy's names, not the paper's), categories, scale, and the numbers
you cite, by the row's field names. The verdict is what the relation table
gives for the categories; `cell-positions check-evidence` recomputes it and
fails a record that says more.

Caveats to state when they apply: the scale; a ceiling borrowed from the
parent type (`ceiling_source_*: parent`); sections that disagree (wide
`section_clq_iqr`); a mapping from the authors' type to the atlas type that
is not one-to-one; agreement or disagreement between datasets if you ran
more than one.

## What this skill cannot tell you

Whether the claim is true of the tissue the authors studied. The atlas is
one or a few mouse brains, registered with some error (the region profiles
measure it), labelled by a mapping with its own error. A `supports` verdict
means the atlas data are consistent with the claim at the stated scale, not
that the claim is proven; a `contradicts` verdict is worth reporting with
the same care.

Control pairs and profiles: `cell-positions controls DATA.h5ad --calibration
CAL` scores the fixed control pairs with your profile. If it reports
`profile_ok: false`, say which controls landed where, before you rely on the
profile.
