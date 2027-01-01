import json
import shutil
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from lab import check, fetch, filings, ledger, report, rules, store

REPO = Path(__file__).resolve().parent.parent
T0 = date(2026, 6, 1)


@pytest.fixture
def lab(tmp_path, monkeypatch):
    monkeypatch.setenv("LAB_ROOT", str(tmp_path))
    shutil.copytree(REPO / "config", tmp_path / "config")
    (tmp_path / "inbox").mkdir()
    (tmp_path / "runs").mkdir()
    rng = np.random.default_rng(1)
    d = pd.bdate_range("2012-01-02", "2027-12-31")
    store.save_series("brent", pd.Series(80 * np.exp(np.cumsum(rng.normal(0, .015, len(d)))), d))
    w = pd.date_range("2012-01-06", "2027-12-31", freq="W-FRI")
    for t in ("EUNL.DE", "VVSM.DE", "IQQH.DE"):
        store.save_series(t, pd.Series(100 * np.exp(np.cumsum(rng.normal(.001, .02, len(w)))), w))
    return tmp_path


def pred(**k):
    p = {"line": "fund", "trend": "AI", "statement": "s", "why": "w", "p": 0.6, "due": "2026-12-01",
         "rule": {"type": "relative", "series": "VVSM.DE", "vs": "EUNL.DE", "op": ">=", "value": 0.0}}
    return {**p, **k}


def submit(root, preds, ports=(), name="funds-2026Q2"):
    (root / "inbox" / f"{name}.json").write_text(
        json.dumps({"predictions": preds, "portfolios": list(ports)}), "utf-8")
    ledger.intake(T0_live)


T0_live = date(2027, 12, 31)     # 合成数据的最后一天,供新鲜度检查用


def live(**k):
    return pred(due=str(T0_live + timedelta(days=180)), **k)


def test_intake_accepts_and_freezes(lab):
    submit(lab, [live()])
    r = store.read_jsonl(ledger.PRED)
    assert [x["id"] for x in r] == ["P0001"] and 0.03 <= r[0]["base"] <= 0.97
    assert not list((lab / "inbox").glob("*.json"))
    p = lab / ledger.PRED
    p.write_text(p.read_text("utf-8").replace('"p": 0.6', '"p": 0.9'), "utf-8")
    with pytest.raises(SystemExit, match="账本被改动"):
        ledger.verify()


@pytest.mark.parametrize("bad,why", [
    (dict(p=1.0), "p 要在"), (dict(p="0.6"), "p 要在"), (dict(due="soon"), "due"),
    (dict(due="2028-01-10"), "到期日"), (dict(why=""), "why"), (dict(line="x"), "line"),
    (dict(rule={"type": "level", "series": "nope", "agg": "last", "op": ">=", "value": 1}), "未登记"),
    (dict(rule={"type": "level", "series": "VVSM.DE", "agg": "last", "op": ">=", "value": 1}), "level"),
    (dict(rule={"type": "relative", "series": "VVSM.DE", "vs": "brent", "op": ">=", "value": 0}), "relative"),
    (dict(rule={"type": "change", "series": "brent", "how": "pct", "op": ">=", "value": -0.99}), "基率"),
    (dict(rule={"type": "change", "series": "us_10y", "how": "abs", "op": ">=", "value": 0}), "取不到"),
])
def test_intake_rejects(lab, bad, why):
    submit(lab, [{**live(), **bad}])
    assert store.read_jsonl(ledger.PRED) == []
    assert why in store.read_jsonl(ledger.REJ)[0]["reason"]


def test_duplicate_and_broken_file(lab):
    submit(lab, [live(), live(p=0.7)])
    assert len(store.read_jsonl(ledger.PRED)) == 1
    (lab / "inbox" / "x.json").write_text("{oops", "utf-8")
    ledger.intake(T0_live)
    assert "无法解析" in store.read_jsonl(ledger.REJ)[-1]["reason"]
    assert len(store.read_jsonl(ledger.PRED)) == 1


def seed(rows):
    ledger._seal([{"id": f"P{i:04d}", "run": "t", "start": str(T0), "base": .5, "base_windows": 9, **r}
                  for i, r in enumerate(rows, 1)], ledger.PRED)


