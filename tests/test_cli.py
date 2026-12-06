from __future__ import annotations

import pandas as pd
import pytest

from options_research_terminal import __version__, cli, fetch
from options_research_terminal.fetch import FetchError


def test_version(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_run_on_saved_chain(sample_chain_path, tmp_path):
    code = cli.main(
        [
            "run",
            "--chain-csv",
            str(sample_chain_path),
            "--data-dir",
            str(tmp_path / "data"),
            "--reports-dir",
            str(tmp_path / "reports"),
            "--visuals-dir",
            str(tmp_path / "visuals"),
        ],
    )

    assert code == 0
    stem = "sample_chain_analyzed"
    for path in [
        tmp_path / "data" / "analyzed" / f"{stem}.csv",
        tmp_path / "data" / "liquidity" / f"{stem}_liquidity.csv",
        tmp_path / "data" / "structures" / f"{stem}_structures.csv",
        tmp_path / "reports" / f"{stem}_report.md",
        tmp_path / "visuals" / f"{stem}_dashboard.html",
    ]:
        assert path.is_file(), path
    report = (tmp_path / "reports" / f"{stem}_report.md").read_text(encoding="utf-8")
    assert str(tmp_path) not in report


def test_step_by_step_commands(sample_chain_path, tmp_path):
    assert cli.main(["analyze", str(sample_chain_path), "--output-dir", str(tmp_path / "an")]) == 0
    analyzed = tmp_path / "an" / "sample_chain_analyzed.csv"

    assert cli.main(["liquidity", str(analyzed), "--min-score", "60", "--output-dir", str(tmp_path / "liq")]) == 0
    liquidity = pd.read_csv(tmp_path / "liq" / "sample_chain_analyzed_liquidity.csv")
    assert (liquidity["liquidity_score"] >= 60).all()

    assert cli.main(["structures", str(analyzed), "--output-dir", str(tmp_path / "st")]) == 0
    structures = tmp_path / "st" / "sample_chain_analyzed_structures.csv"
    assert len(pd.read_csv(structures)) > 0

    assert cli.main(["report", str(analyzed), "--output-dir", str(tmp_path / "rep")]) == 0
    assert (tmp_path / "rep" / "sample_chain_analyzed_report.md").is_file()

    viz = tmp_path / "viz"
    assert cli.main(["dashboard", str(analyzed), "--structures-csv", str(structures), "--output-dir", str(viz)]) == 0
    assert (viz / "sample_chain_analyzed_dashboard.html").is_file()


def test_dashboard_with_empty_structures_file(sample_chain_path, tmp_path):
    cli.main(["analyze", str(sample_chain_path), "--output-dir", str(tmp_path)])
    empty = tmp_path / "empty_structures.csv"
    pd.DataFrame().to_csv(empty, index=False)

    code = cli.main(
        [
            "dashboard",
            str(tmp_path / "sample_chain_analyzed.csv"),
            "--structures-csv",
            str(empty),
            "--output-dir",
            str(tmp_path),
        ],
    )
    assert code == 0


def test_run_needs_symbol_or_chain():
    with pytest.raises(SystemExit, match="SYMBOL"):
        cli.main(["run"])


def test_fetch_failure_exits_with_the_reason(monkeypatch, tmp_path):
    def offline(*args, **kwargs):
        raise FetchError("Could not reach cdn-api.cboe.com: timed out.")

    monkeypatch.setattr(fetch, "download_chain", offline)
    with pytest.raises(SystemExit, match="Fetch failed: Could not reach cdn-api.cboe.com"):
        cli.main(["fetch", "SPY", "--output-dir", str(tmp_path)])


def test_fetch_rejects_unknown_provider(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["fetch", "SPY", "--provider", "openbb"])
    assert exc.value.code == 2
    assert "invalid choice" in capsys.readouterr().err


def test_run_with_symbol_downloads_then_analyzes(monkeypatch, sample_chain_path, tmp_path):
    seen = {}

    def fake_download(symbol, provider, **kwargs):
        seen.update(symbol=symbol, provider=provider, **kwargs)
        return pd.read_csv(sample_chain_path)

    monkeypatch.setattr(fetch, "download_chain", fake_download)
    code = cli.main(
        [
            "run",
            "DEMO",
            "--provider",
            "yfinance",
            "--proxy",
            "http://127.0.0.1:7890",
            "--timeout",
            "60",
            "--max-dte",
            "60",
            "--data-dir",
            str(tmp_path / "data"),
            "--reports-dir",
            str(tmp_path / "reports"),
            "--visuals-dir",
            str(tmp_path / "visuals"),
            "--plotly-js",
            "cdn",
        ],
    )

    assert code == 0
    assert seen == {
        "symbol": "DEMO",
        "provider": "yfinance",
        "max_dte": 60,
        "timeout": 60.0,
        "retries": fetch.DEFAULT_RETRIES,
        "proxy": "http://127.0.0.1:7890",
    }
    (chain,) = (tmp_path / "data" / "chains").glob("DEMO_yfinance_*.csv")
    assert (tmp_path / "reports" / f"{chain.stem}_analyzed_report.md").is_file()
    assert (tmp_path / "visuals" / f"{chain.stem}_analyzed_dashboard.html").is_file()


@pytest.mark.parametrize("mode", ["inline", "cdn", "directory"])
def test_dashboard_plotly_js_modes(mode, sample_chain_path, tmp_path):
    cli.main(["analyze", str(sample_chain_path), "--output-dir", str(tmp_path)])
    args = ["dashboard", str(tmp_path / "sample_chain_analyzed.csv"), "--output-dir", str(tmp_path / "viz")]
    if mode != "inline":
        args += ["--plotly-js", mode]
    assert cli.main(args) == 0

    html = (tmp_path / "viz" / "sample_chain_analyzed_dashboard.html").read_text(encoding="utf-8")
    assert ('src="https://cdn.plot.ly' in html) == (mode == "cdn")
    assert (len(html) > 1_000_000) == (mode == "inline")
    assert (tmp_path / "viz" / "plotly.min.js").is_file() == (mode == "directory")
