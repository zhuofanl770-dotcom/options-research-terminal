"""Generate examples/sample_chain.csv: a synthetic option chain for the made-up ticker DEMO.

Prices come from Black-Scholes-Merton with a volatility smile, so the file has the same
columns as a chain from ``options-research-terminal fetch --provider yfinance`` but contains
no real market data. The output is deterministic; rerun this script after changing it to
refresh the example.

    python scripts/make_sample_chain.py
"""

from __future__ import annotations

from datetime import date, timedelta
from math import exp, log
from pathlib import Path

import pandas as pd
from vollib.black_scholes_merton import black_scholes_merton

SYMBOL = "DEMO"
SPOT = 100.0
AS_OF = date(2027, 1, 4)
RATE = 0.045
DIVIDEND = 0.0
DTES = [14, 42, 77]
STRIKES = [80, 85, 90, 95, 97.5, 100, 102.5, 105, 110, 115, 120]

OUTPUT = Path(__file__).resolve().parent.parent / "examples" / "sample_chain.csv"


def smile_vol(strike: float, dte: int) -> float:
    """Skewed smile that flattens with maturity: puts below spot carry more vol."""
    m = log(strike / SPOT)
    term = 0.02 * (dte / 365) ** 0.5
    return 0.24 + term - 0.12 * m + 0.6 * m * m


def round_tick(price: float) -> float:
    return round(max(price, 0.0) + 1e-9, 2)


def make_rows() -> list[dict]:
    rows = []
    for dte in DTES:
        expiration = AS_OF + timedelta(days=dte)
        t = dte / 365
        for strike in STRIKES:
            m = log(strike / SPOT)
            vol = smile_vol(strike, dte)
            open_interest = int(6000 * exp(-25 * m * m) * (1.2 - dte / 365))
            for option_type, flag in [("call", "c"), ("put", "p")]:
                theo = black_scholes_merton(flag, SPOT, strike, t, RATE, vol, DIVIDEND)
                half_spread = max(0.01, 0.015 * theo + 0.03 * abs(m))
                bid = round_tick(theo - half_spread)
                ask = round_tick(theo + half_spread)
                if ask <= bid:
                    ask = round(bid + 0.01, 2)
                occ = f"{SYMBOL}{expiration:%y%m%d}{flag.upper()}{int(round(strike * 1000)):08d}"
                rows.append(
                    {
                        "underlying_symbol": SYMBOL,
                        "underlying_price": SPOT,
                        "contract_symbol": occ,
                        "expiration": expiration.isoformat(),
                        "dte": dte,
                        "strike": strike,
                        "option_type": option_type,
                        "open_interest": open_interest,
                        "volume": int(open_interest * 0.12),
                        "last_trade_price": round_tick(theo),
                        "bid": bid,
                        "ask": ask,
                        "implied_volatility": round(vol, 6),
                    },
                )
    return rows


def main() -> None:
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(make_rows()).to_csv(OUTPUT, index=False)
    print(OUTPUT)


if __name__ == "__main__":
    main()