def test_settle_uses_data_not_opinion(lab):
    s = store.load_series("brent")
    end = s[:"2026-12-01"].iloc[-1]
    lv = lambda v, agg="last", op=">=": pred(rule={"type": "level", "series": "brent", "agg": agg, "op": op, "value": v})
    low = s["2026-06-02":"2026-12-01"].min()
    seed([lv(end - .01), lv(end + .01), lv(low, "min", "<="), lv(low - .01, "min", "<=")])
    ledger.settle(date(2026, 12, 3))
    assert store.read_jsonl(ledger.OUT) == []          # 等待期内不判
    ledger.settle(date(2026, 12, 10))
    assert [o["result"] for o in store.read_jsonl(ledger.OUT)] == ["true", "false", "true", "false"]
    ledger.settle(date(2026, 12, 20))
    assert len(store.read_jsonl(ledger.OUT)) == 4      # 不重复判


def test_settle_never_guesses_when_data_stops(lab):
    store.save_series("brent", store.load_series("brent")[:"2026-10-01"])
    seed([pred(rule={"type": "change", "series": "brent", "how": "pct", "op": ">=", "value": 0})])
    ledger.settle(date(2026, 12, 20))
    assert store.read_jsonl(ledger.OUT) == []
    ledger.settle(date(2027, 4, 1))
    assert store.read_jsonl(ledger.OUT)[0]["result"] == "void"
    assert report.scored() == []


def test_boundary_is_not_rounded():
    r = {"op": "<=", "value": 0.002}
    assert not rules.holds(r, 0.0021) and rules.holds(r, 0.002)


def test_base_rate_sane(lab):
    reg = store.registry()
    s = {"brent": store.load_series("brent")}
    f = lambda v: rules.base_rate({"type": "change", "series": "brent", "how": "pct", "op": ">=", "value": v},
                                  s, reg, pd.Timestamp("2026-06-01"), 180)[0]
    assert f(-.3) > f(0) > f(.3)
    short = {"brent": s["brent"]["2026-01-01":]}
    assert rules.base_rate({"type": "change", "series": "brent", "how": "pct", "op": ">=", "value": 0},
                           short, reg, pd.Timestamp("2026-06-01"), 180)[0] == .5


def test_base_rate_does_not_see_future(lab):
    reg, full = store.registry(), store.load_series("brent")
    r = {"type": "level", "series": "brent", "agg": "last", "op": ">=", "value": float(full[:"2026-06-01"].iloc[-1])}
    a = rules.base_rate(r, {"brent": full}, reg, pd.Timestamp("2026-06-01"), 180)
    b = rules.base_rate(r, {"brent": full[:"2026-06-01"]}, reg, pd.Timestamp("2026-06-01"), 180)
    assert a == b


def test_portfolio(lab):
    ok = {"name": "A", "weights": {"VVSM.DE": .4, "IQQH.DE": .6}}
    submit(lab, [], [ok, {"name": "B", "weights": {"VVSM.DE": .4, "IQQH.DE": .4}},
                     {"name": "C", "weights": {"VVSM.DE": .5, "AAPL": .5}}, ok])
    assert [p["name"] for p in store.read_jsonl(ledger.PORT)] == ["A"]
    assert len(store.read_jsonl(ledger.REJ)) == 3


def test_portfolio_math(lab):
    ledger._seal([{"id": "A", "name": "A", "run": "t", "start": str(T0), "why": "",
                   "weights": {"VVSM.DE": .4, "IQQH.DE": .6}}], ledger.PORT)
    g = lambda t: (lambda s: s.iloc[-1] / s[:str(T0)].iloc[-1] - 1)(store.load_series(t))
    _, v, b, dd = report.portfolio_rows()[0]
    assert v == pytest.approx(.4 * g("VVSM.DE") + .6 * g("IQQH.DE")) and b == pytest.approx(g("EUNL.DE")) and dd <= 0


def test_lessons_need_enough_samples():
    row = {"line": "fund", "trend": "AI", "rule": {"type": "level"}, "p": .9, "base": .4, "result": "false"}
    assert report.lessons([row] * 9) == []
    assert all("不如历史基率" in x for x in report.lessons([row] * 10))


