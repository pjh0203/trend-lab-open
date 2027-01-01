"""成绩单、经验和待办。全部由账本计算得出,不经过模型。"""
from datetime import date, timedelta

import json
import pandas as pd

from . import check, filings, ledger, store

MIN_N = 10   # 同类少于这么多条已判定预测时,不下结论


def scored():
    out = {o["id"]: o for o in store.read_jsonl(ledger.OUT)}
    return [{**p, **out[p["id"]]} for p in store.read_jsonl(ledger.PRED)
            if p["id"] in out and out[p["id"]]["result"] in ("true", "false")]


def stats(rows):
    n = len(rows)
    y = [1.0 if r["result"] == "true" else 0.0 for r in rows]
    brier = sum((r["p"] - a) ** 2 for r, a in zip(rows, y)) / n
    ref = sum((r["base"] - a) ** 2 for r, a in zip(rows, y)) / n
    return {"n": n, "p": sum(r["p"] for r in rows) / n, "hit": sum(y) / n, "brier": brier, "ref": ref}


def lessons(rows):
    out = []
    groups = {}
    for r in rows:
        groups.setdefault(("线", r["line"]), []).append(r)
        groups.setdefault(("趋势", r["trend"]), []).append(r)
        groups.setdefault(("规则", r["rule"]["type"]), []).append(r)
    for (kind, name), g in sorted(groups.items()):
        s = stats(g)
        if s["n"] < MIN_N:
            continue
        gap = s["p"] - s["hit"]
        if s["brier"] >= s["ref"]:
            tip = "不如历史基率准:下次以 base_rate 为起点,没有强证据不要偏离"
        elif gap > 0.1:
            tip = f"平均高估 {gap:.0%}:同类预测的概率先下调这么多"
        elif gap < -0.1:
            tip = f"平均低估 {-gap:.0%}:同类预测的概率可以上调"
        else:
            tip = "校准良好,保持"
        out.append(f"- [{kind}:{name}] {s['n']} 条,平均给 {s['p']:.0%},实际发生 {s['hit']:.0%}。{tip}")
    return out


def role_rows(rows):
    """每个角色单独的误差分,和裁决、历史基率在同一批预测上比。"""
    out = []
    for k, name in check.ROLES.items():
        g = [r for r in rows if k in r.get("roles", {})]
        if len(g) >= MIN_N:
            me = stats([{**r, "p": r["roles"][k]} for r in g])
            out.append((name, len(g), me["brier"], stats(g)["brier"], me["ref"]))
    return out


def _growth(sid, start):
    s = store.load_series(sid)
    if s is None or not len(s[:start]):
        return None
    w = pd.concat([s[:start].tail(1), s[s.index > start]])
    return w / w.iloc[0]


def portfolio_rows():
    bench = store.config("funds")["benchmark"]
    rows = []
    for p in store.read_jsonl(ledger.PORT):
        t0 = pd.Timestamp(p["start"])
        parts = {t: _growth(t, t0) for t in p["weights"]}
        b = _growth(p.get("bench") or bench, t0)
        if b is None or any(x is None for x in parts.values()):
            rows.append((p, None, None, None))
            continue
        df = pd.DataFrame(parts).sort_index().ffill().bfill()
        v = sum(df[t] * w for t, w in p["weights"].items())
        rows.append((p, v.iloc[-1] - 1, b.iloc[-1] - 1, (v / v.cummax() - 1).min()))
    return rows


def due(today=None):
    """该跑哪些辩论:看 runs/ 里缺什么,不需要人记。"""
    today = today or date.today()
    runs = {p.stem for p in (store.root() / "runs").glob("*.md")}
    tasks = []
    qd = today + timedelta(days=10)          # 季度最后 10 天算作下一季,避免连着跑两次
    q = f"funds-{qd.year}Q{(qd.month - 1) // 3 + 1}"
    if q not in runs:
        tasks.append({"task": "funds", "run": q, "reason": "本季度基金线还没跑"})
    for sid, c in store.config("triggers")["shocks"].items():
        s = store.load_series(sid)
        if s is None or (today - s.index[-1].date()).days > 75:      # 数据断了就不触发
            continue
        if "vs" in c:
            v = store.load_series(c["vs"])
            if v is None:
                continue
            s = (s / v.reindex(s.index, method="ffill")).dropna()
        old = s[:pd.Timestamp(today - timedelta(days=c["days"]))]
        if not len(old):
            continue
        a, b = old.iloc[-1], s.iloc[-1]
        mv = b / a - 1 if c["how"] == "pct" else b - a
        run = f"shock-{sid}-{today:%Y-%m}"
        if abs(mv) >= c["move"] and run not in runs:
            tasks.append({"task": "shock", "run": run, "reason": f"{sid} 在 {c['days']} 天内变动 {mv:+.3g}"})
    facts = filings.facts()
    for t, m in store.config("stocks")["stocks"].items():
        qs = sorted(facts.get(t, {}).get("quarters", {}))
        if m["tier"] == 1 and qs:
            run = f"stock-{t}-{qs[-1]}"
            if run not in runs:
                tasks.append({"task": "stock", "run": run, "ticker": t, "reason": f"有新财报期 {qs[-1]}"})
    for g, members in store.config("stocks").get("groups", {}).items():
        last = sorted((max(facts.get(t, {}).get("quarters") or [""]) for t in members), reverse=True)
        period = last[int(len(last) * 0.8) - 1] if last else ""     # 八成公司都有新财报才整体复审
        if period and f"group-{g}-{period}" not in runs:
            tasks.append({"task": "group", "run": f"group-{g}-{period}", "tickers": members,
                          "reason": f"{g} 八成公司已有 {period} 财报"})
    return tasks


