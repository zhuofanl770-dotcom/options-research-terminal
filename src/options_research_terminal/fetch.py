"""Download a delayed option chain from Cboe or Yahoo Finance and save it as CSV.

Two sources are built in:

* ``cboe`` (default) reads Cboe's public delayed-quotes feed. One request returns every
  listed contract with quotes, open interest, volume, IV and Greeks. It uses only the
  Python standard library.
* ``yfinance`` reads Yahoo Finance through the optional ``yfinance`` package
  (``pip install yfinance``, or the ``yfinance`` extra of this package), one request per expiration.

Both use the usual proxy settings (``HTTPS_PROXY``/``HTTP_PROXY``, and the system proxy on
Windows and macOS), or an explicit ``proxy``. Quotes are delayed, and market data you
fetch is subject to the source's terms of use.
"""

from __future__ import annotations

import gzip
import http.client
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from options_research_terminal import __version__

PROVIDERS = ("cboe", "yfinance")
DEFAULT_PROVIDER = "cboe"
DEFAULT_TIMEOUT = 30.0
DEFAULT_RETRIES = 2

CBOE_URL = "https://cdn-api.cboe.com/api/global/delayed_quotes/options/{symbol}.json"
# The feed is meant for cboe.com pages: requests without this Referer get HTTP 403.
CBOE_HEADERS = {
    "Referer": "https://www.cboe.com/",
    "User-Agent": f"options-research-terminal/{__version__}",
    "Accept": "application/json",
    "Accept-Encoding": "gzip",
}

NETWORK_HINT = (
    "If this network blocks or slows the host, use a proxy (set HTTPS_PROXY or pass --proxy) "
    "or try the other provider. A chain CSV you already have can always be analyzed offline with --chain-csv."
)

# OCC option symbol: root, YYMMDD expiry, C/P, strike x 1000 in 8 digits (e.g. SPXW261218C07300000).
OCC_SYMBOL = re.compile(r"^(?P<root>[A-Z0-9.]+?)(?P<expiry>\d{6})(?P<type>[CP])(?P<strike>\d{8})$")

CBOE_COLUMNS = [
    "underlying_symbol",
    "underlying_price",
    "contract_symbol",
    "expiration",
    "dte",
    "strike",
    "option_type",
    "open_interest",
    "volume",
    "theoretical_price",
    "last_trade_price",
    "last_trade_time",
    "tick",
    "bid",
    "bid_size",
    "ask",
    "ask_size",
    "open",
    "high",
    "low",
    "prev_close",
    "change",
    "change_percent",
    "implied_volatility",
    "delta",
    "gamma",
    "theta",
    "vega",
    "rho",
]

YFINANCE_COLUMNS = [
    "underlying_symbol",
    "underlying_price",
    "contract_symbol",
    "expiration",
    "dte",
    "strike",
    "option_type",
    "open_interest",
    "volume",
    "last_trade_price",
    "last_trade_time",
    "bid",
    "ask",
    "change",
    "change_percent",
    "implied_volatility",
    "in_the_money",
    "currency",
]

_RETRY_STATUS = {408, 425, 429, 500, 502, 503, 504}


class FetchError(RuntimeError):
    """A chain could not be downloaded. The message says why and what to try."""


def new_york_today() -> date:
    """Today's date on US exchanges, which days to expiry are counted from."""
    return pd.Timestamp.now(tz="America/New_York").date()


# --------------------------------------------------------------------------- HTTP


def http_get(
    url: str,
    headers: dict[str, str] | None = None,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    retries: int = DEFAULT_RETRIES,
    proxy: str | None = None,
) -> bytes:
    """GET ``url`` and return the body, decompressed if it was gzipped.

    Connection failures, timeouts and transient HTTP errors (429 and 5xx) are retried
    ``retries`` times with backoff. Other HTTP errors raise ``urllib.error.HTTPError``;
    a host that stays unreachable raises :class:`FetchError`.
    """
    handlers = [urllib.request.ProxyHandler({"http": proxy, "https": proxy})] if proxy else []
    opener = urllib.request.build_opener(*handlers)
    request = urllib.request.Request(url, headers=headers or {})
    host = urllib.parse.urlsplit(url).hostname
    for attempt in range(retries + 1):
        try:
            with opener.open(request, timeout=timeout) as response:
                body = response.read()
                if response.headers.get("Content-Encoding", "").lower() == "gzip":
                    body = gzip.decompress(body)
                return body
        except urllib.error.HTTPError as exc:
            if exc.code not in _RETRY_STATUS or attempt == retries:
                raise
        except (urllib.error.URLError, OSError, http.client.HTTPException, EOFError) as exc:
            if attempt == retries:
                reason = getattr(exc, "reason", None) or exc
                tries = f" after {retries + 1} attempts" if retries else ""
                slow = " Allow more time with --timeout." if isinstance(reason, TimeoutError) else ""
                raise FetchError(
                    f"Could not reach {host}{tries}: {str(reason).rstrip('.')}.{slow} {NETWORK_HINT}"
                ) from exc
        time.sleep(min(2**attempt, 8))
    raise AssertionError("unreachable")


