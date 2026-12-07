"""Command line: preflight, list-files, fetch, load, qc, validate, schema. Every subcommand prints JSON.

Each result, success or blocker, is checked against its schema before it is printed; a
mismatch raises instead of printing invalid JSON.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__, record
from .common import Blocker, dumps


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="dataset-retrieval",
        description="Get a single-cell dataset to a loaded, quality-checked h5ad. "
        "Prints JSON; blockers are JSON with a `blocker` field and a non-zero exit.",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    pf = sub.add_parser("preflight", help="estimate memory and disk need without loading")
    pf.add_argument("path", help="h5ad, 10x .h5, mtx directory, or any file")
    pf.add_argument(
        "--workdir", default=None, help="directory whose free disk is reported (cwd)"
    )

    ls = sub.add_parser("list-files", help="list the files behind an accession or URL")
    ls.add_argument("identifier", help="GSE, CELLxGENE id/URL, E-MTAB, SCP, ABC, NeMO, URL")

    fe = sub.add_parser("fetch", help="download one file with sha256")
    fe.add_argument("url")
    fe.add_argument("--out", required=True, help="output directory")
    fe.add_argument("--yes", action="store_true", help="download even if large or size unknown")
    fe.add_argument(
        "--max-bytes", type=int, default=2 * 1024**3, help="size gate (default 2 GiB)"
    )

    ld = sub.add_parser("load", help="read inputs into one AnnData and write an h5ad")
    ld.add_argument("paths", nargs="+")
    ld.add_argument("--out", required=True, help="output .h5ad")
    ld.add_argument(
        "--format",
        default="auto",
        choices=["auto", "h5ad", "mtx", "10x_h5", "loom", "csv", "tsv", "rds"],
    )
    ld.add_argument(
        "--genes-in",
        default="auto",
        choices=["rows", "cols", "auto"],
        help="which axis of a dense table or ambiguous matrix holds genes",
    )
    ld.add_argument("--metadata", help="per-cell table (csv/tsv, gz ok) to join onto obs")
    ld.add_argument(
        "--metadata-key", help="table column holding cell ids (default: first column)"
    )
    ld.add_argument(
        "--sum",
        action="store_true",
        help="add inputs of the same cells and genes (exon + intron)",
    )
    ld.add_argument("--sample-names", nargs="+", help="one sample name per input, in order")

    qc = sub.add_parser("qc", help="check what an h5ad holds: counts or normalised, gene ids")
    qc.add_argument("h5ad")

    sc = sub.add_parser("schema", help="print a JSON Schema (default: the retrieval record)")
    grp = sc.add_mutually_exclusive_group()
    for name in record.NAMES:
        flag = "--record" if name == "retrieval" else f"--{name}"
        grp.add_argument(flag, dest="which", action="store_const", const=name)
    sc.set_defaults(which="retrieval")

    va = sub.add_parser(
        "validate",
        help="check a <accession>.retrieval.json against the record schema (offline)",
    )
    va.add_argument("file")
    return p


def _validate_file(path: str) -> int:
    try:
        data = record.load(Path(path))
        problems = record.validate(data, "retrieval")
    except (OSError, ValueError) as exc:
        problems = [str(exc)]
    if problems:
        print(json.dumps({"file": path, "valid": False, "problems": problems}, indent=2))
        return 2
    print(json.dumps({"file": path, "valid": True}, indent=2))
    return 0


def _run(args: argparse.Namespace) -> dict:
    match args.command:
        case "preflight":
            from .preflight import check_resources

            return check_resources(args.path, args.workdir).to_dict()
        case "list-files":
            from .portals import list_files

            return list_files(args.identifier)
        case "fetch":
            from .fetch import fetch

            return fetch(args.url, Path(args.out), yes=args.yes, max_bytes=args.max_bytes)
        case "load":
            from .loaders import load

            return load(
                args.paths,
                args.out,
                fmt=args.format,
                genes_in=args.genes_in,
                metadata=args.metadata,
                metadata_key=args.metadata_key,
                sum_inputs=args.sum,
                sample_names=args.sample_names,
            )
        case "qc":
            from .qc import qc_h5ad

            return qc_h5ad(args.h5ad)
    raise AssertionError(args.command)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "schema":
        print(json.dumps(record.schema(args.which), indent=2))
        return 0
    if args.command == "validate":
        return _validate_file(args.file)
    try:
        result = _run(args)
    except Blocker as b:
        text = dumps(b.to_dict())
        record.check_output(json.loads(text), "blocker")
        print(text)
        return b.exit_code
    text = dumps(result)
    record.check_output(json.loads(text), record.COMMAND_SCHEMAS[args.command])
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
