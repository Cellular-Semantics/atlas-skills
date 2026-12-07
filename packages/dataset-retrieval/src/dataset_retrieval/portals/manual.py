"""Archives with no scripted access: NeMO and the Brain Image Library. Landing URL only."""

from __future__ import annotations

import re
from typing import Any

from ..common import listing

NEMO_RE = re.compile(r"^(?:nemo:)?(dat|grn|col|sdt|prj|smp)-[a-z0-9]+$", re.IGNORECASE)


def nemo(identifier: str) -> dict[str, Any]:
    ident = identifier.strip()
    if ident.lower().startswith(("http://", "https://")):
        landing = ident
    else:
        landing = f"https://assets.nemoarchive.org/{re.sub(r'^nemo:', '', ident, flags=re.I)}"
    return _manual(ident, "nemo", landing, "NeMO")


def bil(identifier: str) -> dict[str, Any]:
    ident = identifier.strip()
    if ident.lower().startswith(("http://", "https://")):
        landing = ident
    else:
        bid = re.sub(r"^bil:", "", ident, flags=re.I)
        landing = f"https://api.brainimagelibrary.org/web/view?bildid={bid}"
    return _manual(ident, "bil", landing, "the Brain Image Library")


def _manual(ident: str, portal: str, landing: str, label: str) -> dict[str, Any]:
    return listing(
        ident,
        portal,
        "dataset",
        landing,
        [],
        [
            {
                "code": "manual",
                "message": f"{label} has no scripted file listing here; open the landing URL "
                "and download by hand, then pass the local paths to `load`",
            }
        ],
        [],
    )
