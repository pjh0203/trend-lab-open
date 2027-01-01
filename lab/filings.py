"""财报类预测:季报数字,以及“数字达标后股价怎么走”。

  report    {"type":"report","ticker":T,"period":"2026-12-31","metric":"op_margin","op":">=","value":0.25}
  reaction  {"type":"reaction","when":{"ticker":T,"period":..,"metric":..,"op":..,"value":..},
             "vs":基准,"days":60,"op":">=","value":0.0}
            条件成立才判:从财报日前最后一个周价到财报日后 days 天,股票收益减基准收益。
            条件不成立记为 untriggered,不计分。
到期日由程序按财报日期算,不用写。数字口径是 data/stocks.json(原币种原单位;利润率为小数)。
"""
import json
from datetime import date, timedelta

import pandas as pd

from . import rules, store

TYPES = ("report", "reaction")
METRICS = ("revenue", "op_income", "net_income", "op_margin", "fcf", "cash", "debt", "net_interest_income")
LAG = (5, 110)              # 财报通常在期末后多少天内公布
REACT = (20, 120)
MIN_Q = 3


def facts():
    p = store.root() / "data" / "stocks.json"
    return json.loads(p.read_text("utf-8")) if p.exists() else {}


def cond(rule):
    return rule["when"] if rule["type"] == "reaction" else rule


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def check(rule, reg):
    c = cond(rule) if rule.get("type") == "report" or isinstance(rule.get("when"), dict) else None
    if c is None:
        return "reaction 缺少 when"
    if c.get("ticker") not in store.config("stocks")["stocks"]:
        return f"未登记的股票 {c.get('ticker')}"
    if c.get("metric") not in METRICS:
        return "metric 只能是 " + "/".join(METRICS)
    try:
        if str(date.fromisoformat(c.get("period"))) != c["period"]:
            raise ValueError
    except (TypeError, ValueError):
        return "period 要写成财报期末 YYYY-MM-DD"
    for r in (c, rule):
        if r.get("op") not in rules.OPS:
            return "op 只能是 >= 或 <="
        if not _num(r.get("value")):
            return "value 必须是数字"
    if rule["type"] == "reaction":
        if reg.get(rule.get("vs"), {}).get("kind") != "price" or rule["vs"] == c["ticker"]:
            return "vs 必须是另一个价格指标"
        d = rule.get("days")
        if not isinstance(d, int) or isinstance(d, bool) or not REACT[0] <= d <= REACT[1]:
            return f"days 要在 {REACT[0]}–{REACT[1]} 之间"
    return None


def report_date(ticker, period, f):
    """数据源给出的财报日;没有返回 None。"""
    end = date.fromisoformat(period)
    ok = [d for d in map(date.fromisoformat, f.get(ticker, {}).get("earnings", []))
          if LAG[0] <= (d - end).days <= LAG[1]]
    return min(ok) if ok else None


def value(c, f):
    return f.get(c["ticker"], {}).get("quarters", {}).get(c["period"], {}).get(c["metric"])


def relative(rule):
    return {"type": "relative", "series": rule["when"]["ticker"], "vs": rule["vs"],
            "op": rule["op"], "value": rule["value"]}


def base(rule, f):
    """最近几季里有几季达标;向 0.5 收缩。返回 (错误, 基率, 季度数)。"""
    qs = f.get(rule["ticker"], {}).get("quarters", {})
    v = [q[rule["metric"]] for _, q in sorted(qs.items()) if q.get(rule["metric"]) is not None]
    if len(v) < MIN_Q:
        return f"{rule['metric']} 只有 {len(v)} 季数据", None, None
    half = (max(v) - min(v)) / 2
    if not min(v) - half <= rule["value"] <= max(v) + half:
        return f"门槛离最近几季({min(v):.4g} 到 {max(v):.4g})太远,没有信息量", None, None
    return None, round((sum(rules.holds(rule, x) for x in v) + 1) / (len(v) + 2), 3), len(v)


def prepare(rule, today, reg):
    """收录前:返回 (错误, {due, report_date, base, base_windows})。"""
    f, c = facts(), cond(rule)
    when = report_date(c["ticker"], c["period"], f)
    if when is None:
        return f"{c['ticker']} 的 {c['period']} 还没有财报日期", None
    if when <= today or value(c, f) is not None:
        return "财报已公布,不能再预测", None
    err, b, n = base(c, f)
    if err:
        return err, None
    out = {"due": str(when), "report_date": str(when), "base": b, "base_windows": n}
    if rule["type"] == "reaction":
        rel = relative(rule)
        s = {k: store.load_series(k) for k in rules.names(rel)}
        for k, x in s.items():
            if x is None or (pd.Timestamp(today) - x.index[-1]).days > 21:
                return f"{k} 没有新鲜的价格", None
        b, n = rules.base_rate(rel, s, reg, pd.Timestamp(today), rule["days"])
        out.update(due=str(when + timedelta(days=rule["days"])), base=b, base_windows=n)
    return None, out


def outcome(r, today, grace, stale, f):
    """返回 (结果, 读数);还不能判返回 (None, None)。"""
    rule, c = r["rule"], cond(r["rule"])
    when = report_date(c["ticker"], c["period"], f) or date.fromisoformat(r["report_date"])
    v = value(c, f)
    if today < when or v is None:
        return None, None
    hit = rules.holds(c, v)
    if rule["type"] == "report":
        return ("true" if hit else "false"), v
    if not hit:
        return "untriggered", v
    due = when + timedelta(days=rule["days"])
    if today < due + timedelta(days=grace):
        return None, None
    rel, d = relative(rule), pd.Timestamp(due)
    s = {k: store.load_series(k) for k in rules.names(rel)}
    if any(x is None or not len(x[:d]) or (d - x[:d].index[-1]).days > stale for x in s.values()):
        return None, None
    m = rules.measure(rel, s, pd.Timestamp(when - timedelta(days=1)), d)
    return (None, None) if m is None else ("true" if rules.holds(rel, m) else "false", m)