# --------------------------------------------------------------------------- Cboe


def _cboe_candidates(symbol: str) -> list[str]:
    """Cboe spells index symbols with a leading underscore (_SPX) and share classes with a dot (BRK.B)."""
    clean = symbol.strip().upper().lstrip("^").replace("-", ".")
    return [clean] if clean.startswith("_") else [clean, f"_{clean}"]


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _whole(value: Any) -> int | None:
    number = _number(value)
    return None if number is None else int(number)


def cboe_to_frame(payload: dict[str, Any], today: date | None = None) -> pd.DataFrame:
    """Turn a Cboe delayed-quotes response into a chain with :data:`CBOE_COLUMNS`.

    The feed keeps recently expired contracts for a few days; they are dropped.
    """
    today = today or new_york_today()
    data = payload.get("data") or {}
    spot = _number(data.get("current_price")) or _number(data.get("close"))
    underlying = str(data.get("symbol") or payload.get("symbol") or "").lstrip("^_")

    rows = []
    for item in data.get("options") or []:
        match = OCC_SYMBOL.match(str(item.get("option", "")))
        if not match:
            continue
        expiration = datetime.strptime(match["expiry"], "%y%m%d").date()
        if expiration < today:
            continue
        change_percent = _number(item.get("percent_change"))
        last_trade_time = item.get("last_trade_time")
        rows.append(
            {
                "underlying_symbol": underlying,
                "underlying_price": spot,
                "contract_symbol": item["option"],
                "expiration": expiration.isoformat(),
                "dte": (expiration - today).days,
                "strike": int(match["strike"]) / 1000,
                "option_type": "call" if match["type"] == "C" else "put",
                "open_interest": _whole(item.get("open_interest")),
                "volume": _whole(item.get("volume")),
                "theoretical_price": _number(item.get("theo")),
                "last_trade_price": _number(item.get("last_trade_price")),
                "last_trade_time": str(last_trade_time).replace("T", " ") if last_trade_time else None,
                "tick": item.get("tick"),
                "bid": _number(item.get("bid")),
                "bid_size": _whole(item.get("bid_size")),
                "ask": _number(item.get("ask")),
                "ask_size": _whole(item.get("ask_size")),
                "open": _number(item.get("open")),
                "high": _number(item.get("high")),
                "low": _number(item.get("low")),
                "prev_close": _number(item.get("prev_day_close")),
                "change": _number(item.get("change")),
                "change_percent": None if change_percent is None else change_percent / 100,
                "implied_volatility": _number(item.get("iv")),
                "delta": _number(item.get("delta")),
                "gamma": _number(item.get("gamma")),
                "theta": _number(item.get("theta")),
                "vega": _number(item.get("vega")),
                "rho": _number(item.get("rho")),
            },
        )

    frame = pd.DataFrame(rows, columns=CBOE_COLUMNS)
    for column in ["open_interest", "volume", "bid_size", "ask_size"]:
        frame[column] = frame[column].astype("Int64")
    return frame.sort_values(["expiration", "option_type", "strike"], ignore_index=True)


def fetch_cboe(
    symbol: str,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    retries: int = DEFAULT_RETRIES,
    proxy: str | None = None,
    today: date | None = None,
) -> pd.DataFrame:
    """Download every listed contract for ``symbol`` from Cboe's delayed-quotes feed."""
    tried = []
    for candidate in _cboe_candidates(symbol):
        url = CBOE_URL.format(symbol=urllib.parse.quote(candidate))
        try:
            body = http_get(url, CBOE_HEADERS, timeout=timeout, retries=retries, proxy=proxy)
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 404):
                tried.append(candidate)
                continue
            raise FetchError(f"Cboe answered HTTP {exc.code} for {candidate}. {NETWORK_HINT}") from exc
        try:
            payload = json.loads(body)
        except ValueError as exc:
            raise FetchError(
                f"Cboe's reply for {candidate} is not JSON. A proxy, firewall or sign-in page may be "
                f"intercepting the request. {NETWORK_HINT}"
            ) from exc
        return cboe_to_frame(payload, today)

    raise FetchError(
        f"Cboe has no delayed option quotes for {symbol} (tried {', '.join(tried)}). Check the symbol. "
        f"If well-known symbols such as SPY fail too, Cboe is refusing requests from this network. {NETWORK_HINT}"
    )


# --------------------------------------------------------------------------- Yahoo Finance


def _yfinance_candidates(symbol: str) -> list[str]:
    """Yahoo spells share classes with a dash (BRK-B) and indices with a caret (^SPX)."""
    clean = symbol.strip().upper().lstrip("_").replace(".", "-")
    return [clean] if clean.startswith("^") else [clean, f"^{clean}"]


