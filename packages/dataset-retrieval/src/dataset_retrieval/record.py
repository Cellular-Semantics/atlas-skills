"""Schemas for what the CLI prints and for the record the skill writes.

`validate(obj, name)` returns human-readable problems (empty when valid); the CLI
validates every output against its schema before printing. Shape only: whether the
chosen files exist in the deposit, whether `qc.kind` matches the real matrix and
whether the reasons are right are not checked here.
"""

from __future__ import annotations

import json
from functools import cache
from importlib import resources
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

RECORD_SUFFIX = ".retrieval.json"
NAMES = ("listing", "qc", "preflight", "fetch", "load", "blocker", "retrieval")
# Schema name per subcommand; a blocker is validated against "blocker".
COMMAND_SCHEMAS = {
    "list-files": "listing",
    "qc": "qc",
    "preflight": "preflight",
    "fetch": "fetch",
    "load": "load",
}


class OutputSchemaError(RuntimeError):
    """The CLI built an output that does not match its own schema. A bug, never user error."""


@cache
def schema(name: str = "retrieval") -> dict:
    if name == "record":
        name = "retrieval"
    if name not in NAMES:
        raise KeyError(f"unknown schema {name!r}; one of {', '.join(NAMES)}")
    text = (
        resources.files("dataset_retrieval").joinpath(f"schemas/{name}.schema.json").read_text()
    )
    return json.loads(text)


def _where(path: list) -> str:
    out = ""
    for p in path:
        out += f"[{p}]" if isinstance(p, int) else f".{p}"
    return out.lstrip(".") or "(record)"


def _message(err) -> str:
    v = err.validator
    if v == "not":
        return "must be absent for this status"
    if v == "minItems" and err.validator_value == 1:
        return "must not be empty for this status"
    if v == "required" and "allOf" in err.absolute_schema_path:
        return err.message.replace("is a required property", "is required for this status")
    if v == "enum":
        return f"{err.instance!r} is not one of {err.validator_value}"
    return err.message


def validate(obj: Any, name: str = "retrieval") -> list[str]:
    """Schema problems, one line each, in document order. Empty when valid."""
    validator = Draft202012Validator(schema(name))
    errors = sorted(
        validator.iter_errors(obj),
        key=lambda e: [
            (0, p, "") if isinstance(p, int) else (1, 0, str(p)) for p in e.absolute_path
        ],
    )
    seen: set[str] = set()
    out: list[str] = []
    for e in errors:
        line = f"{_where(list(e.absolute_path))}: {_message(e)}"
        if line not in seen:
            seen.add(line)
            out.append(line)
    return out


def check_output(obj: Any, name: str) -> None:
    """Raise OutputSchemaError if `obj` (already JSON-safe) does not match schema `name`."""
    problems = validate(obj, name)
    if problems:
        raise OutputSchemaError(
            f"internal error: output does not match the {name} schema: "
            + "; ".join(problems[:5])
        )


def load(path: Path) -> Any:
    """Parse a record file. Raises ``ValueError`` on bad JSON."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path}: not JSON ({exc})") from exc
