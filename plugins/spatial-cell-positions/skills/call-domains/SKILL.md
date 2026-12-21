---
name: call-domains
description: Say whether an atlas cell type is confined to a domain with a sharp edge (discrete), raised over an area that fades out (graded) or spread out (broad), in spatial transcriptomics data (MERFISH, e.g. Allen Brain Cell Atlas Yao 2023 or Zhuang ABCA-1..4) converted by convert-cell-positions; and where the domain is, which atlas structures it sits in, and whether it is a midline domain or a bilateral pair. For questions like "is X restricted to a nucleus?", "which types mark a structure?", "is this type a sheet or a nucleus?". Not for co-location between two types or region-confinement claims as evidence records (score-colocation), and not for converting data (convert-cell-positions).
---

# Skill: discrete cell-type domains

## Purpose

Some cell types fill one nucleus and stop at its edge; others are enriched
over an area without an edge, or spread through the tissue. This skill runs
`cell-positions domains`, which measures each type's share of all cells as a
smooth surface in each section's own coordinates, calls the type's domain
(where that share is high), and classifies the pattern:

- **discrete**: most of the type's cells are inside a small domain, and its
  share drops steeply across the domain's edge;
- **graded**: a raised area without that edge;
- **broad**: spread out, or no more concentrated than random cells;
- **not_assessable**: too few cells per section.

The class needs no atlas and no registration, so registration error does
not blur the edge. Where the dataset has an atlas, the output also names the
structures the domain sits in. Where you ask for it, it also gives the
domain's layout about the midline.

The numbers are deterministic. Your judgement is in choosing the types and
the level, in reading the class beside the atlas columns, and in what you
say the result means.

## Input contract

Takes a dataset converted by `convert-cell-positions`: an h5ad with
`obsm["spatial"]` (section coordinates, µm) and `obs["section_id"]`, plus
`obsm["spatial_ccf"]` and `obs["parcellation_index"]` for the atlas and
symmetry layers. Where those are missing, the class is still computed and
the layers are reported as not assessed. Works with any taxonomy level the
dataset has. Where the user's cell type names do not map clearly to atlas
types, ask; record every mapping you made in your reply.

## Output

`cell-positions domains ... -o FILE.json` writes a **domain profiles**
file, schema `cell-positions schema domain_profiles`. Read the schema
before interpreting a file for the first time: every field says what it
means and what it does not. One row per type, with `kind`, the measures
behind it, `null`, `atlas` and `layout`. The file records the dataset, the
package version, every parameter and the scales they resolved to (`scale`),
so it can be cited and re-run. Do not edit it; re-run the command instead.

Your reply to the user is prose. Every type, class, number and structure in
it must be one the file gives.

## Command

```sh
uvx --from "cell-positions @ https://github.com/Cellular-Semantics/atlas-skills/archive/refs/tags/pkg-cell-positions--v0.5.0.tar.gz#subdirectory=packages/cell-positions" \
    cell-positions <subcommand> ...
```

Below, `cell-positions` stands for that whole command. Expects 0.5.0 or
later (`cell-positions --version`). Data root as for convert-cell-positions
(`--data-root`, `$CELL_POSITIONS_DATA`, else `datasets/data`).

## Before anything: will it fit in memory?

```sh
cell-positions resources DATA.h5ad --command domains
```

About 0.75 GB per million cells plus half a GB (Yao 2023, 3.7M cells:
2.9 GB). It was measured with every thalamic cluster in one call, and the
command holds one type's cells at a time, so it does not grow with the
number of types.
Act on `status` as score-colocation says: `ok` go ahead; `tight` tell the
user first; `too_large` (exit 3) do not run.

## Step 1: which types, at which level?

Name types as the taxonomy does (e.g. `2614 AD Serpinb7 Glut_1`); the CLI
resolves names and accessions. Never type an accession from memory. The
level matters: a nucleus is often marked by one cluster while its supertype
spreads over several nuclei, and is then graded or broad. If the user asks
about "the types of region R", use `--all-types --region R`: every type the
region's census lists.

## Step 2: run

```sh
cell-positions domains DATA.h5ad --level cluster --type "TYPE A" "TYPE B" --mirror atlas -o domains.json
cell-positions domains DATA.h5ad --level cluster --all-types --region TH --mirror atlas -o domains.TH.json
```

- `--mirror atlas` judges layout about the CCF midline. Use it for brain
  data with CCF coordinates. Leave it off (`none`, the default) for tissue
  with no mirror plane (most organs, tumours, organoids): layout then reads
  `not_requested`.
- On Yao 2023 (3.7M cells) a cluster takes about 2 s and a large
  supertype about 15 s, after about 15 s to build the sections; a region's
  few hundred clusters take minutes. The null (5 random draws per type) is
  most of the per-type time; `--n-null 0` turns it off, but
  then nothing guards against calling scatter a pattern.

