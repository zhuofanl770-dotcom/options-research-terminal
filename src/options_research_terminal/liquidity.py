"""Score how tradable each contract is, from spread, open interest, volume and price."""

from __future__ import annotations

import numpy as np
import pandas as pd

from options_research_terminal._utils import to_float


def _clip01(value: float) -> float:
    return max(0.0, min(1.0, value))


def score_chain(
    df: pd.DataFrame,
    max_good_spread_pct: float = 0.15,
    oi_target: int = 2000,
    volume_target: int = 500,
    min_good_mid: float = 0.25,
) -> pd.DataFrame:
    """Add ``has_two_sided_market``, ``liquidity_score`` (0-100) and ``liquidity_bucket``.

    The score is a weighted blend: spread 38%, open interest 24%, volume 18%,
    premium size 12% and two-sided quote 8%. Buckets: excellent >= 80, good >= 65,
    usable >= 45, otherwise poor.
    """
    scored = df.copy()

    scores = []
    buckets = []
    two_sided = []
    for _, row in scored.iterrows():
        mid = to_float(row.get("mid"), 0.0)
        bid = to_float(row.get("bid"), 0.0)
        ask = to_float(row.get("ask"), 0.0)
        spread_pct = to_float(row.get("spread_pct"), 1.0)
        oi = to_float(row.get("open_interest"), 0.0)
        volume = to_float(row.get("volume"), 0.0)

        has_two_sided_market = bid > 0 and ask > 0 and ask >= bid
        two_sided.append(has_two_sided_market)

        spread_score = 1.0 - _clip01(spread_pct / max_good_spread_pct)
        oi_score = _clip01(np.log1p(oi) / np.log1p(max(oi_target, 1)))
        volume_score = _clip01(np.log1p(volume) / np.log1p(max(volume_target, 1)))
        mid_score = _clip01(mid / max(min_good_mid, 0.01))
        market_score = 1.0 if has_two_sided_market else 0.35

        score = (
            0.38 * spread_score + 0.24 * oi_score + 0.18 * volume_score + 0.12 * mid_score + 0.08 * market_score
        ) * 100
        scores.append(round(score, 2))

        if score >= 80:
            bucket = "excellent"
        elif score >= 65:
            bucket = "good"
        elif score >= 45:
            bucket = "usable"
        else:
            bucket = "poor"
        buckets.append(bucket)

    scored["has_two_sided_market"] = two_sided
    scored["liquidity_score"] = scores
    scored["liquidity_bucket"] = buckets
    return scored


def filter_liquid(
    df: pd.DataFrame,
    min_score: float = 55,
    max_spread_pct: float = 0.2,
    min_mid: float = 0.05,
    min_open_interest: int = 1,
    min_volume: int = 0,
) -> pd.DataFrame:
    """Keep scored contracts that pass every liquidity threshold."""
    out = df.copy()
    return out[
        (out["liquidity_score"] >= min_score)
        & (out["spread_pct"].fillna(1.0) <= max_spread_pct)
        & (out["mid"].fillna(0.0) >= min_mid)
        & (out["open_interest"].fillna(0).astype(float) >= min_open_interest)
        & (out["volume"].fillna(0).astype(float) >= min_volume)
    ].copy()
