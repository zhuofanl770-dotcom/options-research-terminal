"""Cross-check vollib's Black-Scholes-Merton numbers against QuantLib for a European call."""

from __future__ import annotations

import pytest
from vollib.black_scholes_merton import black_scholes_merton
from vollib.black_scholes_merton.greeks.analytical import delta, gamma, theta, vega
from vollib.black_scholes_merton.implied_volatility import implied_volatility

ql = pytest.importorskip("QuantLib")

SPOT, STRIKE, DAYS, RATE, DIVIDEND, VOL = 100.0, 105.0, 45, 0.045, 0.01, 0.25


@pytest.fixture(scope="module")
def quantlib_call():
    today = ql.Date(29, 5, 2026)
    ql.Settings.instance().evaluationDate = today
    day_count = ql.Actual365Fixed()
    calendar = ql.UnitedStates(ql.UnitedStates.NYSE)

    process = ql.BlackScholesMertonProcess(
        ql.QuoteHandle(ql.SimpleQuote(SPOT)),
        ql.YieldTermStructureHandle(ql.FlatForward(today, DIVIDEND, day_count)),
        ql.YieldTermStructureHandle(ql.FlatForward(today, RATE, day_count)),
        ql.BlackVolTermStructureHandle(ql.BlackConstantVol(today, calendar, VOL, day_count)),
    )
    option = ql.VanillaOption(ql.PlainVanillaPayoff(ql.Option.Call, STRIKE), ql.EuropeanExercise(today + DAYS))
    option.setPricingEngine(ql.AnalyticEuropeanEngine(process))
    return option


def test_price_and_greeks_match_quantlib(quantlib_call):
    t = DAYS / 365
    args = ("c", SPOT, STRIKE, t, RATE, VOL, DIVIDEND)

    assert black_scholes_merton(*args) == pytest.approx(quantlib_call.NPV(), abs=1e-8)
    assert delta(*args) == pytest.approx(quantlib_call.delta(), abs=1e-8)
    assert gamma(*args) == pytest.approx(quantlib_call.gamma(), abs=1e-8)
    # vollib reports vega per vol point and theta per calendar day.
    assert vega(*args) == pytest.approx(quantlib_call.vega() / 100, abs=1e-8)
    assert theta(*args) == pytest.approx(quantlib_call.thetaPerDay(), abs=1e-6)


def test_implied_vol_round_trip():
    price = black_scholes_merton("c", SPOT, STRIKE, DAYS / 365, RATE, VOL, DIVIDEND)
    assert implied_volatility(price, SPOT, STRIKE, DAYS / 365, RATE, DIVIDEND, "c") == pytest.approx(VOL, abs=1e-8)
