"""The result record every field mapper produces.

Lives on its own because every mapper returns one and nothing should have to
import a retrieval module to say "no term, here is why".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Match:
    """One string's outcome. ``term_id is None`` is a legitimate, common result."""

    raw: str
    term_id: str | None = None
    term_name: str | None = None
    rule: str = "unmatched"
    match_type: str | None = None
    candidates: list[dict[str, Any]] = field(default_factory=list)
    rationale: str = ""
    needs_review: bool = False
    flags: list[str] = field(default_factory=list)

    @property
    def assigned(self) -> bool:
        return self.term_id is not None

    def to_dict(self) -> dict[str, Any]:
        return {
            "raw": self.raw,
            "term_id": self.term_id,
            "term_name": self.term_name,
            "rule": self.rule,
            "match_type": self.match_type,
            "candidates": self.candidates,
            "rationale": self.rationale,
            "needs_review": self.needs_review,
            "flags": self.flags,
        }
