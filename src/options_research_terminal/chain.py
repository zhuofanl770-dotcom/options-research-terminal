"""Enrich a raw option chain with mid prices, spreads, implied volatility and Greeks.

Greeks come from vollib's analytical Black-Scholes-Merton formulas, in these units:

* delta and gamma: per $1 move in the underlying
* theta: per calendar day
* vega: per 1 volatility point (0.01)
* rho: per 1 percentage point of the risk-free rate

The model prices European options. Listed US equity options are American, so treat the
results as approximations, especially for deep in-the-money puts and for calls ahead of
a dividend.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from vollib.black_scholes_merton.greeks.analytical import delta, gamma, rho, theta, vega
from vollib.black_scholes_merton.implied_volatility import implied_volatility

from options_research_terminal._utils import to_float

DEFAULT_RISK_FREE_RATE = 0.045
DEFAULT_DIVIDEND_YIELD = 0.0


def option_flag(option_type: object) -> str:
    """Map ``call``/``put`` (or ``c``/``p``) to vollib's ``"c"``/``"p"`` flag."""
    text = str(option_type).lower()
    if text.startswith("c"):
        return "c"
    if text.startswith("p"):
        return "p"
    raise ValueError(f"Unsupported option_type: {option_type}")


def market_mid(row: pd.Series) -> float:
    """Midpoint of a two-sided quote; otherwise the ask, then the bid, then the last trade."""
    bid = to_float(row.get("bid"), 0.0)
    ask = to_float(row.get("ask"), 0.0)
    if bid > 0 and ask > 0 and ask >= bid:
        return (bid + ask) / 2
    if ask > 0:
        return ask
    if bid > 0:
        return bid
    return to_float(row.get("last_trade_price"))


def enrich_chain(
    df: pd.DataFrame,
    risk_free_rate: float = DEFAULT_RISK_FREE_RATE,
    dividend_yield: float = DEFAULT_DIVIDEND_YIELD,
    min_dte: int = 1,
    max_dte: int = 90,
    min_open_interest: int = 1,
) -> pd.DataFrame:
    """Filter a chain by days to expiry and open interest, then add pricing columns.

    Expects the columns ``options-research-terminal fetch`` writes (the same names OpenBB uses):
    ``underlying_price``, ``strike``, ``dte``, ``option_type``, ``bid``, ``ask``,
    ``last_trade_price``, ``open_interest`` and optionally ``implied_volatility``.

    The provider's implied volatility is used when it is positive; otherwise IV is
    solved from the mid price.
    """
    rows = []
    for _, row in df.iterrows():
        dte_value = to_float(row.get("dte"))
        if np.isnan(dte_value):
            continue
        dte = int(dte_value)
        oi = int(to_float(row.get("open_interest"), 0.0))
        if dte < min_dte or dte > max_dte or oi < min_open_interest:
            continue

        spot = to_float(row.get("underlying_price"))
        strike = to_float(row.get("strike"))
        t = max(dte / 365.0, 1 / 365.0)
        flag = option_flag(row["option_type"])
        mid = market_mid(row)
        spread = to_float(row.get("ask"), 0.0) - to_float(row.get("bid"), 0.0)
        spread_pct = spread / mid if mid > 0 else np.nan

        provider_iv = to_float(row.get("implied_volatility"))
        iv_mid = np.nan
        if mid > 0 and spot > 0 and strike > 0 and dte > 0:
            try:
                iv_mid = implied_volatility(mid, spot, strike, t, risk_free_rate, dividend_yield, flag)
            except Exception:
                iv_mid = np.nan

        iv = provider_iv if provider_iv > 0 else iv_mid
        greek_delta = greek_gamma = greek_theta = greek_vega = greek_rho = np.nan
        if iv > 0 and spot > 0 and strike > 0:
            try:
                greek_delta = delta(flag, spot, strike, t, risk_free_rate, iv, dividend_yield)
                greek_gamma = gamma(flag, spot, strike, t, risk_free_rate, iv, dividend_yield)
                greek_theta = theta(flag, spot, strike, t, risk_free_rate, iv, dividend_yield)
                greek_vega = vega(flag, spot, strike, t, risk_free_rate, iv, dividend_yield)
                greek_rho = rho(flag, spot, strike, t, risk_free_rate, iv, dividend_yield)
            except Exception:
                pass

        out = row.to_dict()
        out.update(
            {
                "mid": mid,
                "spread": spread,
                "spread_pct": spread_pct,
                "iv_provider": provider_iv,
                "iv_mid": iv_mid,
                "iv_used": iv,
                "delta_calc": greek_delta,
                "gamma_calc": greek_gamma,
                "theta_calc": greek_theta,
                "vega_calc": greek_vega,
                # Kept as "rho" (not "rho_calc") for compatibility with earlier output.
                # It replaces any rho column the provider supplied.
                "rho": greek_rho,
                "moneyness": strike / spot if spot > 0 else np.nan,
            },
        )
        rows.append(out)

    enriched = pd.DataFrame(rows)
    if not enriched.empty:
        enriched = enriched.sort_values(["expiration", "option_type", "strike"])
    return enriched
