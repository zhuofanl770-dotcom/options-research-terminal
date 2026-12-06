from __future__ import annotations

import math

import pandas as pd
import pytest
from conftest import contract

from options_research_terminal.structures import StructureFilters, analyze_structures


@pytest.fixture
def chain() -> pd.DataFrame:
    return pd.DataFrame(
        [
            contract(contract_symbol="C100", strike=100.0, option_type="call", bid=4.9, ask=5.1),
            contract(contract_symbol="C105", strike=105.0, option_type="call", bid=2.4, ask=2.6),
            contract(contract_symbol="P95", strike=95.0, option_type="put", bid=1.9, ask=2.1),
            contract(contract_symbol="P100", strike=100.0, option_type="put", bid=3.9, ask=4.1),
        ],
    )


def one(structures: pd.DataFrame, structure_type: str, legs: str) -> pd.Series:
    match = structures[(structures["structure_type"] == structure_type) & (structures["legs"] == legs)]
    assert len(match) == 1, f"expected one {structure_type} with legs {legs!r}"
    return match.iloc[0]


def test_call_verticals(chain):
    s = analyze_structures(chain)

    debit = one(s, "call_debit_spread", "BUY 1 C100 | SELL 1 C105")
    assert debit["net_debit"] == pytest.approx(5.1 - 2.4)
    assert debit["max_loss"] == pytest.approx(2.7)
    assert debit["max_profit"] == pytest.approx(5 - 2.7)
    assert debit["breakeven_low"] == pytest.approx(102.7)
    assert debit["reward_risk"] == pytest.approx(round(2.3 / 2.7, 4))

    credit = one(s, "call_credit_spread", "SELL 1 C100 | BUY 1 C105")
    assert credit["net_credit"] == pytest.approx(4.9 - 2.6)
    assert credit["max_profit"] == pytest.approx(2.3)
    assert credit["max_loss"] == pytest.approx(2.7)
    assert credit["breakeven_low"] == pytest.approx(102.3)


def test_put_verticals(chain):
    s = analyze_structures(chain)

    debit = one(s, "put_debit_spread", "BUY 1 P100 | SELL 1 P95")
    assert debit["net_debit"] == pytest.approx(4.1 - 1.9)
    assert debit["max_profit"] == pytest.approx(5 - 2.2)
    assert debit["breakeven_low"] == pytest.approx(97.8)

    credit = one(s, "put_credit_spread", "SELL 1 P100 | BUY 1 P95")
    assert credit["net_credit"] == pytest.approx(3.9 - 2.1)
    assert credit["max_loss"] == pytest.approx(5 - 1.8)
    assert credit["breakeven_low"] == pytest.approx(98.2)


def test_straddle(chain):
    straddle = one(analyze_structures(chain), "long_straddle", "BUY 1 C100 | BUY 1 P100")
    assert straddle["net_debit"] == pytest.approx(5.1 + 4.1)
    assert straddle["breakeven_low"] == pytest.approx(100 - 9.2)
    assert straddle["breakeven_high"] == pytest.approx(100 + 9.2)
    assert math.isinf(straddle["max_profit"])


def test_calendar_uses_far_ask_minus_near_bid():
    chain = pd.DataFrame(
        [
            contract(contract_symbol="NEAR", expiration="2027-02-19", dte=30, bid=3.0, ask=3.2),
            contract(contract_symbol="FAR", expiration="2027-03-19", dte=58, bid=4.4, ask=4.6),
        ],
    )
    calendar = one(analyze_structures(chain), "call_calendar", "SELL 1 NEAR | BUY 1 FAR")
    assert calendar["net_debit"] == pytest.approx(4.6 - 3.0)
    assert calendar["expiration"] == "2027-02-19 / 2027-03-19"


def test_width_limit(chain):
    s = analyze_structures(chain, StructureFilters(max_vertical_width=4))
    assert not s["structure_type"].str.contains("spread").any()


def test_illiquid_legs_are_excluded(chain):
    chain.loc[chain["contract_symbol"] == "C105", "liquidity_score"] = 10.0
    s = analyze_structures(chain)
    assert not s["legs"].str.contains("C105").any()


def test_no_liquid_contracts_gives_empty_frame(chain):
    chain["liquidity_score"] = 0.0
    assert analyze_structures(chain).empty


def test_sample_produces_every_structure_type(scored_sample):
    types = set(analyze_structures(scored_sample)["structure_type"])
    assert types == {
        "call_debit_spread",
        "call_credit_spread",
        "put_debit_spread",
        "put_credit_spread",
        "long_straddle",
        "long_strangle",
        "call_calendar",
        "put_calendar",
    }
