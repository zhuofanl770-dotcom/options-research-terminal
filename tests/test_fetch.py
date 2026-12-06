from __future__ import annotations

import gzip
import json
import sys
import urllib.error
import urllib.request
from collections import namedtuple
from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

from options_research_terminal import fetch
from options_research_terminal.fetch import CBOE_COLUMNS, YFINANCE_COLUMNS, FetchError

TODAY = date(2027, 1, 4)


def cboe_quote(option: str, **overrides) -> dict:
    quote = {
        "option": option,
        "bid": 50.1,
        "bid_size": 10.0,
        "ask": 51.3,
        "ask_size": 12.0,
        "iv": 0.155,
        "open_interest": 1200.0,
        "volume": 300.0,
        "delta": 0.52,
        "gamma": 0.001,
        "vega": 3.1,
        "theta": -2.5,
        "rho": 1.1,
        "theo": 50.7,
        "change": -1.2,
        "open": 52.0,
        "high": 53.0,
        "low": 49.0,
        "tick": "down",
        "last_trade_price": 50.8,
        "last_trade_time": "2027-01-04T15:59:50",
        "percent_change": -2.3,
        "prev_day_close": 52.0,
    }
    quote.update(overrides)
    return quote


def cboe_payload(**data_overrides) -> dict:
    data = {
        "symbol": "^SPX",
        "current_price": 5000.5,
        "close": 4999.0,
        "options": [
            cboe_quote("SPXW270115C05000000"),
            cboe_quote("SPX270115P04950000", iv=0.0, last_trade_time=None),
            cboe_quote("SPX261231C05000000"),  # expired before TODAY
            cboe_quote("not-an-occ-symbol"),
        ],
    }
    data.update(data_overrides)
    return {"timestamp": "2027-01-04 16:15:00", "symbol": "_SPX", "data": data}