def test_due(lab):
    store.write_text("data/stocks.json", json.dumps({"ERIC-B.ST": {"quarters": {"2026-03-31": {}}}, "CAT": {"quarters": {"2026-03-31": {}}}}))
    names = lambda: [t["run"] for t in report.due(T0) if t["task"] != "shock"]
    assert names() == ["funds-2026Q2", "stock-ERIC-B.ST-2026-03-31"]
    for n in names():
        (lab / "runs" / f"{n}.md").write_text("x")
    assert names() == []
    report.run(T0)
    assert (lab / "reports" / "scorecard.md").exists()


def test_bank_without_revenue_is_kept(monkeypatch):
    import types

    import yfinance as yf

    from lab import fetch
    c = pd.Timestamp("2026-09-30")
    bank = types.SimpleNamespace(quarterly_income_stmt=pd.DataFrame({c: {"Net Income": 5.0, "Net Interest Income": 10.0}}),
                                 quarterly_balance_sheet=pd.DataFrame(), quarterly_cashflow=pd.DataFrame(), info={})
    monkeypatch.setattr(yf, "Ticker", lambda t: bank)
    assert fetch.stock_facts("BANK.ST")["quarters"]["2026-09-30"]["net_interest_income"] == 10.0
    bank.quarterly_income_stmt = pd.DataFrame()
    with pytest.raises(ValueError):
        fetch.stock_facts("BANK.ST")


def test_merge_keeps_old_history_and_takes_new_values():
    from lab import fetch
    i = pd.to_datetime
    old = pd.Series([1., 2., 3.], i(["2020-01-01", "2021-01-01", "2022-01-01"]))
    new = pd.Series([9., 4.], i(["2022-01-01", "2023-01-01"]))
    assert fetch.merge(old, new).tolist() == [1, 2, 9, 4]
    assert fetch.merge(None, new).tolist() == [9, 4]


def test_credit_shock_uses_ratio(lab):
    d = pd.date_range("2026-01-02", "2026-05-29", freq="W-FRI")
    store.save_series("IEF", pd.Series(100., d))
    store.save_series("HYG", pd.Series(np.linspace(100, 80, len(d)), d))
    hits = lambda day: [t["run"] for t in report.due(day) if t["run"].startswith("shock-HYG")]
    assert hits(T0) == ["shock-HYG-2026-06"]
    assert hits(date(2026, 12, 1)) == []


def test_quarter_end_rolls_forward(lab):
    q = lambda d: report.due(d)[0]["run"]
    assert q(date(2026, 12, 20)) == "funds-2026Q4"
    assert q(date(2026, 12, 31)) == q(date(2027, 1, 3)) == "funds-2027Q1"


def test_facts_retry_then_keep_old(lab, monkeypatch):
    """临时取不到要重试;一直取不到就保留旧数据并记录错误。"""
    from lab import fetch
    monkeypatch.setattr(fetch.time, "sleep", lambda s: None)
    store.write_text("data/stocks.json", json.dumps({"BAD": {"quarters": {"旧": {}}}}))
    calls = {"FLAKY": 0, "BAD": 0}

    def fn(t):
        calls[t] += 1
        if t == "BAD" or calls[t] < 2:
            raise ValueError("空表")
        return {"quarters": {"新": {}}}

    errs = {}
    fetch._facts(["FLAKY", "BAD"], fn, "data/stocks.json", errs)
    out = json.loads((lab / "data" / "stocks.json").read_text("utf-8"))
    assert out == {"FLAKY": {"quarters": {"新": {}}}, "BAD": {"quarters": {"旧": {}}}}
    assert calls == {"FLAKY": 2, "BAD": 3} and list(errs) == ["BAD 明细"]


GOOD = """# 示例
## 一句话结论
利润率升到 12% [1]。
## 关键数字
| 项目 | 本季 [2] |
|---|---|
| 利润率 | 12% |
## 辩论结果
多头 60%,空头 40%,基率 50%,估值偏贵,关联无。裁决 50%。
## 失败预演
1. 需求回落。早期信号:订单转负。现在:未出现。
2. 关税上升。早期信号:毛利率下滑。现在:已出现。
3. 竞争加剧。早期信号:降价。现在:未查到。
## 预测
概率 60%。
## 来源
[1] 季报,2026-10-20,https://example.com/q3
[2] 数据文件,2026-09-30,data/stocks.json
"""


