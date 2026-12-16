import json
from collections import Counter
from pathlib import Path

S = Path(__file__).parent
rows = json.loads((S / "scan_l1.json").read_text())["rows"]
print(Counter(r["category"] for r in rows))
hits = [r for r in rows if r["category"] not in ("disjoint", "not_assessable", "diffuse")]
hits.sort(key=lambda r: -(r["BC_norm"] or 0))
for r in hits:
    regs = ", ".join(f"{x['region']} {x['shared']:.2f}" for x in r.get("top_shared_regions", []))
    print(f"{r['category']:8} {r['label_b']:34} n={r['n_b']:6} scale={r['scale_um']:4.0f} "
          f"a_in_b={r['norm_contain_a_in_b']} b_in_a={r['norm_contain_b_in_a']} BCn={r['BC_norm']} | {regs}")
