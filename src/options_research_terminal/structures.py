"""Generate candidate multi-leg structures from the liquid part of a chain.

Structures: call/put debit and credit verticals, long straddles, long strangles and
call/put calendars. Costs assume you buy at the ask and sell at the bid. Prices and
profits are per share; multiply by the contract multiplier (usually 100) for dollars.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from options_research_terminal._utils import to_float
from options_research_terminal.liquidity import filter_liquid, score_chain


@dataclass(frozen=True)
class StructureFilters:
    """Thresholds for which contracts may be used as legs, and how wide structures may be."""

    min_liquidity_score: float = 55
    max_leg_spread_pct: float = 0.2
    min_mid: float = 0.05
    min_open_interest: int = 1
    min_volume: int = 0
    max_vertical_width: float = 25
    max_calendar_dte_gap: int = 90
    max_strangle_pairs_per_expiration: int = 30


def _price(row: pd.Series, field: str) -> float:
    return to_float(row.get(field), 0.0)


def _leg(row: pd.Series, side: str, qty: int = 1) -> str:
    symbol = row.get("contract_symbol", "")
    return f"{side} {qty} {symbol}"


def _net_greek(long_rows: list[pd.Series], short_rows: list[pd.Series], field: str) -> float:
    total = sum(_price(row, field) for row in long_rows) - sum(_price(row, field) for row in short_rows)
    return round(total, 6)


def _common_metrics(rows: list[pd.Series]) -> dict:
    liq = [_price(row, "liquidity_score") for row in rows]
    spreads = [_price(row, "spread_pct") for row in rows]
    return {
        "avg_liquidity_score": round(float(np.mean(liq)), 2) if liq else np.nan,
        "min_liquidity_score": round(float(np.min(liq)), 2) if liq else np.nan,
        "max_leg_spread_pct": round(float(np.max(spreads)), 6) if spreads else np.nan,
        "total_open_interest": int(sum(_price(row, "open_interest") for row in rows)),
        "total_volume": int(sum(_price(row, "volume") for row in rows)),
    }


def _append_verticals(
    rows: list[dict],
    group: pd.DataFrame,
    option_type: str,
    max_width: float,
) -> None:
    ordered = group.sort_values("strike")
    contracts = [row for _, row in ordered.iterrows()]
    for i, low in enumerate(contracts):
        for high in contracts[i + 1 :]:
            low_strike = _price(low, "strike")
            high_strike = _price(high, "strike")
            width = high_strike - low_strike
            if width <= 0 or width > max_width:
                continue

            common = {
                "underlying_symbol": low.get("underlying_symbol"),
                "underlying_price": _price(low, "underlying_price"),
                "expiration": low.get("expiration"),
                "dte": int(_price(low, "dte")),
                "width": width,
            }

            if option_type == "call":
                debit = _price(low, "ask") - _price(high, "bid")
                if debit > 0 and debit < width:
                    max_profit = width - debit
                    max_loss = debit
                    rows.append(
                        {
                            **common,
                            "structure_type": "call_debit_spread",
                            "legs": f"{_leg(low, 'BUY')} | {_leg(high, 'SELL')}",
                            "net_debit": round(debit, 4),
                            "net_credit": 0.0,
                            "max_profit": round(max_profit, 4),
                            "max_loss": round(max_loss, 4),
                            "breakeven_low": round(low_strike + debit, 4),
                            "breakeven_high": np.nan,
                            "reward_risk": round(max_profit / max_loss, 4),
                            "net_delta": _net_greek([low], [high], "delta_calc"),
                            "net_theta": _net_greek([low], [high], "theta_calc"),
                            "net_vega": _net_greek([low], [high], "vega_calc"),
                            **_common_metrics([low, high]),
                        },
                    )

                credit = _price(low, "bid") - _price(high, "ask")
                if credit > 0 and credit < width:
                    max_loss = width - credit
                    rows.append(
                        {
                            **common,
                            "structure_type": "call_credit_spread",
                            "legs": f"{_leg(low, 'SELL')} | {_leg(high, 'BUY')}",
                            "net_debit": 0.0,
                            "net_credit": round(credit, 4),
                            "max_profit": round(credit, 4),
                            "max_loss": round(max_loss, 4),
                            "breakeven_low": round(low_strike + credit, 4),
                            "breakeven_high": np.nan,
                            "reward_risk": round(credit / max_loss, 4),
                            "net_delta": _net_greek([high], [low], "delta_calc"),
                            "net_theta": _net_greek([high], [low], "theta_calc"),
                            "net_vega": _net_greek([high], [low], "vega_calc"),
                            **_common_metrics([low, high]),
                        },
                    )

            if option_type == "put":
                debit = _price(high, "ask") - _price(low, "bid")
                if debit > 0 and debit < width:
                    max_profit = width - debit
                    max_loss = debit
                    rows.append(
                        {
                            **common,
                            "structure_type": "put_debit_spread",
                            "legs": f"{_leg(high, 'BUY')} | {_leg(low, 'SELL')}",
                            "net_debit": round(debit, 4),
                            "net_credit": 0.0,
                            "max_profit": round(max_profit, 4),
                            "max_loss": round(max_loss, 4),
                            "breakeven_low": round(high_strike - debit, 4),
                            "breakeven_high": np.nan,
                            "reward_risk": round(max_profit / max_loss, 4),
                            "net_delta": _net_greek([high], [low], "delta_calc"),
                            "net_theta": _net_greek([high], [low], "theta_calc"),
                            "net_vega": _net_greek([high], [low], "vega_calc"),
                            **_common_metrics([low, high]),
                        },
                    )

                credit = _price(high, "bid") - _price(low, "ask")
                if credit > 0 and credit < width:
                    max_loss = width - credit
                    rows.append(
                        {
                            **common,
                            "structure_type": "put_credit_spread",
                            "legs": f"{_leg(high, 'SELL')} | {_leg(low, 'BUY')}",
                            "net_debit": 0.0,
                            "net_credit": round(credit, 4),
                            "max_profit": round(credit, 4),
                            "max_loss": round(max_loss, 4),
                            "breakeven_low": round(high_strike - credit, 4),
                            "breakeven_high": np.nan,
                            "reward_risk": round(credit / max_loss, 4),
                            "net_delta": _net_greek([low], [high], "delta_calc"),
                            "net_theta": _net_greek([low], [high], "theta_calc"),
                            "net_vega": _net_greek([low], [high], "vega_calc"),
                            **_common_metrics([low, high]),
                        },
                    )


def _append_straddles(rows: list[dict], exp_group: pd.DataFrame) -> None:
    for strike, strike_group in exp_group.groupby("strike"):
        calls = strike_group[strike_group["option_type"].str.lower().str.startswith("call")]
        puts = strike_group[strike_group["option_type"].str.lower().str.startswith("put")]
        if calls.empty or puts.empty:
            continue
        call = calls.iloc[0]
        put = puts.iloc[0]
        debit = _price(call, "ask") + _price(put, "ask")
        if debit <= 0:
            continue
        rows.append(
            {
                "underlying_symbol": call.get("underlying_symbol"),
                "underlying_price": _price(call, "underlying_price"),
                "expiration": call.get("expiration"),
                "dte": int(_price(call, "dte")),
                "structure_type": "long_straddle",
                "legs": f"{_leg(call, 'BUY')} | {_leg(put, 'BUY')}",
                "width": 0.0,
                "net_debit": round(debit, 4),
                "net_credit": 0.0,
                "max_profit": np.inf,
                "max_loss": round(debit, 4),
                "breakeven_low": round(float(strike) - debit, 4),
                "breakeven_high": round(float(strike) + debit, 4),
                "reward_risk": np.inf,
                "net_delta": _net_greek([call, put], [], "delta_calc"),
                "net_theta": _net_greek([call, put], [], "theta_calc"),
                "net_vega": _net_greek([call, put], [], "vega_calc"),
                **_common_metrics([call, put]),
            },
        )


def _append_strangles(rows: list[dict], exp_group: pd.DataFrame, max_pairs_per_expiration: int) -> None:
    spot = _price(exp_group.iloc[0], "underlying_price")
    calls = exp_group[
        exp_group["option_type"].str.lower().str.startswith("call") & (exp_group["strike"].astype(float) > spot)
    ].sort_values("strike")
    puts = exp_group[
        exp_group["option_type"].str.lower().str.startswith("put") & (exp_group["strike"].astype(float) < spot)
    ].sort_values("strike", ascending=False)

    pair_count = 0
    for _, put in puts.iterrows():
        for _, call in calls.iterrows():
            if pair_count >= max_pairs_per_expiration:
                return
            debit = _price(call, "ask") + _price(put, "ask")
            if debit <= 0:
                continue
            put_strike = _price(put, "strike")
            call_strike = _price(call, "strike")
            rows.append(
                {
                    "underlying_symbol": call.get("underlying_symbol"),
                    "underlying_price": spot,
                    "expiration": call.get("expiration"),
                    "dte": int(_price(call, "dte")),
                    "structure_type": "long_strangle",
                    "legs": f"{_leg(put, 'BUY')} | {_leg(call, 'BUY')}",
                    "width": call_strike - put_strike,
                    "net_debit": round(debit, 4),
                    "net_credit": 0.0,
                    "max_profit": np.inf,
                    "max_loss": round(debit, 4),
                    "breakeven_low": round(put_strike - debit, 4),
                    "breakeven_high": round(call_strike + debit, 4),
                    "reward_risk": np.inf,
                    "net_delta": _net_greek([call, put], [], "delta_calc"),
                    "net_theta": _net_greek([call, put], [], "theta_calc"),
                    "net_vega": _net_greek([call, put], [], "vega_calc"),
                    **_common_metrics([call, put]),
                },
            )
            pair_count += 1


def _append_calendars(rows: list[dict], df: pd.DataFrame, max_dte_gap: int) -> None:
    grouped = df.groupby(["option_type", "strike"])
    for (option_type, _strike), strike_group in grouped:
        ordered = strike_group.sort_values("dte")
        contracts = [row for _, row in ordered.iterrows()]
        for i, near in enumerate(contracts):
            for far in contracts[i + 1 :]:
                dte_gap = int(_price(far, "dte") - _price(near, "dte"))
                if dte_gap <= 0 or dte_gap > max_dte_gap:
                    continue
                debit = _price(far, "ask") - _price(near, "bid")
                if debit <= 0:
                    continue
                rows.append(
                    {
                        "underlying_symbol": near.get("underlying_symbol"),
                        "underlying_price": _price(near, "underlying_price"),
                        "expiration": f"{near.get('expiration')} / {far.get('expiration')}",
                        "dte": int(_price(near, "dte")),
                        "structure_type": f"{str(option_type).lower()}_calendar",
                        "legs": f"{_leg(near, 'SELL')} | {_leg(far, 'BUY')}",
                        "width": 0.0,
                        "net_debit": round(debit, 4),
                        "net_credit": 0.0,
                        "max_profit": np.nan,
                        "max_loss": round(debit, 4),
                        "breakeven_low": np.nan,
                        "breakeven_high": np.nan,
                        "reward_risk": np.nan,
                        "net_delta": _net_greek([far], [near], "delta_calc"),
                        "net_theta": _net_greek([far], [near], "theta_calc"),
                        "net_vega": _net_greek([far], [near], "vega_calc"),
                        **_common_metrics([near, far]),
                    },
                )


def liquid_legs(chain: pd.DataFrame, filters: StructureFilters | None = None) -> pd.DataFrame:
    """Score the chain if needed and return the contracts allowed as legs."""
    filters = filters or StructureFilters()
    if "liquidity_score" not in chain.columns:
        chain = score_chain(chain)
    return filter_liquid(
        chain,
        min_score=filters.min_liquidity_score,
        max_spread_pct=filters.max_leg_spread_pct,
        min_mid=filters.min_mid,
        min_open_interest=filters.min_open_interest,
        min_volume=filters.min_volume,
    )


def analyze_structures(df: pd.DataFrame, filters: StructureFilters | None = None) -> pd.DataFrame:
    """Build every candidate structure from liquid legs, ranked by ``candidate_score``.

    ``candidate_score`` is a ranking heuristic (liquidity, reward/risk and leg spreads),
    not an expected-value model.
    """
    filters = filters or StructureFilters()
    liquid = liquid_legs(df, filters)
    if liquid.empty:
        return pd.DataFrame()

    rows: list[dict] = []
    for (_, option_type), group in liquid.groupby(["expiration", "option_type"]):
        _append_verticals(rows, group, str(option_type).lower(), filters.max_vertical_width)

    for _, exp_group in liquid.groupby("expiration"):
        _append_straddles(rows, exp_group)
        _append_strangles(rows, exp_group, filters.max_strangle_pairs_per_expiration)

    _append_calendars(rows, liquid, filters.max_calendar_dte_gap)

    structures = pd.DataFrame(rows)
    if structures.empty:
        return structures

    structures["capital_efficiency"] = np.where(
        structures["max_loss"].astype(float) > 0,
        structures["max_profit"].replace(np.inf, np.nan).astype(float) / structures["max_loss"].astype(float),
        np.nan,
    )
    structures["candidate_score"] = (
        structures["avg_liquidity_score"].fillna(0) * 0.55
        + structures["reward_risk"].replace(np.inf, np.nan).fillna(1).clip(lower=0, upper=5) * 9
        + (1 - structures["max_leg_spread_pct"].fillna(0.5).clip(lower=0, upper=0.5) / 0.5) * 10
    ).round(2)
    return structures.sort_values(["candidate_score", "avg_liquidity_score"], ascending=False)
