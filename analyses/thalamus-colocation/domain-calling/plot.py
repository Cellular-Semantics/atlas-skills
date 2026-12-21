"""Figures for domain-calling.md, from report 4's saved results.

    packages/cell-positions/.venv/bin/python analyses/thalamus-colocation/r4_discrete.py
    packages/cell-positions/.venv/bin/python analyses/thalamus-colocation/r4_views.py
    packages/cell-positions/.venv/bin/python analyses/thalamus-colocation/domain-calling/dump_steps.py
    uv run --with matplotlib --with numpy python analyses/thalamus-colocation/domain-calling/plot.py

matplotlib is not a cell-positions dependency, so this runs in its own uv
environment. Writes figures/fig1_steps.png to fig4_edge_profiles.png.
"""
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import ListedColormap

A = Path(__file__).resolve().parent.parent
R = A / "results"
HERE = Path(__file__).resolve().parent / "figures"
TYPE = "#2a64c8"
EDGE = "#e0701a"
OTHER = "#c9c9c9"
CCF = "#8a8a8a"
INK = "#222222"
CLASS = {"discrete": "#2a64c8", "graded": "#c99a1e", "broad": "#9a9a9a"}
plt.rcParams.update({"font.size": 9, "font.family": "DejaVu Sans", "axes.spines.top": False,
                     "axes.spines.right": False, "savefig.dpi": 200})

disc = json.loads((R / "r4_discrete.json").read_text())
rows = {r["label"]: r for r in disc["rows"]}
views = {v["label"]: v for v in json.loads((R / "r4_views.json").read_text())["views"]}


def scalebar(ax, x1, y1, um=500):
    ax.plot([x1 - um - 80, x1 - 80], [y1 - 80, y1 - 80], color=INK, lw=2, solid_capstyle="butt")
    ax.text(x1 - um / 2 - 80, y1 - 130, f"{um} µm", ha="center", va="bottom", fontsize=7.5)


# Figure 1: the steps, for one type in one section.
st = np.load(R / "domain_steps.npz")
lo, g = st["lo"], float(st["grid"])
txy, axy = st["type_xy"], st["all_xy"]
w0 = txy.min(0) - 500
w1 = txy.max(0) + 500
ext = [lo[0], lo[0] + st["share"].shape[0] * g, lo[1], lo[1] + st["share"].shape[1] * g]


def window(ax):
    ax.set_xlim(w0[0], w1[0])
    ax.set_ylim(w1[1], w0[1])
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    for sp in ax.spines.values():
        sp.set_visible(False)


def img(a):
    # Arrays are [x, y]; imshow wants [row = y, col = x].
    return a.T


inw = np.all((axy >= w0) & (axy <= w1), axis=1)
fig, axs = plt.subplots(1, 4, figsize=(12, 2.9), constrained_layout=True)
ax = axs[0]
ax.scatter(*axy[inw].T, s=0.3, c=OTHER, lw=0, rasterized=True)
ax.scatter(*txy.T, s=2, c=TYPE, lw=0)
ax.set_title("a  Cells in the section", loc="left")
window(ax)
ax = axs[1]
share = np.where(st["tissue"], st["share"], np.nan)
im = ax.imshow(img(share), extent=[ext[0], ext[1], ext[3], ext[2]], cmap="Blues", vmin=0, vmax=1,
               interpolation="nearest")
ax.contour(np.arange(share.shape[0]) * g + lo[0] + g / 2, np.arange(share.shape[1]) * g + lo[1] + g / 2,
           img(np.nan_to_num(share)), levels=[0.5 * float(st["ref"])], colors=EDGE, linewidths=1)
ax.set_title("b  Smoothed share, threshold", loc="left")
window(ax)
cb = fig.colorbar(im, ax=ax, shrink=0.7, pad=0.01)
cb.set_label("type ÷ all cells", fontsize=8)
ax = axs[2]
ax.imshow(img(np.where(st["dom"], 1.0, np.nan)), extent=[ext[0], ext[1], ext[3], ext[2]],
          cmap=ListedColormap(["#fbe3cf"]), interpolation="nearest")
ax.scatter(*axy[inw].T, s=0.3, c=OTHER, lw=0, rasterized=True)
ax.scatter(*txy.T, s=2, c=TYPE, lw=0)
ax.contour(np.arange(share.shape[0]) * g + lo[0] + g / 2, np.arange(share.shape[1]) * g + lo[1] + g / 2,
           img(st["dom"].astype(float)), levels=[0.5], colors=EDGE, linewidths=1.2)
ax.set_title(f"c  Domain: {int(st['n_kept'])} patches kept", loc="left")
window(ax)
ax = axs[3]
d = np.clip(np.where(st["tissue"], st["dist"], np.nan), -300, 300)
im = ax.imshow(img(d), extent=[ext[0], ext[1], ext[3], ext[2]], cmap="RdBu", vmin=-300, vmax=300,
               interpolation="nearest")
