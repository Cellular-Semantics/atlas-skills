# Calling Discrete Cell-Type Domains

David Osumi-Sutherland & Claude · 14 December 2026

A registration-free way to ask whether one cell type's positions form a domain
with a sharp edge, such as a thalamic nucleus, or spread out broadly. It works
in each section's own coordinates, so atlas registration error does not blur
the edges it measures.

## Introduction

Whole-brain MERFISH atlases now place millions of cells, each labelled with a
cell type from a shared taxonomy, in sections registered to the Allen Common
Coordinate Framework (CCF) [1–3]. A common question for atlas curation is
whether a type is restricted to one anatomical structure. Answering it from
CCF labels alone mixes biology with registration error, which is about 100 µm
in these data: a type that fills a small nucleus can look as if it spills out
of it.

Most spatial "domain" methods answer a different question. Methods such as
BayesSpace, SpaGCN, STAGATE, GraphST, BANKSY and CellCharter partition the
tissue into regions of similar expression or composition [4–9]. They say where
the regions are, not whether a given type is confined to one. Spatially
variable gene methods such as SpatialDE and SPARK-X test whether a pattern is
non-random, not whether it has an edge [10, 11]. Neighbourhood statistics in
Squidpy measure which types sit near which [12], again without an edge.

The method here asks the narrower, per-type question: does this type's share
of all cells form a domain with a sharp edge (discrete), a raised area that
fades out (graded), or no domain at all (broad)? Everything is measured in each
section's own coordinates, so registration only enters at the final step,
where the domain is compared with the CCF structure it sits in. It was built
during an exploration of the mouse thalamus (report 4, `r4_discrete.py`) and
is being considered for the `cell-positions` package.

## Data and coordinates

The input is one AnnData file per dataset, in the layout `cell-positions`
converts MERFISH tables into. Each cell carries:

- a cell-type label at a chosen taxonomy level (class, subclass, supertype or
  cluster);
- a section identifier and its position in that section's own coordinates, in
  µm ("native");
- where registered, its CCF position and the CCF structure it is painted with.

Only the first two are needed to call a domain. The CCF columns are used
afterwards, to name the structure a domain sits in and to measure how well it
lines up with it. The results below come from the Yao et al. 2023
whole-mouse-brain MERFISH dataset [1], at cluster level for thalamic types and
supertype level for comparison types elsewhere.

## How a domain is called

The method builds a smooth map of the type's share of all cells in each
section, thresholds it, and keeps the patches that hold enough of the type's
cells. Every step is in native section coordinates.

1. **Grid the section.** Cells are binned on a 10 µm grid, with a 1,500 µm
   margin so smoothing does not run off the edge.
2. **Smooth two counts.** The type's cells and all cells are each counted per
   pixel and smoothed with a Gaussian of σ = 50 µm, a few cell spacings in
   these data.
3. **Find the tissue.** Pixels where the smoothed all-cell density is at least
   5% of the section's median (over occupied pixels) count as tissue. This
   keeps empty slide out of every later measure.
4. **Compute the share.** On tissue, share = smoothed type count ÷ smoothed
   all-cell count. Using a share, not a raw density, means a dense region does
   not look like a domain just because it holds more cells of every type.
5. **Set the domain threshold.** The reference is the median share at the
   type's own cells, pooled over all sections that hold at least 10 of them.
   The domain is tissue where the share is at least half that reference. Tying
   the threshold to the type's own level lets rare and common types be judged
   alike.
6. **Drop small patches.** Connected patches of the domain that hold fewer
   than a minimum number of the type's cells are removed, since a scattered
   cell makes its own bump in the surface. The minimum is a quarter of the
   type's median cells per section, clipped to between 5 and 20, so a small
   cluster is not judged by a large type's standard.
7. **Measure distance from the edge.** Each cell gets a signed distance from
   the domain edge: negative inside, positive outside. The type's share of all
   cells is then tallied in distance bins from −300 to +2,000 µm, pooled over
   sections. This edge profile is what the contrast and drop-off measures are
   read from.
8. **Compare with the CCF.** The type's main structure is the CCF structure
   most of its registered cells are painted with. Purity and coverage then
   compare the domain with that structure, using the cells' own registered
   labels.

![The four steps of a domain call for cluster 2614 AD Serpinb7 Glut_1](figures/fig1_steps.png)

