from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from options_research_terminal.chain import enrich_chain
from options_research_terminal.liquidity import score_chain

SAMPLE_CHAIN = Path(__file__).resolve().parent.parent / "examples" / "sample_chain.csv"


@pytest.fixture
def sample_chain_path() -> Path:
    return SAMPLE_CHAIN


@pytest.fixture(scope="session")
def scored_sample() -> pd.DataFrame:
    return score_chain(enrich_chain(pd.read_csv(SAMPLE_CHAIN)))


def contract(**overrides) -> dict:
    """A liquid, already-analyzed contract. ``mid`` and ``spread_pct`` follow bid/ask unless overridden."""
    row = {
        "underlying_symbol": "TEST",
        "underlying_price": 100.0,
        "contract_symbol": "C100",
        "expiration": "2027-02-19",
        "dte": 30,
        "strike": 100.0,
        "option_type": "call",
        "bid": 4.9,
        "ask": 5.1,
        "open_interest": 1000,
        "volume": 100,
        "liquidity_score": 90.0,
        "delta_calc": 0.5,
        "theta_calc": -0.05,
        "vega_calc": 0.1,
    }
    row.update(overrides)
    mid = (row["bid"] + row["ask"]) / 2
    row.setdefault("mid", mid)
    row.setdefault("spread_pct", (row["ask"] - row["bid"]) / mid)
    return row