## Step 3: read the class

Check `scale` first: `spacing_um` is the dataset's median distance between
neighbouring cells, and the smoothing (`sigma_um`) is a multiple of it.
Lobes or nuclei closer together than a few `sigma_um` (about 100 µm in
mouse MERFISH) merge into one patch.

For each row:

- `kind` with `frac_in_domain`, `domain_tissue_frac` and `contrast`
  behind it. These three are registration-free. `contrast_unbounded` true
  means no cell of the type was found beyond `scale.far_um`: the edge is as
  sharp as the data can show.
- `thickness_um` and `elongation`: about 1 for a round nucleus, large for a
  sheet (a cortical layer is discrete and elongated).
- `null`: what random cells, as many per section, give. A type whose
  contrast is not above `null.contrast_max` is broad whatever else it
  shows, and so is any type whose null has `n_unbounded` > 0. For rare
  types the null is usually 0: random cells do not form a patch big enough
  to keep. For abundant types it is a few (about 3 to 20 in Yao 2023).
  Draws whose domain spreads over most of the tissue are counted in
  `n_spread` and set no floor. The null separates pattern from scatter. It
  does not set the line between discrete and graded, which is a hand-set
  threshold.

The thresholds (contrast ≥ 20, `frac_in_domain` ≥ 0.6, `domain_tissue_frac`
≤ 0.1 for discrete) were set by eye on 14 examples in one mouse brain.
A type near a threshold is near it: say so rather than leaning on the word.

## Step 4: read the atlas layer, beside region-profile

`atlas.main_structure`, `purity` (the share of the domain's cells
registered to that structure) and `coverage` (the share of that structure's
cells inside the domain) depend on registration; the class does not. Read
them together:

| region-profile verdict | domains kind | Reading |
|---|---|---|
| confined | discrete | fills a structure |
| multi_region | discrete | a domain that is not one atlas structure, or a registration offset: look at `atlas.patches` (each patch's own structure and purity) |
| confined | graded | enriched in the structure, without a sharp edge |
| any | broad | spread out; not a marker for a structure |

Low purity on a discrete domain does not by itself mean the type is in the
wrong place: registration error in mouse CCF is around 100 µm, which moves
a thin nucleus's cells into its neighbour. Say "the domain is offset from
X's registered boundary", not "the type is not in X". This skill does not
test whether an offset is registration; that is a separate check, not yet
packaged.

`atlas.patches` lists the patches grouped by their own main structure and
side. A type with domains in unrelated places (LGd and SC, say) shows one
entry per place. Report them as separate domains.

## Step 5: read the layout

Only with `--mirror atlas`, and only for types that are not broad:

- `status: not_assessable` with a reason about hemispheres: the sections
  hold one hemisphere (Zhuang ABCA-1 to 4 are hemisections). This means the
  data cannot say. Never report it as "unilateral" or "one-sided".
- `layout`: `bilateral_pair` (one patch each side), `midline` (one patch
  across the midline), `unilateral` (one patch, one side, in sections that
  hold both), `multi_patch` (more patches), `mixed` (no arrangement holds
  in at least half the judged sections; see `section_layouts`).
- `mirror_offset_um` for a pair: how far the right patch's mirror image is
  from the left patch. Tens of µm is one nucleus seen twice; hundreds
  suggests two different places.
- `pair_midline_distance_um`: reported, not judged. A midline nucleus split
  by a ventricle or by registration (PVT in Yao 2023: 120 to 160 µm either
  side) and a genuine pair of nuclei close to the midline (MH: 190 to
  280 µm) are too close to tell apart by a fixed distance. When a type
  reads `mixed` between `midline` and `bilateral_pair` with a small
  pair distance, say that it may be a midline domain that splits, and give
  the numbers.

## What to say, and what not to

State the dataset, the level, the class, and the two or three numbers behind
it. Give the structure names from `atlas`, not from memory or the type's
name: a type named "PVT-PT" may have its domain mostly in PVT, or not.

Caveats to state when they apply:

- the thresholds' origin (one mouse brain) for any type near one;
- a hemisection, for any question about sides;
- smoothing merging nearby lobes, when a domain looks like two structures
  fused;
- the tissue mask: the tissue is where all-cell density is at least 5% of
  the section's median, so a ventricle or tear inside the tissue is not
  tissue, and an edge beside it is not an edge of the type's pattern. If a
  domain edge lines up with a ventricle, say so;
- only mouse brain has been tested. On other tissue or species the length
  scales follow the cell spacing, but no case shows the classes are right
  there.

## What this skill cannot tell you

Whether a type is "really" a nucleus in the animal. The data are one or a
few brains, sectioned about 200 µm apart, with types assigned by a mapping
that has its own error. A discrete call says the type's cells, in these
sections, have a sharp-edged domain at the stated scale.