ax.scatter(*txy.T, s=1.5, c=INK, lw=0)
ax.set_title("d  Distance from the edge", loc="left")
window(ax)
cb = fig.colorbar(im, ax=ax, shrink=0.7, pad=0.01)
cb.set_label("µm (inside < 0)", fontsize=8)
scalebar(axs[0], w1[0], w1[1])
fig.suptitle(f"{st['label']}, section {str(st['section']).split('.')[-1]}", x=0.01, ha="left", fontsize=10)
fig.savefig(HERE / "fig1_steps.png")
plt.close(fig)

# Figure 2: a gallery of section maps with the domain edge and CCF boundaries.
GALLERY = [("2614 AD Serpinb7 Glut_1", "Discrete, one nucleus on each side"),
           ("2621 PVT-PT Ntrk1 Glut_2", "Discrete, midline nucleus, two patches here"),
           ("2648 TH Prkcd Grin2c Glut_1", "Discrete, across several CCF nuclei"),
           ("0030 L2/3 IT CTX Glut_2", "Discrete but a sheet"),
           ("1160 Astro-NT NN_2", "Broad: domain covers a quarter of tissue"),
           ("1194 Microglia NN_1", "Broad: scattered, small patches only")]
fig, axs = plt.subplots(2, 3, figsize=(11, 7.4), constrained_layout=True)
for ax, (lab, why) in zip(axs.ravel(), GALLERY, strict=True):
    v = views[lab]
    r = rows[lab]
    (x0, y0), (x1, y1) = v["lo"], v["hi"]
    oc = np.array(v["other_cells"])
    ax.scatter(*oc.T, s=0.25, c=OTHER, lw=0, rasterized=True)
    e = np.array(v["ccf"]["edges"])
    if str(v["ccf"]["main"]).endswith("unassigned") and len(e):
        e[:, 2] = 0
    if len(e):
        ax.scatter(e[e[:, 2] == 0, 0], e[e[:, 2] == 0, 1], s=0.6, c=CCF, marker="s", lw=0, rasterized=True)
    tc = np.array(v["type_cells"])
    ax.scatter(*tc.T, s=1.6, c=TYPE, lw=0, rasterized=True)
    if len(e):
        ax.scatter(e[e[:, 2] == 1, 0], e[e[:, 2] == 1, 1], s=1.6, c=INK, marker="s", lw=0, rasterized=True)
    ed = np.array(v["edge"])
    if len(ed):
        ax.scatter(*ed.T, s=0.9, c=EDGE, marker="s", lw=0, rasterized=True)
    placed = []
    for name, lx, ly, main in sorted(v["ccf"]["labels"], key=lambda q: -q[3]):
        if name.endswith("unassigned") or not (x0 < lx < x1 and y0 < ly < y1):
            continue
        if lx > x1 - 800 and ly > y1 - 350:  # the scale bar's corner
            continue
        wx, wy = 60 + 45 * len(name), 110
        if any(abs(lx - px) < (wx + pw) / 2 and abs(ly - py) < (wy + ph) / 2 for px, py, pw, ph in placed):
            continue
        placed.append((lx, ly, wx, wy))
        ax.text(lx, ly, name, ha="center", va="center", fontsize=7.5 if main else 6.5,
                fontweight="bold" if main else "normal", color=INK if main else "#555555",
                bbox={"boxstyle": "square,pad=0.1", "fc": "white", "ec": "none", "alpha": 0.75})
    ax.set_xlim(x0, x1)
    ax.set_ylim(y1, y0)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    for sp in ax.spines.values():
        sp.set_visible(False)
    scalebar(ax, x1, y1)
    c = "unbounded" if r["contrast_unbounded"] else f"{r['contrast']:,.0f}"
    ax.set_title(f"{lab}\n{why}", loc="left", fontsize=8.5)
    ax.text(0.0, -0.02, f"{r['kind']} · in domain {r['frac_in_domain']:.2f} · tissue {r['domain_tissue_frac']:.3f}"
            f" · contrast {c}\nelongation {r['elongation']} · purity {r['domain_purity']}",
            transform=ax.transAxes, va="top", fontsize=7.5, color="#444444")
handles = [plt.Line2D([], [], ls="", marker="o", ms=4, color=TYPE, label="type's cells"),
           plt.Line2D([], [], ls="", marker="o", ms=4, color=OTHER, label="other cells"),
           plt.Line2D([], [], ls="", marker="s", ms=4, color=EDGE, label="type's domain edge"),
           plt.Line2D([], [], ls="", marker="s", ms=4, color=INK, label="main CCF structure's boundary"),
           plt.Line2D([], [], ls="", marker="s", ms=4, color=CCF, label="other CCF boundaries")]
