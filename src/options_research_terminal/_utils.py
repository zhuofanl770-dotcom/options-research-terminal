"""Small numeric helpers shared across the pipeline."""

from __future__ import annotations

from math import isfinite


def to_float(value: object, default: float = float("nan")) -> float:
    """Convert ``value`` to a finite float, or return ``default``.

    ``None``, blanks, non-numeric text, NaN and infinities all map to ``default``.
    """
    try:
        out = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return out if isfinite(out) else default
