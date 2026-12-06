"""Command-line interface: ``options-research-terminal <command> ...``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

from options_research_terminal import __version__
from options_research_terminal import fetch as fetch_module
from options_research_terminal.chain import DEFAULT_DIVIDEND_YIELD, DEFAULT_RISK_FREE_RATE, enrich_chain
from options_research_terminal.dashboard import DEFAULT_FOCUS_TYPES, build_dashboard
from options_research_terminal.fetch import DEFAULT_PROVIDER, DEFAULT_TIMEOUT, PROVIDERS, FetchError
from options_research_terminal.liquidity import score_chain
from options_research_terminal.report import build_report
from options_research_terminal.structures import StructureFilters, analyze_structures

ANALYZE_PREVIEW = [
    "contract_symbol",
    "expiration",
    "dte",
    "strike",
    "option_type",
    "mid",
    "spread_pct",
    "iv_used",
    "delta_calc",
    "theta_calc",
    "open_interest",
    "volume",
]
LIQUIDITY_PREVIEW = [
    "contract_symbol",
    "expiration",
    "dte",
    "strike",
    "option_type",
    "mid",
    "spread_pct",
    "open_interest",
    "volume",
    "liquidity_score",
    "liquidity_bucket",
]
PLOTLY_JS_MODES = {"inline": True, "cdn": "cdn", "directory": "directory"}
STRUCTURES_PREVIEW = [
    "structure_type",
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


# --------------------------------------------------------------------------- helpers


def read_csv(path: str | Path) -> pd.DataFrame:
    """Read a CSV, treating a file with no columns (an empty result) as an empty frame."""
    try:
        return pd.read_csv(path)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()


def _write_csv(df: pd.DataFrame, output_dir: str | Path, filename: str) -> Path:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / filename
    df.to_csv(output, index=False)
    return output.resolve()


def _write_text(text: str, output_dir: str | Path, filename: str) -> Path:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / filename
    output.write_text(text, encoding="utf-8")
    return output.resolve()


def _print_preview(df: pd.DataFrame, columns: list[str], sort_by: str | None = None, rows: int = 20) -> None:
    print(f"rows={len(df)}")
    if df.empty:
        return
    view = df.sort_values(sort_by, ascending=False) if sort_by else df
    print(view[[c for c in columns if c in view.columns]].head(rows).to_string(index=False))


def fetch_chain(
    symbol: str,
    provider: str,
    output_dir: str | Path,
    *,
    max_dte: int | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    proxy: str | None = None,
) -> Path:
    """Download a chain to ``output_dir``, turning download failures into a readable exit message."""
    try:
        return fetch_module.fetch_chain(symbol, provider, output_dir, max_dte=max_dte, timeout=timeout, proxy=proxy)
    except FetchError as exc:
        raise SystemExit(f"Fetch failed: {exc}") from exc


def _write_dashboard(fig, path: Path, plotly_js: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.write_html(path, include_plotlyjs=PLOTLY_JS_MODES[plotly_js], full_html=True)
    return path.resolve()


def _filters_from(args: argparse.Namespace) -> StructureFilters:
    return StructureFilters(
        min_liquidity_score=args.min_liquidity_score,
        max_leg_spread_pct=args.max_leg_spread_pct,
        min_mid=args.min_mid,
        min_open_interest=args.min_open_interest,
        min_volume=args.min_volume,
        max_vertical_width=args.max_vertical_width,
        max_calendar_dte_gap=args.max_calendar_dte_gap,
        max_strangle_pairs_per_expiration=args.max_strangle_pairs,
    )


def _focus_types(text: str) -> list[str]:
    return [item.strip() for item in text.split(",") if item.strip()]


def _enrich(df: pd.DataFrame, args: argparse.Namespace) -> pd.DataFrame:
    return enrich_chain(
        df,
        risk_free_rate=args.risk_free_rate,
        dividend_yield=args.dividend_yield,
        min_dte=args.min_dte,
        max_dte=args.max_dte,
        min_open_interest=args.min_chain_open_interest,
    )


# --------------------------------------------------------------------------- argument groups


def _add_fetch_args(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("download")
    group.add_argument(
        "--provider",
        choices=PROVIDERS,
        default=DEFAULT_PROVIDER,
        help="Data source (default: %(default)s). yfinance needs the optional yfinance package.",
    )
    group.add_argument(
        "--proxy",
        help="Proxy URL, e.g. http://127.0.0.1:7890. Without it, HTTPS_PROXY or the system proxy is used.",
    )
    group.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help="Seconds to wait on a stalled connection before retrying (default: %(default)s).",
    )


def _add_analyze_args(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("pricing and chain filters")
    group.add_argument("--risk-free-rate", type=float, default=DEFAULT_RISK_FREE_RATE, help="Annual, e.g. 0.045.")
    group.add_argument("--dividend-yield", type=float, default=DEFAULT_DIVIDEND_YIELD, help="Annual, e.g. 0.005.")
    group.add_argument("--min-dte", type=int, default=1)
    group.add_argument("--max-dte", type=int, default=90)
    group.add_argument(
        "--min-chain-open-interest",
        "--min-oi",
        dest="min_chain_open_interest",
        type=int,
        default=1,
        help="Drop contracts below this open interest before any analysis.",
    )


def _add_filter_args(parser: argparse.ArgumentParser) -> None:
    d = StructureFilters()
    group = parser.add_argument_group("structure leg filters")
    group.add_argument("--min-liquidity-score", type=float, default=d.min_liquidity_score)
    group.add_argument("--max-leg-spread-pct", type=float, default=d.max_leg_spread_pct)
    group.add_argument("--min-mid", type=float, default=d.min_mid)
    group.add_argument("--min-open-interest", type=int, default=d.min_open_interest)
    group.add_argument("--min-volume", type=int, default=d.min_volume)
    group.add_argument("--max-vertical-width", type=float, default=d.max_vertical_width)
    group.add_argument("--max-calendar-dte-gap", type=int, default=d.max_calendar_dte_gap)
    group.add_argument("--max-strangle-pairs", type=int, default=d.max_strangle_pairs_per_expiration)


def _add_dashboard_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--top-n", type=int, default=8, help="Structures to draw in the payoff panel.")
    parser.add_argument(
        "--focus-types",
        default=",".join(DEFAULT_FOCUS_TYPES),
        help="Comma-separated structure types to include in the payoff panel.",
    )
    parser.add_argument(
        "--plotly-js",
        choices=list(PLOTLY_JS_MODES),
        default="inline",
        help=(
            "How the HTML gets plotly.js. inline (default): one self-contained file of about 5 MB that "
            "opens offline. cdn: a small file that loads plotly.js from cdn.plot.ly when opened. "
            "directory: a small file plus plotly.min.js written once next to it."
        ),
    )


# --------------------------------------------------------------------------- commands


def cmd_fetch(args: argparse.Namespace) -> int:
    print(
        fetch_chain(
            args.symbol, args.provider, args.output_dir, max_dte=args.max_dte, timeout=args.timeout, proxy=args.proxy
        )
    )
    return 0


def cmd_analyze(args: argparse.Namespace) -> int:
    chain_path = Path(args.chain_csv)
    enriched = _enrich(read_csv(chain_path), args)
    print(_write_csv(enriched, args.output_dir, f"{chain_path.stem}_analyzed.csv"))
    _print_preview(enriched, ANALYZE_PREVIEW)
    return 0


def cmd_liquidity(args: argparse.Namespace) -> int:
    input_path = Path(args.analyzed_csv)
    scored = score_chain(
        read_csv(input_path),
        max_good_spread_pct=args.max_good_spread_pct,
        oi_target=args.oi_target,
        volume_target=args.volume_target,
        min_good_mid=args.min_good_mid,
    )
    if args.min_score > 0:
        scored = scored[scored["liquidity_score"] >= args.min_score].copy()
    print(_write_csv(scored, args.output_dir, f"{input_path.stem}_liquidity.csv"))
    _print_preview(scored, LIQUIDITY_PREVIEW, sort_by="liquidity_score")
    return 0


def cmd_structures(args: argparse.Namespace) -> int:
    input_path = Path(args.analyzed_csv)
    structures = analyze_structures(read_csv(input_path), _filters_from(args))
    print(_write_csv(structures, args.output_dir, f"{input_path.stem}_structures.csv"))
    _print_preview(structures, STRUCTURES_PREVIEW)
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    input_path = Path(args.analyzed_csv)
    filters = _filters_from(args)
    scored = score_chain(read_csv(input_path))
    structures = analyze_structures(scored, filters)
    report = build_report(scored, structures, filters, source_name=input_path.name)
    print(_write_text(report, args.output_dir, f"{input_path.stem}_report.md"))
    return 0


def cmd_dashboard(args: argparse.Namespace) -> int:
    input_path = Path(args.analyzed_csv)
    chain = score_chain(read_csv(input_path))
    if args.structures_csv:
        structures = read_csv(args.structures_csv)
    else:
        structures = analyze_structures(chain, _filters_from(args))
    fig = build_dashboard(chain, structures, args.top_n, _focus_types(args.focus_types), input_path.stem)
    print(_write_dashboard(fig, Path(args.output_dir) / f"{input_path.stem}_dashboard.html", args.plotly_js))
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir)
    if args.chain_csv:
        chain_path = Path(args.chain_csv)
    elif args.symbol:
        chain_path = fetch_chain(
            args.symbol,
            args.provider,
            data_dir / "chains",
            max_dte=args.max_dte,
            timeout=args.timeout,
            proxy=args.proxy,
        )
        print(f"chain:      {chain_path}")
    else:
        raise SystemExit("Give a SYMBOL to fetch, or --chain-csv to use a saved chain.")

    analyzed = _enrich(read_csv(chain_path), args)
    if analyzed.empty:
        raise SystemExit("No contracts left after the DTE and open-interest filters.")
    analyzed_path = _write_csv(analyzed, data_dir / "analyzed", f"{chain_path.stem}_analyzed.csv")
    stem = analyzed_path.stem

    filters = _filters_from(args)
    scored = score_chain(analyzed)
    liquidity_path = _write_csv(scored, data_dir / "liquidity", f"{stem}_liquidity.csv")
    structures = analyze_structures(scored, filters)
    structures_path = _write_csv(structures, data_dir / "structures", f"{stem}_structures.csv")

    report = build_report(scored, structures, filters, source_name=analyzed_path.name)
    report_path = _write_text(report, args.reports_dir, f"{stem}_report.md")

    fig = build_dashboard(scored, structures, args.top_n, _focus_types(args.focus_types), stem)
    dashboard_path = _write_dashboard(fig, Path(args.visuals_dir) / f"{stem}_dashboard.html", args.plotly_js)

    print(f"analyzed:   {analyzed_path}  ({len(analyzed)} contracts)")
    print(f"liquidity:  {liquidity_path}")
    print(f"structures: {structures_path}  ({len(structures)} candidates)")
    print(f"report:     {report_path}")
    print(f"dashboard:  {dashboard_path}")
    return 0


# --------------------------------------------------------------------------- parser


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="options-research-terminal",
        description="Option-chain research: IV and Greeks, liquidity, candidate structures, reports and dashboards.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    p = sub.add_parser("run", help="Run the whole pipeline: fetch (or load) -> analyze -> score -> report.")
    p.add_argument("symbol", nargs="?", help="Underlying to download, e.g. AAPL, SPY or SPX.")
    p.add_argument("--chain-csv", help="Use a saved chain CSV instead of fetching.")
    _add_fetch_args(p)
    p.add_argument("--data-dir", default="data", help="Root for chains/, analyzed/, liquidity/, structures/.")
    p.add_argument("--reports-dir", default="reports")
    p.add_argument("--visuals-dir", default="visuals")
    _add_analyze_args(p)
    _add_filter_args(p)
    _add_dashboard_args(p)
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("fetch", help="Download a delayed chain from Cboe or Yahoo Finance and save it as CSV.")
    p.add_argument("symbol")
    _add_fetch_args(p)
    p.add_argument("--max-dte", type=int, help="Skip expirations more than this many days out (default: keep all).")
    p.add_argument("--output-dir", default="data/chains")
    p.set_defaults(func=cmd_fetch)

    p = sub.add_parser("analyze", help="Add mid, spread, IV and Greeks to a chain CSV.")
    p.add_argument("chain_csv")
    _add_analyze_args(p)
    p.add_argument("--output-dir", default="data/analyzed")
    p.set_defaults(func=cmd_analyze)

    p = sub.add_parser("liquidity", help="Score contract liquidity in an analyzed CSV.")
    p.add_argument("analyzed_csv")
    p.add_argument("--max-good-spread-pct", type=float, default=0.15)
    p.add_argument("--oi-target", type=int, default=2000)
    p.add_argument("--volume-target", type=int, default=500)
    p.add_argument("--min-good-mid", type=float, default=0.25)
    p.add_argument("--min-score", type=float, default=0, help="Keep only contracts at or above this score.")
    p.add_argument("--output-dir", default="data/liquidity")
    p.set_defaults(func=cmd_liquidity)

    p = sub.add_parser("structures", help="Generate candidate spreads, straddles, strangles and calendars.")
    p.add_argument("analyzed_csv")
    _add_filter_args(p)
    p.add_argument("--output-dir", default="data/structures")
    p.set_defaults(func=cmd_structures)

    p = sub.add_parser("report", help="Write a Markdown report for an analyzed CSV.")
    p.add_argument("analyzed_csv")
    _add_filter_args(p)
    p.add_argument("--output-dir", default="reports")
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("dashboard", help="Write an interactive HTML dashboard for an analyzed CSV.")
    p.add_argument("analyzed_csv")
    p.add_argument("--structures-csv", help="Structures CSV to plot; generated on the fly if omitted.")
    _add_filter_args(p)
    _add_dashboard_args(p)
    p.add_argument("--output-dir", default="visuals")
    p.set_defaults(func=cmd_dashboard)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