def test_check_accepts_good_report():
    assert check.problems(GOOD) == []
    assert check.problems(GOOD.replace("12% [1]", "12% [1](计算)")) == []
    assert check.problems(GOOD.replace("12% [1]", "12% [1](https://example.com)"))


@pytest.mark.parametrize("old,new,why", [
    ("升到 12% [1]", "升到 12%", "没有来源编号"),
    ("本季 [2]", "本季", "没有来源编号"),
    ("升到 12% [1]", "升到 12% [9]", "来源里没有"),
    (",2026-10-20,", ",", "没有日期"),
    ("https://example.com/q3", "某网站", "没有网址"),
    ("## 失败预演", "## 风险", "缺少「## 失败预演」"),
    ("关联无。", "", "关联"),
    ("3. 竞争加剧。早期信号:降价。现在:未查到。\n", "", "3 个原因"),
    ("早期信号:订单转负。", "", "缺「早期信号」"),
])
def test_check_finds_problems(old, new, why):
    assert any(why in b for b in check.problems(GOOD.replace(old, new)))


def test_shock_needs_no_premortem(tmp_path):
    f = tmp_path / "shock-brent-2027-01.md"
    f.write_text(GOOD.replace("## 失败预演", "## 风险"), "utf-8")
    assert check.file(f) == []


Q4 = {"ticker": "ERIC-B.ST", "period": "2027-12-31", "metric": "op_margin", "op": ">=", "value": 0.22}


def company(root, q4=None, day="2028-02-04"):
    """造一家公司:四季历史,财报日在 2028-02-04;股价在财报后涨 10%,基准不动。"""
    qs = {f"2027-{m}": {"op_margin": v} for m, v in
          (("09-30", .25), ("06-30", .29), ("03-31", .2))} | {"2026-12-31": {"op_margin": .17}}
    if q4 is not None:
        qs["2027-12-31"] = {"op_margin": q4}
    store.write_text("data/stocks.json", json.dumps({"ERIC-B.ST": {"quarters": qs, "earnings": ["2027-10-22", day]}}))
    w = pd.date_range("2012-01-06", "2028-12-29", freq="W-FRI")
    rng = np.random.default_rng(3)
    px = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, .02, len(w)))), w)
    flat = w >= "2028-01-01"
    px[flat] = 100.0
    px[w >= "2028-02-04"] = 110.0
    store.save_series("ERIC-B.ST", px)
    store.save_series("^OMXSBGI", pd.Series(100 * np.exp(np.cumsum(rng.normal(0, .01, len(w)))), w).where(~flat, 100.0))


def trio():
    lo = {**Q4, "op": "<="}
    return [live(line="stock", roles={"bull": .7, "bear": .4}, rule={"type": "report", **Q4}),
            live(line="stock", rule={"type": "reaction", "when": Q4, "vs": "^OMXSBGI", "days": 60, "op": ">=", "value": 0.0}),
            live(line="stock", rule={"type": "reaction", "when": lo, "vs": "^OMXSBGI", "days": 60, "op": "<=", "value": 0.0})]


def results():
    return [o["result"] for o in store.read_jsonl(ledger.OUT)]


def test_filing_predictions_settle_by_themselves(lab):
    company(lab)
    submit(lab, trio(), name="stock-ERIC-B.ST-2027-09-30")
    rows = store.read_jsonl(ledger.PRED)
    assert [r["due"] for r in rows] == ["2028-02-04", "2028-04-04", "2028-04-04"]
    assert rows[0]["base"] == 0.5 and rows[0]["roles"]["bull"] == .7
    ledger.settle(date(2028, 2, 12))                 # 财报日已过但数据还没到:等
    assert results() == []
    company(lab, q4=0.24)
    ledger.settle(date(2028, 2, 12))                 # 数字达标;反向条件没出现
    assert results() == ["true", "untriggered"]
    ledger.settle(date(2028, 4, 20))
    assert results() == ["true", "untriggered", "true"]
    assert store.read_jsonl(ledger.OUT)[-1]["value"] == pytest.approx(0.1)
    report.run(date(2028, 4, 20))
    assert "已判定 2,条件没出现 1,作废 0" in (lab / "reports/scorecard.md").read_text("utf-8")
    ledger.settle(date(2028, 9, 1))
    assert len(results()) == 3


