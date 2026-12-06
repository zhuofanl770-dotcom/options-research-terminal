# Options Research Terminal

[English](README.md)

一套美股个股和指数期权的研究流程：从 Cboe 或 Yahoo Finance 下载延时期权链，计算隐含波动率和希腊字母，给每个合约的可交易程度打分，生成候选的垂直价差、跨式、宽跨式和日历价差，最后输出 Markdown 报告和可交互的 Plotly 仪表盘。

> **不构成投资建议。** 这是研究工具。输出是基于模型的近似值，所依赖的行情数据可能有延迟或错误，任何结果都不是交易建议。

## 功能

```
fetch ──► analyze ──► liquidity ──► structures ──► report (.md)
Cboe 或   中间价、价差、  0-100 评分     垂直价差、       dashboard (.html)
Yahoo     IV、希腊字母    及档位          跨式、宽跨式、
                                       日历价差
```

| 步骤 | 新增内容 |
| --- | --- |
| `fetch` | 从 Cboe 延时行情（默认）或 Yahoo Finance 下载原始期权链 CSV |
| `analyze` | `mid`、`spread`、`spread_pct`、`iv_mid`（由中间价反解）、`iv_used`、`delta_calc`、`gamma_calc`、`theta_calc`、`vega_calc`、`rho`、`moneyness` |
| `liquidity` | `liquidity_score`（0-100）、`liquidity_bucket`、`has_two_sided_market` |
| `structures` | 候选组合及其成本、最大盈亏、盈亏平衡点、净希腊字母和 `candidate_score` |
| `report` | Markdown 报告：流动性最好的合约，以及每类组合的前几名 |
| `dashboard` | 按行权价的 IV、流动性分布、风险收益散点图、到期损益曲线 |

## 安装

需要 Python 3.11 或更高版本，此外什么都不用装：不需要 API key、账号或编译器。

```bash
git clone https://github.com/zhuofanl770-dotcom/options-research-terminal.git
cd options-research-terminal
python -m venv .venv
source .venv/bin/activate      # Windows：.venv\Scripts\activate
pip install .                  # 要用 Yahoo Finance 数据源：pip install ".[yfinance]"
```