def http_error(url: str, code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(url, code, "error", {}, None)


# --------------------------------------------------------------------------- Cboe parsing


def test_cboe_to_frame_maps_fields():
    frame = fetch.cboe_to_frame(cboe_payload(), today=TODAY)

    assert list(frame.columns) == CBOE_COLUMNS
    assert list(frame["contract_symbol"]) == ["SPXW270115C05000000", "SPX270115P04950000"]
    call, put = frame.iloc[0], frame.iloc[1]
    assert call["underlying_symbol"] == "SPX"
    assert call["underlying_price"] == 5000.5
    assert call["expiration"] == "2027-01-15"
    assert call["dte"] == 11
    assert call["strike"] == 5000.0
    assert put["strike"] == 4950.0
    assert (call["option_type"], put["option_type"]) == ("call", "put")
    assert call["open_interest"] == 1200
    assert call["implied_volatility"] == 0.155
    assert call["theoretical_price"] == 50.7
    assert call["prev_close"] == 52.0
    assert call["change_percent"] == pytest.approx(-0.023)
    assert call["last_trade_time"] == "2027-01-04 15:59:50"
    assert pd.isna(put["last_trade_time"])


def test_cboe_to_frame_uses_close_without_current_price():
    frame = fetch.cboe_to_frame(cboe_payload(current_price=None), today=TODAY)
    assert (frame["underlying_price"] == 4999.0).all()


def test_cboe_to_frame_of_empty_reply_has_the_columns():
    frame = fetch.cboe_to_frame({"data": {"options": []}}, today=TODAY)
    assert frame.empty
    assert list(frame.columns) == CBOE_COLUMNS


@pytest.mark.parametrize(
    ("symbol", "expected"),
    [("aapl", ["AAPL", "_AAPL"]), ("^spx", ["SPX", "_SPX"]), ("_SPX", ["_SPX"]), ("brk-b", ["BRK.B", "_BRK.B"])],
)
def test_cboe_symbol_spellings(symbol, expected):
    assert fetch._cboe_candidates(symbol) == expected


# --------------------------------------------------------------------------- Cboe download


def test_fetch_cboe_retries_index_symbols_with_underscore(monkeypatch):
    seen = []

    def fake_get(url, headers, **kwargs):
        seen.append((url, headers, kwargs))
        if url.endswith("/SPX.json"):
            raise http_error(url, 403)
        return json.dumps(cboe_payload()).encode()

    monkeypatch.setattr(fetch, "http_get", fake_get)
    frame = fetch.fetch_cboe("SPX", timeout=5, proxy="http://proxy:1", today=TODAY)

    assert [url.rsplit("/", 1)[1] for url, _, _ in seen] == ["SPX.json", "_SPX.json"]
    assert seen[0][1]["Referer"] == "https://www.cboe.com/"
    assert seen[0][2]["proxy"] == "http://proxy:1"
    assert seen[0][2]["timeout"] == 5
    assert len(frame) == 2


def test_fetch_cboe_unknown_symbol(monkeypatch):
    def refuse(url, headers, **kwargs):
        raise http_error(url, 403)

    monkeypatch.setattr(fetch, "http_get", refuse)
    with pytest.raises(FetchError, match="tried ZZZZ, _ZZZZ"):
        fetch.fetch_cboe("zzzz")


def test_fetch_cboe_server_error_is_explained(monkeypatch):
    def broken(url, headers, **kwargs):
        raise http_error(url, 500)

    monkeypatch.setattr(fetch, "http_get", broken)
    with pytest.raises(FetchError, match="HTTP 500"):
        fetch.fetch_cboe("SPY")


def test_fetch_cboe_rejects_a_non_json_reply(monkeypatch):
    monkeypatch.setattr(fetch, "http_get", lambda url, headers, **kw: b"<html>Sign in to the Wi-Fi</html>")
    with pytest.raises(FetchError, match="not JSON"):
        fetch.fetch_cboe("SPY")


# --------------------------------------------------------------------------- HTTP


class FakeResponse:
    def __init__(self, body: bytes, headers: dict | None = None):
        self.body = body
        self.headers = headers or {}

    def read(self) -> bytes:
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeOpener:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.requests = []

    def open(self, request, timeout):
        self.requests.append((request, timeout))
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@pytest.fixture
def opener(monkeypatch):
    """Replace urllib's opener; set ``.outcomes`` to the responses or exceptions to produce."""
    fake = FakeOpener([])
    fake.handlers = None
    fake.sleeps = []

    def build_opener(*handlers):
        fake.handlers = handlers
        return fake

    monkeypatch.setattr(fetch.urllib.request, "build_opener", build_opener)
    monkeypatch.setattr(fetch.time, "sleep", fake.sleeps.append)
    return fake


def test_http_get_decompresses_gzip(opener):
    opener.outcomes = [FakeResponse(gzip.compress(b'{"a": 1}'), {"Content-Encoding": "gzip"})]
    assert fetch.http_get("https://example.com/x.json", {"Referer": "r"}, timeout=7) == b'{"a": 1}'
    request, timeout = opener.requests[0]
    assert timeout == 7
    assert request.get_header("Referer") == "r"


def test_http_get_retries_connection_problems(opener):
    opener.outcomes = [urllib.error.URLError("reset"), TimeoutError("timed out"), FakeResponse(b"ok")]
    assert fetch.http_get("https://example.com", retries=2) == b"ok"
    assert opener.sleeps == [1, 2]


def test_http_get_retries_rate_limits_but_not_refusals(opener):
    opener.outcomes = [http_error("https://example.com", 429), FakeResponse(b"ok")]
    assert fetch.http_get("https://example.com") == b"ok"

    opener.outcomes = [http_error("https://example.com", 403)]
    opener.requests.clear()
    with pytest.raises(urllib.error.HTTPError):
        fetch.http_get("https://example.com")
    assert len(opener.requests) == 1


def test_http_get_gives_up_with_advice(opener):
    opener.outcomes = [urllib.error.URLError(ConnectionRefusedError("refused"))] * 3
    with pytest.raises(FetchError, match="Could not reach example.com after 3 attempts: refused.*HTTPS_PROXY"):
        fetch.http_get("https://example.com/x", retries=2)


def test_http_get_suggests_more_time_after_a_timeout(opener):
    opener.outcomes = [urllib.error.URLError(TimeoutError("timed out"))]
    with pytest.raises(FetchError, match="--timeout"):
        fetch.http_get("https://example.com", retries=0)


def test_http_get_uses_an_explicit_proxy(opener):
    opener.outcomes = [FakeResponse(b"ok")]
    fetch.http_get("https://example.com", proxy="http://127.0.0.1:7890")
    (handler,) = opener.handlers
    assert isinstance(handler, urllib.request.ProxyHandler)
    assert handler.proxies == {"http": "http://127.0.0.1:7890", "https": "http://127.0.0.1:7890"}


def test_http_get_leaves_default_proxy_handling_alone(opener):
    opener.outcomes = [FakeResponse(b"ok")]
    fetch.http_get("https://example.com")
    assert opener.handlers == ()


# --------------------------------------------------------------------------- Yahoo Finance

Options = namedtuple("Options", ["calls", "puts", "underlying"])


def yahoo_side(prefix: str, strikes: list[float], volume: float | None = 10.0) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "contractSymbol": [f"{prefix}{int(k * 1000):08d}" for k in strikes],
            "lastTradeDate": pd.to_datetime(["2027-01-04 20:59:00"] * len(strikes), utc=True),
            "strike": strikes,
            "lastPrice": [2.5] * len(strikes),
            "bid": [2.4] * len(strikes),
            "ask": [2.6] * len(strikes),
            "change": [0.1] * len(strikes),
            "percentChange": [4.0] * len(strikes),
            "volume": [volume] * len(strikes),
            "openInterest": [150.0] * len(strikes),
            "impliedVolatility": [0.3] * len(strikes),
            "inTheMoney": [False] * len(strikes),
            "contractSize": ["REGULAR"] * len(strikes),
            "currency": ["USD"] * len(strikes),
        },
    )