def run(today=None):
    today = today or date.today()
    preds, rows = store.read_jsonl(ledger.PRED), scored()
    outs = {o["id"]: o for o in store.read_jsonl(ledger.OUT)}
    closed, skip = set(outs), sum(o["result"] == "untriggered" for o in outs.values())
    L = [f"# 成绩单 · {today}", "", "> 程序自动生成,仅供研究,不构成投资建议。", ""]
    L += [f"预测共 {len(preds)} 条:已判定 {len(rows)},条件没出现 {skip},作废 {len(closed) - len(rows) - skip},未到期 {len(preds) - len(closed)}。", ""]
    if rows:
        s = stats(rows)
        L += ["| 条数 | 平均概率 | 实际发生 | 误差分 | 只用历史基率的误差分 |", "|---|---|---|---|---|",
              f"| {s['n']} | {s['p']:.0%} | {s['hit']:.0%} | {s['brier']:.3f} | {s['ref']:.3f} |", "",
              "误差分越低越好;高于右边一列,说明辩论没有增加价值。", ""]
        L += ["## 最近判定", "", "| 编号 | 预测 | 概率 | 基率 | 结果 | 实际读数 |", "|---|---|---|---|---|---|"]
        for r in rows[-15:]:
            L.append(f"| {r['id']} | {r['statement'].replace('|', '/')} | {r['p']:.0%} | {r['base']:.0%} | "
                     f"{'发生' if r['result'] == 'true' else '未发生'} | {r['value']:.4g} |")
        L.append("")
    rr = role_rows(rows)
    if rr:
        L += ["## 哪个角色更准", "", "| 角色 | 条数 | 误差分 | 裁决 | 历史基率 |", "|---|---|---|---|---|"]
        L += [f"| {n} | {c} | {a:.3f} | {b:.3f} | {d:.3f} |" for n, c, a, b, d in rr] + [""]
    fil = sorted((p for p in preds if p["rule"]["type"] in filings.TYPES and p["id"] not in closed),
                 key=lambda p: (p["report_date"], p["id"]))
    if fil:
        L += ["## 等财报验证", "", "| 编号 | 财报日 | 判定日 | 预测 | 概率 | 基率 |", "|---|---|---|---|---|---|"]
        L += [f"| {p['id']} | {p['report_date']} | {p['due']} | {p['statement'].replace('|', '/')} | {p['p']:.0%} | {p['base']:.0%} |"
              for p in fil] + [""]
    pend = sorted((p for p in preds if p["id"] not in closed and p["rule"]["type"] not in filings.TYPES),
                  key=lambda p: p["due"])[:15]
    if pend:
        L += ["## 接下来到期", "", "| 编号 | 到期 | 预测 | 概率 | 基率 |", "|---|---|---|---|---|"]
        L += [f"| {p['id']} | {p['due']} | {p['statement'].replace('|', '/')} | {p['p']:.0%} | {p['base']:.0%} |" for p in pend] + [""]
    pf = portfolio_rows()
    if pf:
        L += [f"## 模拟组合(折成 SEK,未注明时对照 {store.config('funds')['benchmark']})", "",
              "| 组合 | 起始 | 收益 | 对照收益 | 最大回撤 |", "|---|---|---|---|---|"]
        for p, v, b, dd in pf:
            L.append(f"| {p['name']}{'(对照 ' + p['bench'] + ')' if p.get('bench') else ''} | {p['start']} | " + ("暂无数据 | | |" if v is None else f"{v:+.1%} | {b:+.1%} | {dd:.1%} |"))
        L.append("")
    store.write_text("reports/scorecard.md", "\n".join(L).rstrip() + "\n")
    les = lessons(rows)
    store.write_text("reports/lessons.md", "# 经验(按命中率自动计算)\n\n" + (
        "\n".join(les) if les else f"还没有任何一类预测攒够 {MIN_N} 条判定结果,暂不下结论。") + "\n")
    tasks = due(today)
    store.write_text("reports/due.json", json.dumps(tasks, ensure_ascii=False, indent=1) + "\n")
    print(f"成绩单已更新;待跑任务 {len(tasks)} 个")
