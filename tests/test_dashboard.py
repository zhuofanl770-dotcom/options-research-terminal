from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from options_research_terminal.dashboard import build_dashboard, parse_legs, structure_payoff
from options_research_terminal.structures import analyze_structures


def test_parse_legs():
    assert parse_legs("BUY 1 AAPL260619C00300000 | SELL 2 BRK.B260619C00500000") == [
        ("BUY", 1, "AAPL260619C00300000"),
        ("SELL", 2, "BRK.B260619C00500000"),
    ]


def test_call_debit_spread_payoff_at_expiry():
    chain_by_symbol = {
        "C100": pd.Series({"strike": 100.0, "option_type": "call", "bid": 4.9, "ask": 5.1}),
        "C105": pd.Series({"strike": 105.0, "option_type": "call", "bid": 2.4, "ask": 2.6}),
    }
    structure = pd.Series({"legs": "BUY 1 C100 | SELL 1 C105"})
    prices = np.array([90.0, 102.7, 120.0])

    payoff = structure_payoff(structure, chain_by_symbol, prices)

    assert payoff == pytest.approx([-2.7, 0.0, 2.3])


def test_long_put_payoff():
    chain_by_symbol = {"P100": pd.Series({"strike": 100.0, "option_type": "put", "bid": 3.9, "ask": 4.1})}
    payoff = structure_payoff(pd.Series({"legs": "BUY 1 P100"}), chain_by_symbol, np.array([80.0, 100.0, 110.0]))
    assert payoff == pytest.approx([20 - 4.1, -4.1, -4.1])


def test_build_dashboard(scored_sample):
    fig = build_dashboard(scored_sample, analyze_structures(scored_sample), top_n=4)
    names = {trace.name for trace in fig.data}
    assert {"call IV", "put IV", "liquidity"} <= names
    assert "DEMO" in fig.layout.title.text


def test_build_dashboard_without_structures(scored_sample):
    fig = build_dashboard(scored_sample, pd.DataFrame())
    assert len(fig.data) == 3
