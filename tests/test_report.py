from __future__ import annotations

from datetime import datetime

import pandas as pd

from options_research_terminal.report import STRUCTURE_ORDER, build_report, markdown_table
from options_research_terminal.structures import StructureFilters, analyze_structures


def test_report_sections_and_source(scored_sample):
    structures = analyze_structures(scored_sample)
    report = build_report(
        scored_sample,
        structures,
        source_name="sample_chain_analyzed.csv",
        generated_at=datetime(2027, 1, 4, 16, 0),
    )

    assert report.startswith("# Options Research Report: DEMO")
    assert "- Generated: 2027-01-04 16:00:00" in report
    assert "- Source: `sample_chain_analyzed.csv`" in report
    assert f"- Candidate structures generated: `{len(structures)}`" in report
    for structure_type in STRUCTURE_ORDER:
        assert f"## {structure_type}" in report
    assert "not investment advice" in report


def test_report_when_nothing_passes(scored_sample):
    filters = StructureFilters(min_liquidity_score=101)
    report = build_report(scored_sample, analyze_structures(scored_sample, filters), filters, source_name="x.csv")
    assert "_No structures passed the filters._" in report
    assert "- Contracts passing liquidity filters: `0`" in report


def test_markdown_table_escapes_pipes():
    table = markdown_table(pd.DataFrame({"legs": ["BUY 1 A | SELL 1 B"], "x": [1.23456]}), ["legs", "x"])
    assert table.splitlines()[2] == "| BUY 1 A / SELL 1 B | 1.235 |"


def test_markdown_table_empty():
    assert markdown_table(pd.DataFrame(), ["a"]) == "_No rows._"