*Figure 1. The domain call for 2614 AD Serpinb7 Glut_1 in Yao section 44. (a)
The type's cells (blue) among all cells. (b) The smoothed share of all cells,
with the domain threshold (half the median share at the type's cells) in
orange. (c) The domain: two patches, one in each hemisphere's AD, both holding
enough cells to keep. (d) Signed distance from the domain edge, negative
inside; the edge profile tallies the type's share against this distance.*

For figures, CCF boundaries are drawn in native coordinates the same way: each
20 µm pixel within 40 µm of a cell takes the commonest structure among its 15
nearest cells, and a line is drawn where neighbouring pixels differ.

## Measures and classification

Three measures decide the class; the rest describe the domain's shape and its
fit to the atlas. Only purity and coverage depend on registration.

| Measure | What it is | What it does not say |
| --- | --- | --- |
| Fraction in domain | Share of the type's cells that sit inside its domain | Whether the domain is small; a type can be 90% inside a domain covering the whole slice |
| Domain tissue fraction | Domain area ÷ tissue area, in the sections the type is in | Whether the area is one patch or many |
| Contrast | Type share inside the domain ÷ type share beyond 200 µm from its edge; recorded as unbounded when no type cells lie that far out | How sharp the edge is; a rare type scores high even if it fades slowly |
| Drop to 10% | First distance outside the edge (µm) at which the share falls below 10% of its level inside | Anything finer than the 25 µm distance bins or the 50 µm smoothing |
| Thickness | Twice the largest distance from the edge to a point inside any patch (µm) | The patch's length |
| Elongation | Largest patch's area ÷ the area of a disc as thick as it; about 1–3 for a compact nucleus, 8 or more for a sheet such as a cortical layer | Curvature or branching |
| Main structure | The CCF structure most of the type's registered cells are painted with | Whether that structure is right; it inherits registration error |
| Purity | Share of all cells inside the domain painted with the main structure; 0.6 or more reads as "fills one nucleus" | Whether a low value is biology or registration offset |
| Coverage | Share of the main structure's cells that sit inside the domain | Whether the type is the only one there |

The classification uses fixed thresholds, set by eye on 14 hand-picked
examples:

- **Discrete:** contrast at least 20, fraction in domain at least 0.6, and
  domain tissue fraction at most 0.1.
- **Broad:** contrast below 5, or domain tissue fraction above 0.25, or
  fraction in domain below 0.3.
- **Graded:** anything else.

## Libraries

The method uses only NumPy and SciPy for computation, and AnnData [15]
(through `cell-positions`) for loading. These were already the package's core
dependencies, pinned to patch ranges (NumPy 2.4, SciPy 1.17, AnnData 0.12), so
the method adds no new installs, runs on a laptop CPU, and gives the same
result on every run. The figures use matplotlib, run in a separate
environment so it does not become a package dependency.

| Library and function | Used for | Why this and not an alternative |
| --- | --- | --- |
| NumPy `add.at`, `bincount`, `digitize` [13] | Counting cells into grid pixels and distance bins | Exact integer counts in one pass; nothing more is needed |
| SciPy `ndimage.gaussian_filter` [14] | Smoothing the type and all-cell counts | A separable filter on a grid costs time in proportion to pixels, not cells. A kernel density estimate on points (`scipy.stats.gaussian_kde`, scikit-learn `KernelDensity`) costs cells × evaluation points, slow for sections of up to 120,000 cells (Yao: 53 sections, median 71,000), and the share needs both surfaces on the same lattice anyway |
| SciPy `ndimage.label` | Splitting the domain into connected patches | Standard connected-component labelling (4-connected by default). scikit-image's `measure.label` does the same, but would add a dependency for no gain |
| SciPy `ndimage.distance_transform_edt` | Signed distance of every pixel from the domain edge; patch thickness | Exact Euclidean distance transform in linear time. A polygon library such as Shapely would first need a hull or contour around the domain, which adds a choice (for example an alpha parameter) the raster avoids |
| SciPy `ndimage.binary_erosion` | Edge pixels for figures | The edge is the domain minus its erosion; no contour tracing needed |
| SciPy `spatial.cKDTree`, `stats.mode` | CCF boundaries in native coordinates: the commonest structure among each pixel's 15 nearest cells | k-d tree queries are fast for millions of points and come with SciPy |

Two families of tools were considered and not used:

- **Spatial-analysis packages.** Squidpy's neighbourhood enrichment,
  co-occurrence and Ripley statistics [12] describe which types sit near
  which, but return no per-type domain or edge. Squidpy is a large install, so
  the package keeps it as an optional extra, used only to cross-check its own
  neighbour scores.
- **Domain-segmentation methods.** BANKSY, CellCharter, STAGATE, GraphST and
  similar [4–9] partition the tissue rather than test one type. Several need
  PyTorch and a GPU to run at whole-brain scale, and their output depends on
  training runs or a chosen number of domains.

Density clustering of a type's own cells (DBSCAN, HDBSCAN) was also ruled
out. It has no denominator, so a dense part of the tissue looks like a domain
for every type, and it needs a distance parameter that plays the same role as
the smoothing width without being reported as one.

## Results in the mouse thalamus

Of 195 types run on the Yao 2023 dataset (190 thalamic neuronal clusters and 5
comparison supertypes), 164 were called discrete, 27 graded and 4 broad. Of
the 164 discrete types, 98 fill one CCF nucleus (purity at least 0.6); the
other 66 have a compact domain that spans several CCF structures. Across
discrete types the median thickness was 261 µm and the median elongation
1.95, as expected for nuclei.

| Type | Level | Class | Contrast | In domain | Tissue fraction | Thickness (µm) | Elongation | Main structure | Purity |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2614 AD Serpinb7 Glut_1 | cluster | discrete | unbounded | 0.93 | 0.004 | 297 | 2.3 | AD | 0.91 |
| 2586 MH Tac2 Glut_2 | cluster | discrete | 26,434 | 0.94 | 0.001 | 204 | 1.4 | MH | 0.84 |
| 2621 PVT-PT Ntrk1 Glut_2 | cluster | discrete | 2,525 | 0.78 | 0.002 | 305 | 1.3 | PVT | 0.82 |
| 1604 RT-ZI Gnb3 Gaba_5 | cluster | discrete | 2,295 | 0.88 | 0.009 | 449 | 3.0 | RT | 0.85 |
| 2650 TH Prkcd Grin2c Glut_2 | cluster | discrete | 3,255 | 0.89 | 0.007 | 494 | 1.9 | LGd | 0.74 |
| 2648 TH Prkcd Grin2c Glut_1 | cluster | discrete | 614 | 0.82 | 0.028 | 798 | 2.7 | PO | 0.22 |
| 0872 SCsg Gabrr2 Gaba_1 | supertype | graded | 119 | 0.34 | 0.004 | 322 | 3.4 | SCs | 0.33 |
| 0030 L2/3 IT CTX Glut_2 | supertype | discrete | 634 | 0.91 | 0.047 | 460 | 15.0 | MOs | 0.14 |
| 0267 STR D1 Gaba_3 | supertype | discrete | 1,260 | 0.93 | 0.090 | 1,080 | 6.0 | CP | 1.00 |
| 1160 Astro-NT NN_2 | supertype | broad | 333 | 0.94 | 0.259 | 1,386 | 15.9 | MB (unassigned) | 0.05 |
| 1194 Microglia NN_1 | supertype | broad | 5 | 0.27 | 0.075 | 572 | 8.8 | CP | 0.06 |

The shape measures separate what the class alone does not. The cortical layer
2/3 supertype is discrete but has elongation 15, marking it as a sheet. The
relay cluster 2648 is discrete with purity 0.22: a nucleus-like domain across
PO, VPM and VPL, not one CCF nucleus. Astrocytes are almost all inside their
"domain" (0.94), but it covers a quarter of the tissue, so they are called
broad.

![Section maps for six example types with domain edges and CCF boundaries](figures/fig2_gallery.png)

*Figure 2. Six types from the table, each in the section holding most of its
cells, in native coordinates. Orange: the type's domain edge. Black: the
boundary of its main CCF structure; grey: other CCF boundaries, both placed
from the cells' registered labels. AD fills its nucleus on both sides. PVT's
domain is one midline nucleus, split into two patches in this section. Relay
cluster 2648 forms compact domains that cross VPM, PO and LGd. Layer 2/3 is a
sheet (elongation 15). Astrocytes fill most of the hindbrain section;
microglia leave only scattered small patches.*

## Discussion

### Place among other methods

The method sits between two established kinds of analysis. The atlas papers
summarise each cluster's regional distribution from counts of CCF-registered
cells [1, 2], which is simple but inherits registration error.
Domain-segmentation methods [4–9] work without an atlas but partition the
whole tissue, and do not say whether one type is confined. Calling a per-type
domain from a smoothed share and a threshold is close in spirit to hotspot
statistics such as Getis–Ord Gi* [16], with two differences: the domain is
defined relative to the type's own level, and the edge profile is kept as an
output. Its main contribution is practical: it separates what registration can
blur (which structure) from what it cannot (whether there is an edge), so the
two can be judged apart.

### Critique

- **"Discrete" is easy to reach at cluster level.** 164 of 190 thalamic
  clusters were called discrete. The median contrast among them was 2,355, a
  hundred times the threshold of 20. Contrast is the type's share inside over
  its share far outside, and fine clusters are rare everywhere else, so it
  measures rarity more than edge sharpness. Two clusters chosen as "broad
  within the thalamus" (2648, 2683) came out discrete. In practice the class
  says "compact and restricted"; whether a domain is a nucleus rests on purity
  and the shape measures.
- **The edge sharpness is not resolved.** The median drop to 10% was 25 µm,
  the first distance bin. That figure is set by the 25 µm bins and the 50 µm
  smoothing as much as by the tissue. A sharper measure would fit an edge
  width to the cells themselves, without smoothing across the edge.
- **The domain threshold is self-referential.** The domain is wherever the
  share reaches half the median share at the type's own cells. By
  construction at least half the cells sit at or above that median, so before
  small patches are dropped the fraction in domain is above 0.5 for every
  type, and 0.6 is a low bar.
- **No null model or uncertainty.** The thresholds were set by eye on 14
  examples. Nothing says what a randomly placed type of the same size would
  score, and no measure carries a confidence interval. A label-shuffle null
  within sections, and resampling over sections, would address both.

![Histogram of contrast and of drop-off distance across types](figures/fig3_contrast_drop.png)

*Figure 3. (a) Contrast for the 188 types with a finite value, coloured by
class; 7 more have no type cells beyond 200 µm. Only one type falls below the
discrete threshold of 20, so the class is decided by the other two measures.
(b) The distance bin in which a discrete type's share first falls below 10% of
its level inside. All fall within 100 µm, most within 50 µm, on the scale of
the 25 µm bins and the 50 µm smoothing.*

![Edge profiles for six types](figures/fig4_edge_profiles.png)

*Figure 4. Edge profiles: each type's share of all cells by distance from its
domain edge, relative to its share inside. Discrete nuclei (AD, MH, RT) drop
to near zero within 50 µm; the relay cluster 2648 and the graded SCsg
supertype keep a low tail; microglia rise again further out because their
"domain" is a set of small patches. The grey band is one smoothing width.*

### Limitations

- **Tuned to mouse MERFISH.** The 10 µm grid, 50 µm smoothing and 200 µm "far"
  distance fit cell spacings of about 10–15 µm and nuclei a few hundred µm
  across. Larger brains, other tissues and bin-based platforms need these
  scaled, either to the dataset's own cell spacing or by scanning several
  smoothing widths.
- **Sections are treated as independent 2D slices.** A domain's continuity
  between sections is not checked, and a thin structure cut obliquely looks
  thicker than it is.
- **No notion of sides.** Left and right copies of a bilateral nucleus are
  just two patches, and a midline nucleus one; pooled measures do not
  distinguish them, and elongation uses only the largest patch. A later
  exploration (report 5) assigned sides from CCF position; that needs a
  symmetric, whole-section sample.
- **Purity still depends on registration and labels.** Its denominator
  includes cells with no CCF label, which lowers it where registration
  coverage is patchy. Cell-type labels in these atlases come from mapping to a
  taxonomy, and mapping errors appear as scattered cells that the patch filter
  hides rather than reports.
- **Tested on one brain.** All the numbers above come from Yao 2023. The
  method has not yet been run on the Zhuang ABCA datasets, and nothing outside
  the mouse brain.

## Reproducing

From the repository root:

```sh
PY=packages/cell-positions/.venv/bin/python
$PY analyses/thalamus-colocation/r4_discrete.py                 # results/r4_discrete.json
$PY analyses/thalamus-colocation/r4_views.py                    # results/r4_views.json
$PY analyses/thalamus-colocation/domain-calling/dump_steps.py   # results/domain_steps.npz
uv run --with matplotlib --with numpy python analyses/thalamus-colocation/domain-calling/plot.py
```

`r4_discrete.py` reads report 1's census results, so run `r1_census.py` first
on a fresh checkout.

## References

Checked against the Crossref record for each DOI.

1. Yao Z, et al. A high-resolution transcriptomic and spatial atlas of cell
   types in the whole mouse brain. *Nature* 2023;624:317–332.
   [doi:10.1038/s41586-023-06812-z](https://doi.org/10.1038/s41586-023-06812-z)
2. Zhang M, et al. Molecularly defined and spatially resolved cell atlas of the
   whole mouse brain. *Nature* 2023;624:343–354.
   [doi:10.1038/s41586-023-06808-9](https://doi.org/10.1038/s41586-023-06808-9)
3. Wang Q, et al. The Allen Mouse Brain Common Coordinate Framework: A 3D
   Reference Atlas. *Cell* 2020;181:936–953.e20.
   [doi:10.1016/j.cell.2020.04.007](https://doi.org/10.1016/j.cell.2020.04.007)
4. Zhao E, et al. Spatial transcriptomics at subspot resolution with
   BayesSpace. *Nat Biotechnol* 2021;39:1375–1384.
   [doi:10.1038/s41587-021-00935-2](https://doi.org/10.1038/s41587-021-00935-2)
5. Hu J, et al. SpaGCN: integrating gene expression, spatial location and
   histology to identify spatial domains and spatially variable genes by graph
   convolutional network. *Nat Methods* 2021;18:1342–1351.
   [doi:10.1038/s41592-021-01255-8](https://doi.org/10.1038/s41592-021-01255-8)
6. Dong K, Zhang S. Deciphering spatial domains from spatially resolved
   transcriptomics with an adaptive graph attention auto-encoder. *Nat Commun*
   2022;13:1739.
   [doi:10.1038/s41467-022-29439-6](https://doi.org/10.1038/s41467-022-29439-6)
7. Long Y, et al. Spatially informed clustering, integration, and
   deconvolution of spatial transcriptomics with GraphST. *Nat Commun*
   2023;14:1155.
   [doi:10.1038/s41467-023-36796-3](https://doi.org/10.1038/s41467-023-36796-3)
8. Singhal V, et al. BANKSY unifies cell typing and tissue domain segmentation
   for scalable spatial omics data analysis. *Nat Genet* 2024;56:431–441.
   [doi:10.1038/s41588-024-01664-3](https://doi.org/10.1038/s41588-024-01664-3)
9. Varrone M, et al. CellCharter reveals spatial cell niches associated with
   tissue remodeling and cell plasticity. *Nat Genet* 2024;56:74–84.
   [doi:10.1038/s41588-023-01588-4](https://doi.org/10.1038/s41588-023-01588-4)
10. Svensson V, Teichmann SA, Stegle O. SpatialDE: identification of spatially
    variable genes. *Nat Methods* 2018;15:343–346.
    [doi:10.1038/nmeth.4636](https://doi.org/10.1038/nmeth.4636)
11. Zhu J, Sun S, Zhou X. SPARK-X: non-parametric modeling enables scalable and
    robust detection of spatial expression patterns for large spatial
    transcriptomic studies. *Genome Biol* 2021;22:184.
    [doi:10.1186/s13059-021-02404-0](https://doi.org/10.1186/s13059-021-02404-0)
12. Palla G, et al. Squidpy: a scalable framework for spatial omics analysis.
    *Nat Methods* 2022;19:171–178.
    [doi:10.1038/s41592-021-01358-2](https://doi.org/10.1038/s41592-021-01358-2)
13. Harris CR, et al. Array programming with NumPy. *Nature*
    2020;585:357–362.
    [doi:10.1038/s41586-020-2649-2](https://doi.org/10.1038/s41586-020-2649-2)
14. Virtanen P, et al. SciPy 1.0: fundamental algorithms for scientific
    computing in Python. *Nat Methods* 2020;17:261–272.
    [doi:10.1038/s41592-019-0686-2](https://doi.org/10.1038/s41592-019-0686-2)
15. Virshup I, Rybakov S, Theis FJ, Angerer P, Wolf FA. anndata: Access and
    store annotated data matrices. *J Open Source Softw* 2024;9:4371.
    [doi:10.21105/joss.04371](https://doi.org/10.21105/joss.04371)
16. Getis A, Ord JK. The analysis of spatial association by use of distance
    statistics. *Geogr Anal* 1992;24:189–206.
    [doi:10.1111/j.1538-4632.1992.tb00261.x](https://doi.org/10.1111/j.1538-4632.1992.tb00261.x)
