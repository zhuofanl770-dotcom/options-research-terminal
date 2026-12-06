"""Render a Markdown research report from a scored chain and its candidate structures."""

from __future__ import annotations

from datetime import datetime

import pandas as pd

from options_research_terminal.structures import StructureFilters, liquid_legs

STRUCTURE_ORDER = [
    "call_debit_spread",
    "put_debit_spread",
    "put_credit_spread",
    "call_credit_spread",
    "long_straddle",
    "long_strangle",
    "call_calendar",
    "put_calendar",
]

CONTRACT_COLUMNS = [
    "contract_symbol",
    "expiration",
    "dte",
    "strike",
    "mid",
    "spread_pct",
    "iv_used",
    "delta_calc",
    "liquidity_score",
]

STRUCTURE_COLUMNS = [
    "expiration",
    "dte",
    "legs",
    "net_debit",
    "net_credit",
    "max_profit",
    "max_loss",
    "reward_risk",
    "avg_liquidity_score",
    "candidate_score",
]


def markdown_table(df: pd.DataFrame, columns: list[str], max_rows: int = 10) -> str:
    """Format the first ``max_rows`` rows of ``df`` as a Markdown table."""
    if df.empty:
        return "_No rows._"
    view = df[columns].head(max_rows).astype(object)
    view = view.where(view.notna(), "")
    header = "| " + " | ".join(columns) + " |"
    separator = "| " + " | ".join(["---"] * len(columns)) + " |"
    rows = []
    for _, row in view.iterrows():
        values = []
        for col in columns:
            value = row[col]
            if isinstance(value, float):
                values.append(f"{value:.4g}")
            else:
                values.append(str(value).replace("|", "/"))
        rows.append("| " + " | ".join(values) + " |")
    return "\n".join([header, separator, *rows])


def build_report(
    scored: pd.DataFrame,
    structures: pd.DataFrame,
    filters: StructureFilters | None = None,
    source_name: str = "",
    generated_at: datetime | None = None,
) -> str:
    """Return the report as Markdown.

    ``scored`` is an enriched chain with liquidity scores; ``structures`` is the output of
    :func:`options_research_terminal.structures.analyze_structures`. ``source_name`` is shown as the
    data source; pass a file name rather than a full path so reports do not reveal local paths.
    """
    filters = filters or StructureFilters()
    generated_at = generated_at or datetime.now()

    has_rows = not scored.empty
    symbol = scored["underlying_symbol"].dropna().iloc[0] if has_rows and "underlying_symbol" in scored else source_name
    spot = scored["underlying_price"].dropna().iloc[0] if has_rows and "underlying_price" in scored else ""

    liquid = liquid_legs(scored, filters).sort_values("liquidity_score", ascending=False) if has_rows else scored
    calls = liquid[liquid["option_type"].str.lower().str.startswith("call")] if has_rows else liquid
    puts = liquid[liquid["option_type"].str.lower().str.startswith("put")] if has_rows else liquid

    lines = [
        f"# Options Research Report: {symbol}",
        "",
        f"- Generated: {generated_at.strftime('%Y-%m-%d %H:%M:%S')}",
        f"- Source: `{source_name}`",
        f"- Underlying price: `{spot}`",
        f"- Contracts in analyzed chain: `{len(scored)}`",
        f"- Contracts passing liquidity filters: `{len(liquid)}`",
        f"- Candidate structures generated: `{len(structures)}`",
        "",
        "## Filters",
        "",
        f"- Minimum liquidity score: `{filters.min_liquidity_score}`",
        f"- Maximum leg spread percentage: `{filters.max_leg_spread_pct}`",
        f"- Minimum midpoint: `{filters.min_mid}`",
        f"- Minimum open interest: `{filters.min_open_interest}`",
        f"- Minimum volume: `{filters.min_volume}`",
        f"- Maximum vertical width: `{filters.max_vertical_width}`",
        "",
        "## Most Liquid Calls",
        "",
        markdown_table(calls, CONTRACT_COLUMNS),
        "",
        "## Most Liquid Puts",
        "",
        markdown_table(puts, CONTRACT_COLUMNS),
        "",
    ]

    if structures.empty:
        lines.extend(["## Candidate Structures", "", "_No structures passed the filters._", ""])
    else:
        for structure_type in STRUCTURE_ORDER:
            subset = structures[structures["structure_type"] == structure_type]
            if subset.empty:
                continue
            lines.extend([f"## {structure_type}", "", markdown_table(subset, STRUCTURE_COLUMNS, max_rows=8), ""])

    lines.extend(
        [
            "## Notes",
            "",
            "- Structure costs use conservative executable assumptions: buys at ask and sells at bid.",
            "- Prices and profits are per share; multiply by the contract multiplier (usually 100).",
            "- IV and Greeks use a European Black-Scholes-Merton model; listed equity options are American.",
            "- `candidate_score` is a ranking heuristic, not an expected value model.",
            "- This report is research tooling output, not investment advice.",
            "",
        ],
    )
    return "\n".join(lines)