fig.legend(handles=handles, loc="outside lower center", ncol=5, frameon=False)
fig.savefig(HERE / "fig2_gallery.png")
plt.close(fig)

# Figure 3: contrast and drop-off across all types.
allr = disc["rows"]
fig, axs = plt.subplots(1, 2, figsize=(10, 3.4), constrained_layout=True)
ax = axs[0]
bins = np.linspace(0, 6.5, 27)
bottom = np.zeros(len(bins) - 1)
for k in ("discrete", "graded", "broad"):
    v = [np.log10(r["contrast"]) for r in allr if r["kind"] == k and r["contrast"]]
    h, _ = np.histogram(v, bins)
    ax.bar(bins[:-1], h, width=np.diff(bins), bottom=bottom, align="edge", color=CLASS[k], label=k,
           edgecolor="white", linewidth=0.5)
    bottom += h
for x, lab, yf in ((np.log10(5), "broad below 5", 0.95), (np.log10(20), "discrete needs 20", 0.82)):
    ax.axvline(x, color=INK, lw=0.8, ls="--")
    ax.text(x + 0.05, bottom.max() * yf, lab, fontsize=7.5, va="top")
nun = sum(r["contrast_unbounded"] for r in allr)
ax.set_xticks(range(7), ["1", "10", "100", "1k", "10k", "100k", "1M"])
ax.set_xlabel("contrast (share inside ÷ share beyond 200 µm), log scale")
ax.set_ylabel("types")
ax.set_title(f"a  Contrast, {len(allr) - nun} types ({nun} more unbounded, not shown)", loc="left")
ax.set_ylim(0, bottom.max() * 1.08)
ax.legend(frameon=False, fontsize=8)
ax = axs[1]
vals = [r["drop_to_10pct_um"] for r in allr if r["kind"] == "discrete" and r["drop_to_10pct_um"] is not None]
u, c = np.unique(vals, return_counts=True)
ax.bar([f"{int(x)}–{int(x) + 25}" for x in u], c, color=CLASS["discrete"], edgecolor="white")  # noqa: RUF001
ax.set_xlabel("distance bin where the share first falls below 10% of inside (µm)")
ax.set_ylabel("discrete types")
ax.set_title("b  Drop-off falls in the first 25–50 µm", loc="left")  # noqa: RUF001
ax.text(0.98, 0.95, "bin width 25 µm\nsmoothing σ = 50 µm", transform=ax.transAxes,  # noqa: RUF001
        ha="right", va="top", fontsize=7.5, color="#444444")
fig.savefig(HERE / "fig3_contrast_drop.png")
plt.close(fig)

# Figure 4: edge profiles.
E = np.array(disc["rows"][0]["profile"]["edges_um"])
mid = (E[:-1] + E[1:]) / 2
zero = int(np.searchsorted(E, 0))
PROF = [("2614 AD Serpinb7 Glut_1", "#2a64c8"), ("2586 MH Tac2 Glut_2", "#4fa3e0"),
        ("1604 RT-ZI Gnb3 Gaba_5", "#1f8a70"), ("2648 TH Prkcd Grin2c Glut_1", "#c99a1e"),
        ("0872 SCsg Gabrr2 Gaba_1", "#b05a9a"), ("1194 Microglia NN_1", "#7a7a7a")]
fig, ax = plt.subplots(figsize=(7, 3.6), constrained_layout=True)
for lab, col in PROF:
    p = rows[lab]["profile"]
    sh = np.array([np.nan if s is None else s for s in p["share"]], dtype=float)[1:-1]
    nt, na = np.array(p["n_type"]), np.array(p["n_all"])
    inside = nt[: zero + 1].sum() / max(na[: zero + 1].sum(), 1)
    ax.plot(mid, sh / inside, marker="o", ms=3, lw=1.5, color=col, label=f"{lab} ({rows[lab]['kind']})")
ax.axvline(0, color=INK, lw=0.8)
ax.axhline(0.1, color=INK, lw=0.6, ls=":")
ax.text(1900, 0.12, "10% of inside", ha="right", fontsize=7.5)
ax.axvspan(0, 50, color="#eeeeee", zorder=0)
ax.text(25, 1.75, "σ", ha="center", fontsize=8)  # noqa: RUF001
ax.set_xscale("symlog", linthresh=100)
ax.set_xticks([-300, -100, 0, 100, 200, 400, 1000, 2000], ["−300", "−100", "edge", "100", "200", "400", "1000", "2000"])  # noqa: RUF001
ax.set_ylim(0, 1.9)
ax.set_xlabel("distance from the domain edge (µm; inside negative)")
ax.set_ylabel("type share ÷ share inside")
ax.legend(frameon=False, fontsize=7, loc="upper right")
fig.savefig(HERE / "fig4_edge_profiles.png")
plt.close(fig)
print("ok")
