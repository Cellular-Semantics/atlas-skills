"""Per-cell spatial tables → one AnnData layout, checked, and co-location scores.

The contract: a conversion spec (JSON, written by the convert-cell-positions
skill or by hand) says what each source column means. Everything after that,
the conversion, the validator, and the scores, is deterministic and lives here.
"""

__version__ = "0.1.0"

__all__ = ["__version__"]
