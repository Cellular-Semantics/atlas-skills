"""The JSON shapes `h5ad-obs` prints on stdout, and a check against them.

Four outputs, one schema each: the read summary (`summary`), `--list-columns`
(`columns`), `--profile json` (`profile`) and the `--check` verdict (`check`). The CLI validates every one before
printing it, so a shape change cannot ship without the schema changing with it.

The obs *table* the read writes is passthrough and has no schema: it is the
file's obs, column for column. Its floor is stated in the README.
"""
from __future__ import annotations

import json
from functools import cache
from importlib import resources
from typing import Any

from jsonschema import Draft202012Validator

NAMES = ("summary", "columns", "profile", "check")


class OutputSchemaError(RuntimeError):
    """The CLI built an output that does not match its own schema. A bug, never user error."""


@cache
def schema(name: str) -> dict:
    if name not in NAMES:
        raise KeyError(f"unknown schema {name!r}; one of {', '.join(NAMES)}")
    text = resources.files("h5ad_obs").joinpath(f"schemas/{name}.schema.json").read_text()
    return json.loads(text)


def _where(path) -> str:
    out = ""
    for p in path:
        out += f"[{p}]" if isinstance(p, int) else f".{p}"
    return out.lstrip(".") or "(top level)"


def validate(obj: Any, name: str) -> list[str]:
    """Schema problems, one line each, in document order. Empty when valid."""
    validator = Draft202012Validator(schema(name))
    errors = sorted(validator.iter_errors(obj), key=lambda e: [str(p) for p in e.absolute_path])
    seen: list[str] = []
    for e in errors:
        line = f"{_where(e.absolute_path)}: {e.message}"
        if line not in seen:
            seen.append(line)
    return seen


def check_output(obj: Any, name: str) -> Any:
    """`obj` made JSON-safe and checked against schema `name`; raises on a mismatch."""
    safe = json.loads(json.dumps(obj, default=str))
    problems = validate(safe, name)
    if problems:
        raise OutputSchemaError(
            f"internal error: output does not match the {name} schema: " + "; ".join(problems[:5]))
    return safe
