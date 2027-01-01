"""预测规则:判定与历史基率。纯计算,无网络、无模型。

三种规则(op 为 ">=" 或 "<="):
  level    {"type":"level","series":X,"agg":"last|mean|min|max","op":..,"value":v}
  change   {"type":"change","series":X,"how":"pct|abs","op":..,"value":v}
  relative {"type":"relative","series":A,"vs":B,"op":..,"value":v}   A 收益率减 B 收益率
pct、relative 用小数:0.05 = 5%。
"""
import pandas as pd

OPS = {">=": lambda a, b: a >= b, "<=": lambda a, b: a <= b}
AGGS = {"last": lambda w: w.iloc[-1], "mean": lambda w: w.mean(),
        "min": lambda w: w.min(), "max": lambda w: w.max()}


def names(rule):
    return [rule["series"]] + ([rule["vs"]] if rule["type"] == "relative" else [])


def check(rule, reg):
    """返回错误文字;合格返回 None。"""
    t = rule.get("type")
    if t not in ("level", "change", "relative"):
        return "type 只能是 level/change/relative"
    if rule.get("op") not in OPS:
        return "op 只能是 >= 或 <="
    if isinstance(rule.get("value"), bool) or not isinstance(rule.get("value"), (int, float)):
        return "value 必须是数字"
    if t == "level" and rule.get("agg") not in AGGS:
        return "level 需要 agg: last/mean/min/max"
    if t == "change" and rule.get("how") not in ("pct", "abs"):
        return "change 需要 how: pct/abs"
    if not rule.get("series") or (t == "relative" and not rule.get("vs")):
        return "缺少 series 或 vs"
    for n in names(rule):
        if n not in reg:
            return f"未登记的指标 {n}"
    price = reg[rule["series"]]["kind"] == "price"
    if t == "level" and price:
        return "价格含股息调整,绝对价位会变,不能用 level"
    if t == "change" and price and rule["how"] != "pct":
        return "价格的 change 只能用 pct"
    if t == "relative":
        if rule["series"] == rule["vs"]:
            return "不能和自己比较"
        if any(reg[n]["kind"] != "price" for n in names(rule)):
            return "relative 只能比较价格类指标"
    return None


def measure(rule, series, start, due):
    """窗口 (start, due] 上的实际读数;数据不够返回 None。"""
    def ends(s):
        a, b = s[:start], s[:due]
        if not len(a) or not len(b) or b.index[-1] <= a.index[-1]:
            return None
        return a.iloc[-1], b.iloc[-1]

    s = series[rule["series"]]
    if rule["type"] == "level":
        w = s[(s.index > start) & (s.index <= due)]
        return float(AGGS[rule["agg"]](w)) if len(w) else None
    e = ends(s)
    if e is None:
        return None
    if rule["type"] == "change":
        return float(e[1] / e[0] - 1 if rule["how"] == "pct" else e[1] - e[0])
    v = ends(series[rule["vs"]])
    return None if v is None else float(e[1] / e[0] - v[1] / v[0])


def holds(rule, value):
    # 容差只用来消除浮点误差,不做四舍五入
    eps = 1e-9
    return OPS[rule["op"]](value + (eps if rule["op"] == ">=" else -eps), rule["value"])


def base_rate(rule, series, reg, start, days):
    """同样长度的历史窗口里,这类事情发生的频率。

    level 换算成“离当前还差多少”再回看历史。窗口互相重叠,所以按独立窗口数
    向 0.5 收缩。返回 (基率, 独立窗口数);历史不足 3 个独立窗口时基率取 0.5。
    """
    s = series[rule["series"]]
    lo = max(series[n].index[0] for n in names(rule))
    hi = min(min(series[n].index[-1] for n in names(rule)), pd.Timestamp(start))
    span = pd.Timedelta(days=days)
    eff = (hi - lo) / span
    if eff < 3:
        return 0.5, round(eff, 1)
    now = s[:start].iloc[-1]
    mult = reg[rule["series"]]["base"] == "mult"
    hits = n = 0
    for t in pd.date_range(lo, hi - span, periods=min(400, max(30, int((hi - lo).days / 7)))):
        r = rule
        if rule["type"] == "level":
            then = s[:t].iloc[-1]
            r = {**rule, "value": rule["value"] / now * then if mult else rule["value"] - now + then}
        m = measure(r, series, t, t + span)
        if m is not None:
            n += 1
            hits += holds(r, m)
    if not n:
        return 0.5, 0
    return round((hits / n * eff + 1) / (eff + 2), 3), round(eff, 1)
