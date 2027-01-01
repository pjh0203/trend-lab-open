"""预测账本:收录后冻结,由程序判定。模型只能往 inbox/ 投稿,不能写 ledger/。"""
import hashlib
import json
from datetime import date, timedelta

import pandas as pd

from . import check, filings, rules, store

PRED, OUT, REJ, PORT = (f"ledger/{x}.jsonl" for x in ("predictions", "outcomes", "rejected", "portfolios"))
LINES = ("fund", "stock")
MIN_DAYS, MAX_DAYS = 60, 400
GRACE = {"d": 5, "w": 8, "m": 50}      # 到期后等数据发布的天数
STALE = {"d": 12, "w": 12, "m": 45}    # 到期日前最后一条数据允许的最大年龄
GIVE_UP = 90                           # 超过这么久仍无数据就作废


def _hash(row):
    body = {k: v for k, v in row.items() if k != "hash"}
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def verify(rel=PRED):
    prev = ""
    for r in store.read_jsonl(rel):
        if r["prev"] != prev or r["hash"] != _hash(r):
            raise SystemExit(f"账本被改动:{rel} 的 {r.get('id')}")
        prev = r["hash"]


def _seal(rows, rel):
    old = store.read_jsonl(rel)
    prev = old[-1]["hash"] if old else ""
    for r in rows:
        r["prev"] = prev
        r["hash"] = prev = _hash(r)
    store.append_jsonl(rel, rows)


def _check_pred(p, reg, today, seen):
    if not isinstance(p, dict):
        return "预测必须是对象", None
    for k in ("trend", "statement", "why"):
        if not isinstance(p.get(k), str) or not p[k].strip():
            return f"缺少 {k}", None
    if p.get("line") not in LINES:
        return "line 只能是 fund/stock", None
    pr = p.get("p")
    if isinstance(pr, bool) or not isinstance(pr, (int, float)) or not 0.05 <= pr <= 0.95:
        return "p 要在 0.05 到 0.95 之间", None
    rule = p.get("rule")
    if not isinstance(rule, dict):
        return "缺少 rule", None
    roles = p.get("roles", {})
    if not isinstance(roles, dict) or any(
            k not in check.ROLES or isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1
            for k, v in roles.items()):
        return "roles 只能是各角色给的概率(0 到 1)", None
    if rule.get("type") in filings.TYPES:
        err = filings.check(rule, reg)
        if err:
            return err, None
        key = json.dumps(rule, sort_keys=True)
        if key in seen:
            return "和已有预测重复", None
        err, extra = filings.prepare(rule, today, reg)
        if err is None:
            seen.add(key)
        return err, extra
    err = rules.check(rule, reg)
    if err:
        return err, None
    try:
        due = date.fromisoformat(p.get("due", ""))
    except (TypeError, ValueError):
        return "due 要写成 YYYY-MM-DD", None
    days = (due - today).days
    if not MIN_DAYS <= days <= MAX_DAYS:
        return f"到期日要在 {MIN_DAYS}–{MAX_DAYS} 天之后", None
    key = json.dumps([rule, str(due)], sort_keys=True)
    if key in seen:
        return "和已有预测重复", None
    series = {}
    for n in rules.names(rule):
        s = store.load_series(n)
        if s is None:
            return f"取不到 {n} 的数据", None
        limit = 75 if reg[n]["freq"] == "m" else 21
        if (pd.Timestamp(today) - s.index[-1]).days > limit:
            return f"{n} 的数据已过期(最后 {s.index[-1].date()})", None
        series[n] = s
    base, eff = rules.base_rate(rule, series, reg, pd.Timestamp(today), days)
    if not 0.03 <= base <= 0.97:
        return f"历史基率 {base},几乎必然或几乎不可能,没有信息量", None
    seen.add(key)
    return None, {"due": str(due), "base": base, "base_windows": eff}


def _check_port(p, allowed, reg, taken):
    if not isinstance(p, dict) or not isinstance(p.get("name"), str) or not p["name"].strip():
        return "缺少 name"
    if p["name"] in taken:
        return "组合重名"
    w = p.get("weights")
    if not isinstance(w, dict) or not 2 <= len(w) <= 10:
        return "weights 要有 2–10 只"
    if any(t not in allowed for t in w):
        return "含有候选池以外的基金或股票"
    if p.get("bench") and (reg.get(p["bench"], {}).get("kind") != "price" or store.load_series(p["bench"]) is None):
        return "bench 不是可用的价格指标"
    if any(isinstance(x, bool) or not isinstance(x, (int, float)) or x <= 0 for x in w.values()):
        return "权重必须是正数"
    if abs(sum(w.values()) - 1) > 0.001:
        return "权重之和必须为 1"
    if any(store.load_series(t) is None for t in w):
        return "有成分取不到价格"
    return None


