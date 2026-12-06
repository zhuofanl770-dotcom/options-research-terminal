from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest
from vollib.black_scholes_merton import black_scholes_merton

from options_research_terminal.chain import enrich_chain, market_mid, option_flag


def raw(**overrides) -> dict:
    row = {
        "underlying_symbol": "TEST",
        "underlying_price": 100.0,
        "contract_symbol": "TEST270219C00105000",
        "expiration": "2027-02-19",
        "dte": 30,
        "strike": 105.0,
        "option_type": "call",
        "open_interest": 500,
        "volume": 50,
        "last_trade_price": 1.0,
        "bid": 0.95,
        "ask": 1.05,
        "implied_volatility": np.nan,
    }
    row.update(overrides)
    return row


@pytest.mark.parametrize(
    ("quote", "expected"),
    [
        ({"bid": 1.0, "ask": 1.2}, 1.1),
        ({"bid": 0.0, "ask": 1.2}, 1.2),
        ({"bid": 1.0, "ask": 0.0}, 1.0),
        ({"bid": np.nan, "ask": np.nan, "last_trade_price": 0.7}, 0.7),
        ({"bid": 1.3, "ask": 1.2}, 1.2),  # crossed quote: fall back to the ask
    ],
)
def test_market_mid(quote, expected):
    assert market_mid(pd.Series(quote)) == pytest.approx(expected)


def test_market_mid_without_any_price_is_nan():
    assert math.isnan(market_mid(pd.Series({"bid": np.nan, "ask": None})))


def test_option_flag():
    assert option_flag("Call") == "c"
    assert option_flag("p") == "p"
    with pytest.raises(ValueError):
        option_flag("straddle")


def test_implied_vol_solved_from_mid_when_provider_iv_missing():
    price = black_scholes_merton("c", 100.0, 105.0, 30 / 365, 0.045, 0.30, 0.0)
    df = pd.DataFrame([raw(bid=price, ask=price)])

    out = enrich_chain(df, risk_free_rate=0.045).iloc[0]

    assert out["iv_mid"] == pytest.approx(0.30, abs=1e-6)
    assert out["iv_used"] == out["iv_mid"]
    assert 0 < out["delta_calc"] < 1
    assert out["theta_calc"] < 0
    assert out["moneyness"] == pytest.approx(1.05)


def test_provider_iv_is_preferred():
    out = enrich_chain(pd.DataFrame([raw(implied_volatility=0.5)])).iloc[0]
    assert out["iv_used"] == 0.5
    assert out["iv_provider"] == 0.5


def test_missing_open_interest_or_dte_does_not_crash():
    df = pd.DataFrame(
        [
            raw(contract_symbol="OK"),
            raw(contract_symbol="NO_OI", open_interest=np.nan),
            raw(contract_symbol="NO_DTE", dte=np.nan),
        ],
    )

    kept = enrich_chain(df, min_open_interest=1)["contract_symbol"].tolist()
    assert kept == ["OK"]

    kept = enrich_chain(df, min_open_interest=0)["contract_symbol"].tolist()
    assert sorted(kept) == ["NO_OI", "OK"]


def test_dte_window():
    df = pd.DataFrame([raw(contract_symbol=f"D{d}", dte=d) for d in (0, 5, 45, 120)])
    kept = enrich_chain(df, min_dte=1, max_dte=90)["contract_symbol"].tolist()
    assert sorted(kept) == ["D45", "D5"]


def test_empty_chain_returns_empty_frame():
    assert enrich_chain(pd.DataFrame([raw(open_interest=0)])).empty
