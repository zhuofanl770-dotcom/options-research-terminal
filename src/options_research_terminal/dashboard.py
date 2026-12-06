"""Interactive Plotly dashboard: IV by strike, liquidity map, structure scatter and expiry payoffs."""

from __future__ import annotations

import re

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from options_research_terminal._utils import to_float
from options_research_terminal.liquidity import score_chain

DEFAULT_FOCUS_TYPES = ["call_debit_spread", "put_credit_spread", "long_straddle", "long_strangle"]

LEG_RE = re.compile(r"(BUY|SELL)\s+(\d+)\s+(\S+)")


def _num(value: object) -> float:
    return to_float(value, 0.0)


def parse_legs(legs: str) -> list[tuple[str, int, str]]:
    """Parse a ``legs`` string such as ``"BUY 1 X | SELL 1 Y"`` into (side, qty, symbol) tuples."""
    return [(side, int(qty), symbol) for side, qty, symbol in LEG_RE.findall(str(legs))]


def _contract_payoff(row: pd.Series, prices: np.ndarray) -> np.ndarray:
    strike = _num(row["strike"])
    option_type = str(row["option_type"]).lower()
    if option_type.startswith("call"):
        return np.maximum(prices - strike, 0.0)
    return np.maximum(strike - prices, 0.0)


def structure_payoff(structure: pd.Series, chain_by_symbol: dict[str, pd.Series], prices: np.ndarray) -> np.ndarray:
    """Per-share profit or loss at expiry across ``prices``, buying at the ask and selling at the bid.

    Calendars are valued as if both legs expired together, so their curves are only indicative.
    """
    payoff = np.zeros_like(prices, dtype=float)
    net_premium = 0.0
    for side, qty, symbol in parse_legs(structure["legs"]):
        if symbol not in chain_by_symbol:
            continue
        row = chain_by_symbol[symbol]
        sign = 1 if side == "BUY" else -1
        premium = _num(row["ask"] if side == "BUY" else row["bid"])
        payoff += sign * qty * _contract_payoff(row, prices)
        net_premium += sign * qty * premium
    return payoff - net_premium


def _add_chain_iv(fig: go.Figure, chain: pd.DataFrame, row: int, col: int) -> None:
    for option_type, marker in [("call", "circle"), ("put", "x")]:
        subset = chain[chain["option_type"].str.lower().str.startswith(option_type)]
        if subset.empty:
            continue
        fig.add_trace(
            go.Scatter(
                x=subset["strike"],
                y=subset["iv_used"],
                mode="markers",
                name=f"{option_type} IV",
                marker={
                    "size": np.clip(subset["liquidity_score"].fillna(40) / 5, 6, 18),
                    "symbol": marker,
                    "opacity": 0.72,
                },
                text=subset["contract_symbol"],
                customdata=np.stack(
                    [
                        subset["expiration"],
                        subset["dte"],
                        subset["delta_calc"],
                        subset["mid"],
                        subset["liquidity_score"],
                    ],
                    axis=-1,
                ),
                hovertemplate=(
                    "%{text}<br>"
                    "exp=%{customdata[0]} dte=%{customdata[1]}<br>"
                    "strike=%{x}<br>"
                    "iv=%{y:.2%}<br>"
                    "delta=%{customdata[2]:.3f}<br>"
                    "mid=%{customdata[3]:.2f}<br>"
                    "liq=%{customdata[4]:.1f}<extra></extra>"
                ),
            ),
            row=row,
            col=col,
        )


def _add_liquidity(fig: go.Figure, chain: pd.DataFrame, row: int, col: int) -> None:
    fig.add_trace(
        go.Scatter(
            x=chain["delta_calc"],
            y=chain["spread_pct"],
            mode="markers",
            name="liquidity",
            marker={
                "size": np.clip(np.log1p(chain["open_interest"].fillna(0)) * 2.5, 5, 18),
                "color": chain["liquidity_score"],
                "colorscale": "Viridis",
                "showscale": True,
                "colorbar": {"title": "liq"},
                "opacity": 0.74,
            },
            text=chain["contract_symbol"],
            customdata=np.stack(
                [
                    chain["strike"],
                    chain["expiration"],
                    chain["mid"],
                    chain["open_interest"],
                    chain["volume"],
                ],
                axis=-1,
            ),
            hovertemplate=(
                "%{text}<br>"
                "strike=%{customdata[0]} exp=%{customdata[1]}<br>"
                "delta=%{x:.3f}<br>"
                "spread=%{y:.2%}<br>"
                "mid=%{customdata[2]:.2f}<br>"
                "oi=%{customdata[3]} vol=%{customdata[4]}<extra></extra>"
            ),
        ),
        row=row,
        col=col,
    )