def intake(today=None):
    today = today or date.today()
    verify(PRED)
    verify(PORT)
    reg = store.registry()
    allowed = {**store.config("funds")["funds"], **store.config("stocks")["stocks"]}
    old = store.read_jsonl(PRED)
    seen = {json.dumps(r["rule"] if r["rule"]["type"] in filings.TYPES else [r["rule"], r["due"]], sort_keys=True)
            for r in old}
    taken = {r["name"] for r in store.read_jsonl(PORT)}
    good, ports, bad = [], [], []
    files = sorted((store.root() / "inbox").glob("*.json"))
    for f in files:
        rep = store.root() / "runs" / f"{f.stem}.md"      # 写法问题只提醒,不影响预测收录
        for b in (check.file(rep) if rep.exists() else ["没有对应的报告"]):
            print(f"::warning::{f.stem}:{b}")
        for b in check.debate_file(store.root() / "debates" / f"{f.stem}.json"):
            print(f"::warning::{f.stem}:{b}")
        try:
            doc = json.loads(f.read_text("utf-8"))
            if not isinstance(doc, dict):
                raise ValueError("顶层必须是对象")
            preds, pfs = doc.get("predictions") or [], doc.get("portfolios") or []
            if not isinstance(preds, list) or not isinstance(pfs, list):
                raise ValueError("predictions 和 portfolios 必须是数组")
        except ValueError as e:
            bad.append({"date": str(today), "run": f.stem, "reason": f"文件无法解析:{e}"[:200]})
            preds, pfs = [], []
        for p in preds:
            err, extra = _check_pred(p, reg, today, seen)
            if err:
                bad.append({"date": str(today), "run": f.stem, "reason": err, "item": p})
                continue
            good.append({"id": f"P{len(old) + len(good) + 1:04d}", "run": f.stem, "start": str(today),
                         **{k: p[k] for k in ("line", "trend", "statement", "why", "p", "rule")},
                         **({"roles": p["roles"]} if p.get("roles") else {}),
                         **extra})
        for p in pfs:
            err = _check_port(p, allowed, reg, taken)
            if err:
                bad.append({"date": str(today), "run": f.stem, "reason": err, "item": p})
                continue
            taken.add(p["name"])
            ports.append({"id": p["name"], "name": p["name"], "run": f.stem, "start": str(today),
                          "weights": p["weights"], "why": str(p.get("why", "")),
                          **({"bench": p["bench"]} if p.get("bench") else {})})
        done = store.root() / "inbox" / "done"
        done.mkdir(parents=True, exist_ok=True)
        f.replace(done / f.name)
    _seal(good, PRED)
    _seal(ports, PORT)
    store.append_jsonl(REJ, bad)
    print(f"收录预测 {len(good)},模拟组合 {len(ports)},退回 {len(bad)}")
    for b in bad:
        print("  退回:", b["reason"])


def settle(today=None):
    today = today or date.today()
    verify(PRED)
    reg = store.registry()
    done = {o["id"] for o in store.read_jsonl(OUT)}
    rows, facts = [], filings.facts()
    for r in store.read_jsonl(PRED):
        if r["id"] in done:
            continue
        if r["rule"]["type"] in filings.TYPES:
            res, val = filings.outcome(r, today, GRACE["w"], STALE["w"], facts)
            if res is None and today > date.fromisoformat(r["due"]) + timedelta(days=GIVE_UP):
                res, val = "void", None
            if res:
                rows.append({"id": r["id"], "settled": str(today), "result": res,
                             "value": None if val is None else round(val, 6)})
            continue
        due, ns = date.fromisoformat(r["due"]), rules.names(r["rule"])
        freq = [reg[n]["freq"] if n in reg else "d" for n in ns]
        if today < due + timedelta(days=max(GRACE[f] for f in freq)):
            continue
        d, val = pd.Timestamp(due), None
        series = {n: store.load_series(n) for n in ns}
        if all(s is not None and len(s[:d]) and (d - s[:d].index[-1]).days <= STALE[f]
               for s, f in zip(series.values(), freq)):
            val = rules.measure(r["rule"], series, pd.Timestamp(r["start"]), d)
        if val is None:
            if today > due + timedelta(days=GIVE_UP):
                rows.append({"id": r["id"], "settled": str(today), "result": "void", "value": None})
            continue
        rows.append({"id": r["id"], "settled": str(today), "value": round(val, 6),
                     "result": "true" if rules.holds(r["rule"], val) else "false"})
    store.append_jsonl(OUT, rows)
    print(f"本次判定 {len(rows)} 条")