def test_filing_missing_data_is_void_not_guessed(lab):
    company(lab)
    submit(lab, trio()[:1])
    ledger.settle(date(2028, 5, 1))
    assert results() == []
    ledger.settle(date(2028, 5, 10))
    assert results() == ["void"]


@pytest.mark.parametrize("change,why", [
    ({"value": 5.0}, "太远"), ({"metric": "orders"}, "metric"), ({"period": "2028-03-31"}, "还没有财报日期"),
    ({"period": "2027-09-30"}, "已公布"), ({"ticker": "NOPE"}, "未登记")])
def test_filing_rejects_bad_rules(lab, change, why):
    company(lab)
    submit(lab, [live(line="stock", rule={"type": "report", **Q4, **change})])
    assert why in store.read_jsonl(ledger.REJ)[0]["reason"]


def test_keep_old_quarters_and_drop_moved_date():
    old = {"quarters": {"2025-03-31": {"revenue": 1.0}, "2025-06-30": {"revenue": 2.0}}, "earnings": ["2025-07-15", "2026-02-04"]}
    new = {"quarters": {"2025-06-30": {"revenue": None}, "2025-09-30": {"revenue": 3.0}}, "earnings": ["2025-10-20", "2026-02-10"]}
    m = fetch.keep(old, new)
    assert [m["quarters"][q]["revenue"] for q in ("2025-03-31", "2025-06-30", "2025-09-30")] == [1.0, 2.0, 3.0]
    assert m["earnings"] == ["2025-07-15", "2025-10-20", "2026-02-10"]


def test_group_waits_for_most_reports(lab):
    cfg = store.config("stocks")
    five = cfg["groups"]["demo"][:5]
    store.write_text("config/stocks.json", json.dumps({**cfg, "groups": {"g": five}}))

    def runs(n):
        store.write_text("data/stocks.json", json.dumps({t: {"quarters": {"2026-12-31" if i < n else "2026-09-30": {}}}
                                                         for i, t in enumerate(five)}))
        return [x["run"] for x in report.due(T0) if x["task"] == "group"]
    assert runs(3) == ["group-g-2026-09-30"] and runs(4) == ["group-g-2026-12-31"]


def test_debate_archive_must_be_complete(tmp_path):
    full = {"tickers": ["X"], "roles": {k: "话" for k in check.ROLES}, "crossfire": [{"topic": "t"}], "premortem": "p", "verdict": "v"}
    assert check.debate(full) == []
    assert any("估值" in b for b in check.debate({**full, "roles": {**full["roles"], "priced": ""}}))
    assert any("交锋" in b for b in check.debate({**full, "crossfire": []}))
    assert check.debate_file(tmp_path / "none.json")


def test_stock_portfolio_uses_its_own_benchmark(lab):
    company(lab)
    store.save_series("SKF-B.ST", store.load_series("VVSM.DE"))
    submit(lab, [], [{"name": "榜单", "weights": {"ERIC-B.ST": .5, "SKF-B.ST": .5}, "bench": "^OMXSBGI"},
                     {"name": "坏", "weights": {"ERIC-B.ST": .5, "SKF-B.ST": .5}, "bench": "NOPE"}])
    assert [p["bench"] for p in store.read_jsonl(ledger.PORT)] == ["^OMXSBGI"]
    report.run(date(2028, 4, 20))
    assert "榜单(对照 ^OMXSBGI)" in (lab / "reports/scorecard.md").read_text("utf-8")


def test_example_follows_the_rules():
    run = "stock-DEMO-2026-09-30"
    assert check.file(REPO / "examples/runs" / f"{run}.md") == []
    assert check.debate_file(REPO / "examples/debates" / f"{run}.json") == []
    reg = store.registry()
    for p in json.loads((REPO / "examples/inbox" / f"{run}.json").read_text("utf-8"))["predictions"]:
        assert (filings if p["rule"]["type"] in filings.TYPES else rules).check(p["rule"], reg) is None