用 [uv](https://docs.astral.sh/uv/) 的话，改成 `uv sync --no-dev`（或 `uv sync --no-dev --extra yfinance`），后面的命令前加 `uv run`。

## 快速上手（无需数据）

仓库自带一个虚构标的 `DEMO` 的合成期权链，可以离线跑通整个流程：

```bash
options-research-terminal run --chain-csv examples/sample_chain.csv
```

结果写入 `data/`、`reports/` 和 `visuals/`，这几个目录已被 git 忽略。用浏览器打开 `visuals/sample_chain_analyzed_dashboard.html` 即可查看仪表盘。

## 实时数据

```bash
options-research-terminal run SPY --min-dte 7 --max-dte 60 --min-oi 10   # 默认数据源 Cboe
options-research-terminal run SPX                                         # 指数期权也可以
options-research-terminal run AAPL --provider yfinance                    # Yahoo Finance
```

| `--provider` | 额外依赖 | 每个标的的请求数 | 说明 |
| --- | --- | --- | --- |
| `cboe`（默认） | 无 | 1 次（压缩后约 1-2 MB） | 全部挂牌合约，附带 Cboe 的 IV 和希腊字母 |
| `yfinance` | `pip install ".[yfinance]"` | 每个到期日 1 次 | 短时间请求太多可能被 Yahoo 限流 |

两个数据源都是延时行情，不是实时行情。`--max-dte` 同时限制下载和保存的到期日范围。标的代码按常见写法输入即可（`SPX`、`BRK-B` 或 `BRK.B`），程序会转换成各数据源自己的写法。

请按标的设置 `--risk-free-rate` 和 `--dividend-yield`，默认值分别是 4.5% 和 0%。

### 受限或缓慢的网络

- **代理。** 设置环境变量 `HTTPS_PROXY`（例如 `http://127.0.0.1:7890`），或传 `--proxy`。Cboe 数据源在 Windows 和 macOS 上也会使用系统代理。
- **网络慢。** 连接失败会自动重试两次，间隔逐次加长；下载经常卡住时调大 `--timeout`（秒，默认 30）。
- **某个数据源被墙。** 换一个 `--provider`。例如在中国大陆，不挂代理一般访问不了 Yahoo Finance。
- **完全无法联网。** 任何包含[输入列](#计算方法)的 CSV 都能用 `--chain-csv` 离线分析，可以在一台机器上下载、另一台机器上分析。OpenBB 的 `obb.derivatives.options.chains` 保存的期权链列名相同，也能直接用。
- **离线查看仪表盘。** 仪表盘默认把 plotly.js 内嵌进 HTML（每个文件约 5 MB），不联网也能打开。`--plotly-js cdn` 生成体积很小的文件，打开时从 cdn.plot.ly 加载 plotly.js。

## 命令

| 命令 | 输入 | 输出（默认位置） |
| --- | --- | --- |
| `run [SYMBOL]` 或 `run --chain-csv FILE` | 要拉取的标的，或已保存的期权链 | 下面所有输出 |
| `fetch SYMBOL` | | `data/chains/<SYMBOL>_<provider>_<时间戳>.csv` |
| `analyze CHAIN_CSV` | 原始期权链 | `data/analyzed/<文件名>_analyzed.csv` |
| `liquidity ANALYZED_CSV` | 分析后的期权链 | `data/liquidity/<文件名>_liquidity.csv` |
| `structures ANALYZED_CSV` | 分析后的期权链 | `data/structures/<文件名>_structures.csv` |
| `report ANALYZED_CSV` | 分析后的期权链 | `reports/<文件名>_report.md` |
| `dashboard ANALYZED_CSV` | 分析后的期权链，可选 `--structures-csv` | `visuals/<文件名>_dashboard.html` |

`ort` 是同一个命令的简写，比如 `ort run SPY`。运行 `options-research-terminal <命令> --help` 查看全部参数。也可以在 Python 里直接调用：`enrich_chain`、`score_chain`、`analyze_structures`、`build_report` 和 `build_dashboard` 都以 pandas DataFrame 为输入。

## 计算方法

**输入。** `fetch` 写出的列（与 OpenBB 的列名相同）：`underlying_symbol`、`underlying_price`、`contract_symbol`、`expiration`、`dte`、`strike`、`option_type`、`bid`、`ask`、`last_trade_price`、`open_interest`、`volume`，`implied_volatility` 可选。

**中间价。** 买卖双边都有报价时取中点，否则依次取卖价、买价、最近成交价。

**隐含波动率。** 数据源给出的 IV 为正时直接使用，否则用 [vollib](https://github.com/vollib/py_vollib) 由中间价反解。

**希腊字母。** vollib 的 Black-Scholes-Merton 解析公式。单位：delta 和 gamma 按标的每变动 1 美元计，theta 按每个自然日计，vega 按波动率每变动 1 个百分点计，rho 按利率每变动 1 个百分点计。计算得到的 `rho` 列会覆盖数据源自带的 `rho`；数据源自带的 `delta`、`gamma`、`theta`、`vega` 列保持原样，和 `*_calc` 列并存。

**流动性评分。** 100 ×（0.38 × 价差 + 0.24 × 持仓量 + 0.18 × 成交量 + 0.12 × 权利金大小 + 0.08 × 是否双边报价），每一项都缩放到 0-1。价差为 0% 时满分，达到或超过 15% 时为 0；持仓量和成交量按对数刻度，分别以 2,000 和 500 为满分目标。档位：excellent ≥ 80，good ≥ 65，usable ≥ 45，其余为 poor。

**组合。** 只用通过腿过滤条件的合约，默认要求流动性评分至少 55、单腿价差不超过 20%、中间价至少 0.05。成本按买在卖价、卖在买价计算。所有价格和盈亏都按每股计，乘以合约乘数（通常是 100）才是美元金额。`candidate_score` = 0.55 × 各腿平均流动性 + 9 × 盈亏比（上限 5）+ 10 ×（1 − 最宽单腿价差 / 50%）。这只是排序用的启发式分数，不是期望收益模型。

## 局限

- 用欧式 Black-Scholes-Merton 模型处理美式期权，忽略提前行权。深度实值看跌期权和临近除息的看涨期权误差会比较大。
- 无风险利率和股息率都是你给定的单一常数，没有利率曲线，也没有离散分红表。
- 日历价差没有最大盈利估计，仪表盘里的损益曲线把两条腿当作同时到期，只能作参考。
- 非交易时段的快照常有过期或单边报价，会拉大价差、压低评分。
- 这不是回测工具，除了买卖价差之外没有计入其他交易成本。

## 数据

本仓库不包含任何行情数据。`examples/sample_chain.csv` 是由 `scripts/make_sample_chain.py` 生成的合成数据。你下载的数据受数据源（Cboe 或 Yahoo）使用条款约束，一般不允许再分发，请不要把拉取的数据放进公开仓库。默认输出目录已经加入 `.gitignore`。

## 开发

```bash
uv sync
uv run pytest
uv run ruff check
uv run ruff format --check
```

测试用合成期权链离线运行，并会用 QuantLib 交叉验证 vollib 的价格和希腊字母。

## 许可证

[MIT](LICENSE)
