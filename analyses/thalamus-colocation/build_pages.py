"""Build the three report pages from results/ into pages/.

    python3 analyses/thalamus-colocation/build_pages.py

Each page is a template in pages_src/ with base.css and its data inlined, so
the page is one self-contained file.
"""

from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
RES, SRC, OUT = HERE / "results", HERE / "pages_src", HERE / "pages"
NAMES = {"yao2023-wmb-merfish": "Yao 2023", "zhuang-abca-1": "Zhuang ABCA-1"}
KEEP_ROW = ("type", "label", "structure", "n_in", "n_type", "frac_type", "share_of_structure", "enrichment",
            "frac_group", "frac_region", "main_region", "category", "neuronal")


def load(name):
    return json.loads((RES / name).read_text())


def r1():
    data = {"names": NAMES, "datasets": {}, "compare": {}}
    for ds in NAMES:
        data["datasets"][ds] = {}
        for lv in ("supertype", "cluster"):
            c = load(f"r1_census.{ds}.{lv}.json")
            data["datasets"][ds][lv] = {
                "profile_id": c["profile_id"], "tool_version": c["tool_version"],
                "structures": c["structures"], "groups": c["groups"],
                "rows": [{k: r[k] for k in KEEP_ROW} for r in c["rows"]],
                "tree": {k: c["tree"][k] for k in ("structures", "left_out", "linkage", "order", "similarity", "min_neurons")}}
    for lv in ("supertype", "cluster"):
        data["compare"][lv] = load(f"r1_compare.{lv}.json")
    return data


def r2():
    d = load("r2_nuclei.json")
    d["names"] = NAMES
    return d


def r3():
    d = load("r3_modules.json")
    d["names"] = NAMES
    return d


def r4():
    d = load("r4_discrete.json")
    for r in d["rows"]:
        r.pop("_maps", None)
    return {"discrete": d, "views": load("r4_views.json")}


def r6():
    return {"nesting": load("r6_nesting.json"), "views": load("r6_views.json")}


def main():
    OUT.mkdir(exist_ok=True)
    css = (SRC / "base.css").read_text()
    for name, fn in (("r1", r1), ("r2", r2), ("r3", r3), ("r4", r4), ("r6", r6)):
        src = SRC / f"{name}.html"
        if not src.exists():
            continue
        page = src.read_text().replace("/*CSS*/", css).replace(
            "/*DATA*/", json.dumps(fn(), separators=(",", ":")).replace("</", "<\\/"))
        (OUT / f"{name}.html").write_text(page)
        print(name, f"{len(page) / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