def _add_structure_scatter(fig: go.Figure, structures: pd.DataFrame, row: int, col: int) -> None:
    if structures.empty:
        return
    for structure_type in structures["structure_type"].dropna().unique():
        subset = structures[structures["structure_type"] == structure_type].head(300)
        fig.add_trace(
            go.Scatter(
                x=subset["max_loss"],
                y=subset["max_profit"].replace(np.inf, np.nan),
                mode="markers",
                name=structure_type,
                marker={
                    "size": np.clip(subset["avg_liquidity_score"].fillna(50) / 6, 5, 18),
                    "opacity": 0.7,
                },
                text=subset["legs"],
                customdata=np.stack(
                    [
                        subset["expiration"],
                        subset["dte"],
                        subset["reward_risk"],
                        subset["candidate_score"],
                    ],
                    axis=-1,
                ),
                hovertemplate=(
                    "%{text}<br>"
                    "exp=%{customdata[0]} dte=%{customdata[1]}<br>"
                    "max_loss=%{x:.2f} max_profit=%{y:.2f}<br>"
                    "rr=%{customdata[2]:.2f} score=%{customdata[3]:.1f}<extra></extra>"
                ),
            ),
            row=row,
            col=col,
        )


def _add_payoffs(
    fig: go.Figure,
    chain: pd.DataFrame,
    structures: pd.DataFrame,
    row: int,
    col: int,
    top_n: int,
    focus_types: list[str],
) -> None:
    if structures.empty:
        return
    spot = _num(chain["underlying_price"].dropna().iloc[0])
    strikes = chain["strike"].dropna().astype(float)
    low = max(1.0, min(strikes.min(), spot) * 0.88)
    high = max(strikes.max(), spot) * 1.12
    prices = np.linspace(low, high, 250)
    chain_by_symbol = {str(contract["contract_symbol"]): contract for _, contract in chain.iterrows()}

    subset = structures.copy()
    if focus_types:
        subset = subset[subset["structure_type"].isin(focus_types)]
    subset = subset.sort_values(["candidate_score", "avg_liquidity_score"], ascending=False).head(top_n)

    for _, structure in subset.iterrows():
        payoff = structure_payoff(structure, chain_by_symbol, prices) * 100
        label = f"{structure['structure_type']} {structure['expiration']}"
        fig.add_trace(
            go.Scatter(
                x=prices,
                y=payoff,
                mode="lines",
                name=label,
                text=[structure["legs"]] * len(prices),
                hovertemplate="underlying=%{x:.2f}<br>pnl=$%{y:.0f}<br>%{text}<extra></extra>",
            ),
            row=row,
            col=col,
        )

    fig.add_vline(x=spot, line_dash="dash", line_color="gray", row=row, col=col)
    fig.add_hline(y=0, line_dash="dot", line_color="gray", row=row, col=col)


def build_dashboard(
    chain: pd.DataFrame,
    structures: pd.DataFrame,
    top_n: int = 8,
    focus_types: list[str] | None = None,
    title_fallback: str = "",
) -> go.Figure:
    """Build the four-panel dashboard figure. Payoff curves assume a 100-share multiplier."""
    focus_types = DEFAULT_FOCUS_TYPES if focus_types is None else focus_types
    if "liquidity_score" not in chain.columns:
        chain = score_chain(chain)

    symbol = chain["underlying_symbol"].dropna().iloc[0] if not chain.empty else title_fallback
    spot = _num(chain["underlying_price"].dropna().iloc[0]) if not chain.empty else 0.0

    fig = make_subplots(
        rows=2,
        cols=2,
        subplot_titles=[
            f"{symbol} IV by strike",
            "Liquidity: delta vs spread",
            "Candidate structures",
            "Expiry payoff for top structures",
        ],
        horizontal_spacing=0.1,
        vertical_spacing=0.13,
    )

    _add_chain_iv(fig, chain, 1, 1)
    _add_liquidity(fig, chain, 1, 2)
    _add_structure_scatter(fig, structures, 2, 1)
    _add_payoffs(fig, chain, structures, 2, 2, top_n, focus_types)

    fig.update_xaxes(title_text="Strike", row=1, col=1)
    fig.update_yaxes(title_text="IV", tickformat=".0%", row=1, col=1)
    fig.update_xaxes(title_text="Delta", row=1, col=2)
    fig.update_yaxes(title_text="Spread %", tickformat=".0%", row=1, col=2)
    fig.update_xaxes(title_text="Max loss per share", row=2, col=1)
    fig.update_yaxes(title_text="Max profit per share", row=2, col=1)
    fig.update_xaxes(title_text="Underlying at expiry", row=2, col=2)
    fig.update_yaxes(title_text="P/L per contract", row=2, col=2)

    fig.update_layout(
        title=f"{symbol} Options Dashboard | spot={spot:.2f}",
        template="plotly_white",
        height=1050,
        legend={"orientation": "h", "yanchor": "bottom", "y": -0.16, "xanchor": "left", "x": 0},
        margin={"l": 60, "r": 40, "t": 90, "b": 150},
    )
    return fig
