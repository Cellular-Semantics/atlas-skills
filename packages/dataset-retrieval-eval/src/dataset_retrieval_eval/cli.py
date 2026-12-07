"""``dataset-retrieval-eval info`` and ``dataset-retrieval-eval cases``."""

from __future__ import annotations

import argparse
import json
import sys

from . import __version__, data


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dataset-retrieval-eval", description=__doc__)
    parser.add_argument("--version", action="version", version=f"dataset-retrieval-eval {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("info", help="Provenance and size of each set")
    cases = sub.add_parser("cases", help="Print a tier's cases as JSON lines")
    cases.add_argument("--set", choices=data.SETS, default="retrieval")
    cases.add_argument("--tier", default="l4")
    args = parser.parse_args(argv)

    if args.command == "info":
        out = {}
        for name in data.SETS:
            src = data.source(name)
            out[name] = {
                "snapshot_date": src["snapshot_date"],
                "n_cases": src["n_cases"],
                "tiers": {t: len(v["ids"]) for t, v in data.tiers(name).items()},
                "licence": src["licence"],
            }
        json.dump(out, sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0
    for case in data.tier_cases(args.set, args.tier).values():
        sys.stdout.write(json.dumps(case, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
