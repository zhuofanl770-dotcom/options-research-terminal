# Options Research Terminal

[中文说明](https://github.com/zhuofanl770-dotcom/options-research-terminal/blob/main/README.zh-CN.md)

A research pipeline for listed US equity and index options. It downloads a delayed option chain from Cboe or Yahoo Finance, adds implied volatility and Greeks, scores how tradable each contract is, generates candidate spreads, straddles, strangles and calendars, and writes a Markdown report and an interactive Plotly dashboard.

> **Not investment advice.** This is research tooling. Its outputs are model-based approximations built on market data that may be delayed or wrong, and nothing here is a recommendation to trade.

## What it does

```
fetch ──► analyze ──► liquidity ──► structures ──► report (.md)
Cboe or   mid, spread,  0-100 score    verticals,      dashboard (.html)
Yahoo     IV, Greeks    and bucket     straddles,
                                       strangles,
                                       calendars
```

| Step | Adds |
| --- | --- |
| `fetch` | Raw chain CSV from Cboe's delayed quotes (default) or Yahoo Finance |
| `analyze` | `mid`, `spread`, `spread_pct`, `iv_mid` (solved from the mid), `iv_used`, `delta_calc`, `gamma_calc`, `theta_calc`, `vega_calc`, `rho`, `moneyness` |
| `liquidity` | `liquidity_score` (0-100), `liquidity_bucket`, `has_two_sided_market` |
| `structures` | Candidate structures with cost, max profit and loss, breakevens, net Greeks and `candidate_score` |
| `report` | Markdown summary of the most liquid contracts and the top structures of each type |
| `dashboard` | IV by strike, a liquidity map, a risk/reward scatter and expiry payoff curves |

## Install

Requires Python 3.11 or newer. Nothing else: no API keys, accounts or compilers.

```bash
git clone https://github.com/zhuofanl770-dotcom/options-research-terminal.git
cd options-research-terminal
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install .                  # add Yahoo Finance support with: pip install ".[yfinance]"
```

With [uv](https://docs.astral.sh/uv/), run `uv sync --no-dev` (or `uv sync --no-dev --extra yfinance`) instead and put `uv run` in front of the commands below.

## Quick start, no data needed

The repository ships a synthetic chain for a made-up ticker, `DEMO`, so you can try the whole pipeline offline:

```bash
options-research-terminal run --chain-csv examples/sample_chain.csv
```

Results go to `data/`, `reports/` and `visuals/`, which are git-ignored. Open `visuals/sample_chain_analyzed_dashboard.html` in a browser.

## Live data

```bash
options-research-terminal run SPY --min-dte 7 --max-dte 60 --min-oi 10   # Cboe, the default source
options-research-terminal run SPX                                         # indices work too
options-research-terminal run AAPL --provider yfinance                    # Yahoo Finance
```

| `--provider` | Needs | Requests per symbol | Notes |
| --- | --- | --- | --- |
| `cboe` (default) | Nothing extra | One (about 1-2 MB compressed) | Every listed contract, with Cboe's IV and Greeks |
| `yfinance` | `pip install ".[yfinance]"` | One per expiration | Yahoo may rate-limit many quick requests |

Both sources are delayed quotes, not real time. `--max-dte` also limits what is downloaded and saved. Symbols are written the usual way (`SPX`, `BRK-B` or `BRK.B`); the tool converts them to each source's spelling.

Set `--risk-free-rate` and `--dividend-yield` to suit the underlying. The defaults are 4.5% and 0%.

### Restricted or slow networks

- **Proxy.** Set `HTTPS_PROXY` (for example `http://127.0.0.1:7890`) or pass `--proxy`. For Cboe, the system proxy on Windows and macOS is also used.
- **Slow links.** Failed connections are retried twice with backoff; raise `--timeout` (seconds, default 30) if downloads stall.
- **One source blocked.** Switch `--provider`. Yahoo Finance, for example, is generally unreachable from mainland China without a proxy.
- **No access at all.** Any CSV with the input columns listed under *How the numbers are computed* can be analyzed offline with `--chain-csv`, so you can download on one machine and analyze on another. Chains saved by OpenBB's `obb.derivatives.options.chains` use the same columns.
- **Viewing dashboards offline.** Dashboards embed plotly.js by default (about 5 MB per file) and open without internet. `--plotly-js cdn` writes small files that load plotly.js from cdn.plot.ly instead.

## Commands

| Command | Input | Output (default location) |
| --- | --- | --- |
| `run [SYMBOL]` or `run --chain-csv FILE` | A symbol to fetch, or a saved chain | Everything below |
| `fetch SYMBOL` | | `data/chains/<SYMBOL>_<provider>_<timestamp>.csv` |
| `analyze CHAIN_CSV` | Raw chain | `data/analyzed/<name>_analyzed.csv` |
| `liquidity ANALYZED_CSV` | Analyzed chain | `data/liquidity/<name>_liquidity.csv` |
| `structures ANALYZED_CSV` | Analyzed chain | `data/structures/<name>_structures.csv` |
| `report ANALYZED_CSV` | Analyzed chain | `reports/<name>_report.md` |
| `dashboard ANALYZED_CSV` | Analyzed chain, optionally `--structures-csv` | `visuals/<name>_dashboard.html` |

`ort` is a shorter name for the same command, so `ort run SPY` works too. Run `options-research-terminal <command> --help` to see every option. You can also call the library from Python: `enrich_chain`, `score_chain`, `analyze_structures`, `build_report` and `build_dashboard` all work on pandas DataFrames.

## How the numbers are computed

**Input.** A chain with the columns `fetch` writes (the same names OpenBB uses): `underlying_symbol`, `underlying_price`, `contract_symbol`, `expiration`, `dte`, `strike`, `option_type`, `bid`, `ask`, `last_trade_price`, `open_interest`, `volume`, and optionally `implied_volatility`.

**Mid price.** The bid/ask midpoint when both sides are quoted; otherwise the ask, then the bid, then the last trade.

**Implied volatility.** The provider's IV when it is positive; otherwise IV is solved from the mid price with [vollib](https://github.com/vollib/py_vollib).

**Greeks.** vollib's analytical Black-Scholes-Merton formulas. Delta and gamma are per $1 move in the underlying, theta is per calendar day, vega is per volatility point, and rho is per percentage point of the rate. The computed `rho` column replaces any `rho` the provider supplied; the provider's own `delta`, `gamma`, `theta` and `vega` columns are kept next to the `*_calc` columns.

**Liquidity score.** 100 × (0.38 × spread + 0.24 × open interest + 0.18 × volume + 0.12 × premium size + 0.08 × two-sided quote), with each part scaled to 0-1. A spread scores full marks at 0% and zero at 15% or wider; open interest and volume are scored on a log scale against targets of 2,000 and 500. Buckets: excellent ≥ 80, good ≥ 65, usable ≥ 45, otherwise poor.

**Structures.** Only contracts that pass the leg filters are used: by default a liquidity score of at least 55, a leg spread of at most 20% and a mid of at least 0.05. Costs assume you buy at the ask and sell at the bid. All prices and profits are per share, so multiply by the contract multiplier (usually 100). `candidate_score` = 0.55 × average leg liquidity + 9 × reward/risk (capped at 5) + 10 × (1 − widest leg spread / 50%). It is a ranking heuristic, not an expected-value model.

## Limitations

- European Black-Scholes-Merton is applied to American options, so early exercise is ignored. Expect errors for deep in-the-money puts and for calls ahead of a dividend.
- You supply one flat risk-free rate and one continuous dividend yield. There is no rate curve and no discrete dividend schedule.
- Calendar spreads have no max-profit estimate, and their dashboard payoff curve treats both legs as expiring together, so it is only indicative.
- A snapshot taken outside market hours often has stale or one-sided quotes, which widen spreads and lower scores.
- This is not a backtester and models no costs beyond crossing the bid/ask.

## Data

This repository contains no market data. `examples/sample_chain.csv` is synthetic and generated by `scripts/make_sample_chain.py`. Data you fetch is subject to the source's terms of use (Cboe's or Yahoo's), which generally do not allow redistribution, so keep fetched data out of public repositories. The default output folders are already git-ignored.

## Development

```bash
uv sync
uv run pytest
uv run ruff check
uv run ruff format --check
```

The test suite runs offline against the synthetic chain and cross-checks vollib's prices and Greeks against QuantLib.

## License

[MIT](https://github.com/zhuofanl770-dotcom/options-research-terminal/blob/main/LICENSE)
