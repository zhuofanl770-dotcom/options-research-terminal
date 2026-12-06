from __future__ import annotations

import pandas as pd

from options_research_terminal.liquidity import filter_liquid, score_chain


def quote(symbol: str, bid: float, ask: float, oi: int = 1000, volume: int = 100) -> dict:
    mid = (bid + ask) / 2 if bid > 0 and ask > 0 else max(bid, ask)
    return {
        "contract_symbol": symbol,
        "bid": bid,
        "ask": ask,
        "mid": mid,
        "spread_pct": (ask - bid) / mid if mid else None,
        "open_interest": oi,
        "volume": volume,
    }


def test_tighter_spread_scores_higher():
    scored = score_chain(pd.DataFrame([quote("tight", 1.00, 1.02), quote("wide", 1.00, 1.30)]))
    score = dict(zip(scored["contract_symbol"], scored["liquidity_score"], strict=True))
    assert score["tight"] > score["wide"]


def test_scores_are_bounded_and_bucketed(scored_sample):
    assert scored_sample["liquidity_score"].between(0, 100).all()
    for score, bucket in zip(scored_sample["liquidity_score"], scored_sample["liquidity_bucket"], strict=True):
        if score >= 80:
            assert bucket == "excellent"
        elif score >= 65:
            assert bucket == "good"
        elif score >= 45:
            assert bucket == "usable"
        else:
            assert bucket == "poor"


def test_one_sided_market_is_flagged():
    scored = score_chain(pd.DataFrame([quote("no_bid", 0.0, 0.05, oi=10, volume=0)]))
    row = scored.iloc[0]
    assert not row["has_two_sided_market"]
    assert row["liquidity_bucket"] == "poor"


def test_filter_liquid_applies_thresholds():
    scored = score_chain(
        pd.DataFrame([quote("good", 2.00, 2.04, oi=5000, volume=900), quote("bad", 0.01, 0.05, oi=2, volume=0)]),
    )
    kept = filter_liquid(scored, min_score=55)["contract_symbol"].tolist()
    assert kept == ["good"]