@pytest.fixture
def fake_yfinance(monkeypatch):
    chains = {
        "2027-01-15": Options(
            yahoo_side("AAPL270115C", [100.0, 105.0], volume=float("nan")),
            yahoo_side("AAPL270115P", [95.0]),
            {"regularMarketPrice": 101.25},
        ),
        "2027-12-17": Options(yahoo_side("AAPL271217C", [120.0]), yahoo_side("AAPL271217P", [80.0]), {}),
    }
    module = SimpleNamespace(
        config=SimpleNamespace(network=SimpleNamespace(proxy=None, retries=0)),
        listed={"AAPL": tuple(chains)},
        calls=[],
    )

    class Ticker:
        def __init__(self, symbol):
            self.symbol = symbol

        @property
        def options(self):
            return module.listed.get(self.symbol, ())

        def option_chain(self, expiration):
            module.calls.append((self.symbol, expiration))
            return chains[expiration]

    module.Ticker = Ticker
    monkeypatch.setitem(sys.modules, "yfinance", module)
    return module


def test_fetch_yfinance_maps_fields(fake_yfinance):
    frame = fetch.fetch_yfinance("aapl", proxy="http://proxy:1", today=TODAY)

    assert list(frame.columns) == YFINANCE_COLUMNS
    assert len(frame) == 5
    first = frame.iloc[0]
    assert first["underlying_symbol"] == "AAPL"
    assert first["underlying_price"] == 101.25
    assert first["expiration"] == "2027-01-15"
    assert first["dte"] == 11
    assert first["option_type"] == "call"
    assert first["change_percent"] == pytest.approx(0.04)
    assert str(first["last_trade_time"]) == "2027-01-04 15:59:00-05:00"
    assert str(frame["open_interest"].dtype) == "Int64"
    assert frame["volume"].isna().sum() == 2
    assert fake_yfinance.config.network.proxy == "http://proxy:1"


def test_fetch_yfinance_skips_far_expirations(fake_yfinance):
    frame = fetch.fetch_yfinance("AAPL", max_dte=30, today=TODAY)
    assert set(frame["expiration"]) == {"2027-01-15"}
    assert fake_yfinance.calls == [("AAPL", "2027-01-15")]


def test_fetch_yfinance_tries_the_index_spelling(fake_yfinance):
    fake_yfinance.listed = {"^SPX": fake_yfinance.listed["AAPL"]}
    frame = fetch.fetch_yfinance("SPX", today=TODAY)
    assert fake_yfinance.calls[0][0] == "^SPX"
    assert (frame["underlying_symbol"] == "SPX").all()


def test_fetch_yfinance_unknown_symbol(fake_yfinance):
    with pytest.raises(FetchError, match=r"lists no options for ZZZZ \(tried ZZZZ, \^ZZZZ\)"):
        fetch.fetch_yfinance("ZZZZ", today=TODAY)


def test_fetch_yfinance_network_error_is_explained(fake_yfinance):
    class Offline:
        def __init__(self, symbol):
            pass

        @property
        def options(self):
            raise ConnectionError("Failed to connect to query2.finance.yahoo.com.")

    fake_yfinance.Ticker = Offline
    with pytest.raises(FetchError, match=r"yahoo.com\. If this network"):
        fetch.fetch_yfinance("AAPL", today=TODAY)


def test_fetch_yfinance_without_the_package(monkeypatch):
    monkeypatch.setitem(sys.modules, "yfinance", None)  # makes `import yfinance` raise ImportError
    with pytest.raises(FetchError, match="pip install yfinance"):
        fetch.fetch_yfinance("AAPL")


# --------------------------------------------------------------------------- saving


def test_fetch_chain_writes_csv(monkeypatch, tmp_path):
    monkeypatch.setattr(fetch, "fetch_cboe", lambda symbol, **kw: fetch.cboe_to_frame(cboe_payload(), TODAY))

    path = fetch.fetch_chain("^spx", "cboe", tmp_path)

    assert path.parent == tmp_path.resolve()
    assert path.name.startswith("SPX_cboe_")
    saved = pd.read_csv(path)
    assert list(saved.columns) == CBOE_COLUMNS
    assert len(saved) == 2


def test_fetch_chain_applies_max_dte_and_refuses_an_empty_result(monkeypatch, tmp_path):
    monkeypatch.setattr(fetch, "fetch_cboe", lambda symbol, **kw: fetch.cboe_to_frame(cboe_payload(), TODAY))
    with pytest.raises(FetchError, match="no option contracts"):
        fetch.fetch_chain("SPX", "cboe", tmp_path, max_dte=5)
    assert list(tmp_path.iterdir()) == []


def test_download_chain_unknown_provider():
    with pytest.raises(ValueError, match="cboe, yfinance"):
        fetch.download_chain("AAPL", "openbb")