def fetch_yfinance(
    symbol: str,
    *,
    max_dte: int | None = None,
    retries: int = DEFAULT_RETRIES,
    proxy: str | None = None,
    today: date | None = None,
) -> pd.DataFrame:
    """Download the chain for ``symbol`` from Yahoo Finance, one expiration at a time.

    Expirations more than ``max_dte`` days out are skipped, which also saves requests.
    """
    try:
        import yfinance as yf
    except ImportError as exc:
        raise FetchError(
            "The yfinance provider needs the yfinance package: pip install yfinance. "
            "The default cboe provider needs nothing extra."
        ) from exc

    today = today or new_york_today()
    if proxy:
        yf.config.network.proxy = proxy
    yf.config.network.retries = retries

    def failed(what: str, exc: Exception) -> FetchError:
        return FetchError(f"Yahoo Finance request for {what} failed: {str(exc).rstrip('.')}. {NETWORK_HINT}")

    ticker, expirations, used = None, (), ""
    for candidate in _yfinance_candidates(symbol):
        ticker = yf.Ticker(candidate)
        try:
            expirations = ticker.options
        except Exception as exc:
            raise failed(candidate, exc) from exc
        if expirations:
            used = candidate
            break
    if not expirations:
        tried = ", ".join(_yfinance_candidates(symbol))
        raise FetchError(f"Yahoo Finance lists no options for {symbol} (tried {tried}). Check the symbol.")

    frames, quote = [], {}
    for expiration in expirations:
        dte = (date.fromisoformat(expiration) - today).days
        if max_dte is not None and dte > max_dte:
            continue
        try:
            chain = ticker.option_chain(expiration)
        except Exception as exc:
            raise failed(f"{used} {expiration}", exc) from exc
        quote = chain.underlying or quote
        for option_type, part in (("call", chain.calls), ("put", chain.puts)):
            if part is not None and not part.empty:
                frames.append(part.assign(option_type=option_type, expiration=expiration, dte=dte))

    if not frames:
        return pd.DataFrame(columns=YFINANCE_COLUMNS)
    raw = pd.concat(frames, ignore_index=True)
    last_trade = pd.to_datetime(raw["lastTradeDate"], utc=True).dt.tz_convert("America/New_York")
    frame = pd.DataFrame(
        {
            "underlying_symbol": used.lstrip("^"),
            "underlying_price": _number(quote.get("regularMarketPrice")),
            "contract_symbol": raw["contractSymbol"],
            "expiration": raw["expiration"],
            "dte": raw["dte"],
            "strike": raw["strike"],
            "option_type": raw["option_type"],
            "open_interest": raw["openInterest"],
            "volume": raw["volume"],
            "last_trade_price": raw["lastPrice"],
            "last_trade_time": last_trade,
            "bid": raw["bid"],
            "ask": raw["ask"],
            "change": raw["change"],
            "change_percent": raw["percentChange"] / 100,
            "implied_volatility": raw["impliedVolatility"],
            "in_the_money": raw["inTheMoney"],
            "currency": raw["currency"],
        },
        columns=YFINANCE_COLUMNS,
    )
    for column in ["open_interest", "volume"]:
        frame[column] = pd.to_numeric(frame[column], errors="coerce").round().astype("Int64")
    return frame.sort_values(["expiration", "option_type", "strike"], ignore_index=True)


# --------------------------------------------------------------------------- entry points


def download_chain(
    symbol: str,
    provider: str = DEFAULT_PROVIDER,
    *,
    max_dte: int | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    retries: int = DEFAULT_RETRIES,
    proxy: str | None = None,
) -> pd.DataFrame:
    """Return the current chain for ``symbol`` from ``provider`` (``"cboe"`` or ``"yfinance"``).

    Expirations more than ``max_dte`` days out are dropped when it is given.
    """
    if provider == "cboe":
        frame = fetch_cboe(symbol, timeout=timeout, retries=retries, proxy=proxy)
        if max_dte is not None:
            frame = frame[frame["dte"] <= max_dte].reset_index(drop=True)
        return frame
    if provider == "yfinance":
        return fetch_yfinance(symbol, max_dte=max_dte, retries=retries, proxy=proxy)
    raise ValueError(f"Unknown provider {provider!r}; choose one of {', '.join(PROVIDERS)}.")


def fetch_chain(
    symbol: str,
    provider: str = DEFAULT_PROVIDER,
    output_dir: str | Path = "data/chains",
    *,
    max_dte: int | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    retries: int = DEFAULT_RETRIES,
    proxy: str | None = None,
) -> Path:
    """Download a chain and write it to ``<output_dir>/<SYMBOL>_<provider>_<timestamp>.csv``."""
    frame = download_chain(symbol, provider, max_dte=max_dte, timeout=timeout, retries=retries, proxy=proxy)
    if frame.empty:
        raise FetchError(f"{provider} returned no option contracts for {symbol}.")

    name = re.sub(r"[^A-Z0-9.-]", "", symbol.upper()) or "chain"
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / f"{name}_{provider}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    frame.to_csv(output, index=False)
    return output.resolve()
