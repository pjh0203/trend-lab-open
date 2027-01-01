# trend-lab-open

[中文说明](README.zh-CN.md)

**Let an AI do long-horizon investment research, then let plain code find out whether it was any good.**

Claude researches, debates and writes forecasts. Ordinary Python fetches data, freezes the forecasts and decides what came true. The model never grades itself.

> For research and education only. Not investment advice. It places no orders and issues no buy/sell ratings. The sample tickers are not recommendations.

## Status
Early experiment. **No forecast has come due yet, so there is no evidence that this works.** Measuring that is the point, and the answer may be that the debate adds nothing over historical base rates.

## What it does
| Practice | Why |
|---|---|
| Forecasts are machine-checkable rules with a probability and a due date | No reinterpreting them later |
| Accepted forecasts go into a sha256 hash chain | Editing an old forecast raises an error |
| Every forecast is scored against its historical base rate | Being right is not enough; it must beat guessing by frequency |
| Five roles answer blind, then argue; **their exact words are archived** | Less agreeing with each other, and you can see who said what and who was more accurate |
| **Earnings checks**: "next quarter's margin >= X; if so, the stock beats its index over 60 days" | Once results are out, code settles the number, then the price reaction |
| **Pre-mortem**: assume the call was wrong a year later and work backwards | Surfaces early warning signs the verdict must address |
| **Numbered sources**: figures with a unit carry `[1]` | You can see where a number came from, and code flags missing ones |

The hash chain detects edits. It does not stop a repository owner from rewriting the whole history; use external timestamps if you need to prove that to others.

See the fictional example: [report](examples/runs/stock-DEMO-2026-09-30.md) · [debate archive](examples/debates/stock-DEMO-2026-09-30.json) · [forecasts](examples/inbox/stock-DEMO-2026-09-30.json)

## How it runs
```
Saturday  GitHub Actions (Python only): fetch -> settle due forecasts -> update scorecard and to-do list
Sunday    Claude scheduled task: read to-do list -> debate -> write report and forecasts -> push
On push   GitHub Actions: validate and freeze new forecasts
```
The research step uses scheduled tasks on a Claude subscription, so no separate API key is needed. Limits depend on your plan.

## Getting started
1. Click **Use this template** and create a **private** repository. Fetched market data is committed there and should not be redistributed publicly.
2. Edit `config/stocks.json` and `config/funds.json`. Prices are converted to SEK by default.
3. In Settings → Secrets and variables → Actions → Variables, add `LAB_ENABLED` = `true`.
4. Run the `lab` workflow once by hand to fetch history.
5. Create the scheduled task using [docs/scheduled-prompt.md](docs/scheduled-prompt.md).

Try it locally:
```
pip install -r requirements.txt
python -m pytest -q
python -m lab check examples/runs/stock-DEMO-2026-09-30.md
```

## Limitations
- Prices come from an unofficial Yahoo Finance interface: it can break, be wrong, and is subject to Yahoo's terms.
- Earnings checks cover only what Yahoo provides (revenue, profit, cash flow and so on), not orders or segment margins. One-off items can cause a false pass.
- All five roles are the same model, so their independence is limited.
- `lab check` only checks formatting. It cannot tell whether a source supports the number.
- What code can settle is mostly prices and macro data, not whether a company thesis was right.
- Long trends take years to verify; no conclusions are drawn from fewer than 10 settled forecasts of a kind.
- Prompts and program messages are in Chinese only for now.

## Related projects
Freezing and scoring forecasts is not new here. See also
[brier](https://github.com/Noisyxl/brier),
[llm-forecast-pipeline](https://github.com/9jaboii/llm-forecast-pipeline) and
[forecasting-swarm](https://github.com/hayderi/forecasting-swarm).
The role split, numbered sources and pre-mortem were inspired by
[TradingAgents](https://github.com/TauricResearch/TradingAgents); none of its code is used.

## License
Code is [MIT](LICENSE). No data is included.
