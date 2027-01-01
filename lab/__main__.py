"""python -m lab fetch | intake | settle | report | due | base '<rule json>' YYYY-MM-DD | check runs/x.md | debate <股票或主题>"""
import json
import sys
from datetime import date
from pathlib import Path

import pandas as pd

from . import check, fetch, filings, ledger, report, rules, store

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def base(rule, due=None):
    """投稿前自查:规则是否合格、历史基率、当前读数。"""
    rule, reg = json.loads(rule), store.registry()
    if rule.get("type") in filings.TYPES:
        err = filings.check(rule, reg)
        err, out = (err, None) if err else filings.prepare(rule, date.today(), reg)
        if err:
            raise SystemExit(err)
        q = filings.facts()[filings.cond(rule)["ticker"]]["quarters"]
        print(json.dumps({**out, "latest": {k: v.get(filings.cond(rule)["metric"]) for k, v in q.items()}},
                         ensure_ascii=False))
        return
    err = rules.check(rule, reg)
    if err:
        raise SystemExit(err)
    s = {n: store.load_series(n) for n in rules.names(rule)}
    if any(v is None for v in s.values()):
        raise SystemExit("有指标还没有数据")
    b, eff = rules.base_rate(rule, s, reg, pd.Timestamp(date.today()), (date.fromisoformat(due) - date.today()).days)
    print(json.dumps({"base_rate": b, "independent_windows": eff,
                      "latest": {n: [str(v.index[-1].date()), round(float(v.iloc[-1]), 4)] for n, v in s.items()}},
                     ensure_ascii=False))


def check_report(path):
    """提交前自查:来源编号和失败预演。"""
    path = Path(path)
    bad = check.file(path) + check.debate_file(path.parent.parent / "debates" / f"{path.stem}.json")
    if bad:
        raise SystemExit("\n".join(bad))
    print("写法合格")


def debate(key):
    """调出某只股票或主题的历次辩论、预测和判定结果。"""
    outs = {o["id"]: o for o in store.read_jsonl(ledger.OUT)}
    for f in sorted((store.root() / "debates").glob("*.json")):
        d = json.loads(f.read_text("utf-8"))
        if key in d.get("tickers", []) or key in d.get("topic", "") or key in f.stem:
            print(f"# {f.stem}\n裁决:{d.get('verdict')}\n")
            for k, v in d["roles"].items():
                print(f"[{check.ROLES.get(k, k)}] {v}\n")
    for p in store.read_jsonl(ledger.PRED):
        r = p["rule"]
        if key in json.dumps(r) or key in p["trend"]:
            print(p["id"], p["due"], f"{p['p']:.0%}", p["statement"], "→", outs.get(p["id"], {}).get("result", "未到期"))


CMDS = {"fetch": fetch.run, "intake": ledger.intake, "settle": ledger.settle, "report": report.run,
        "due": lambda: print(json.dumps(report.due(), ensure_ascii=False, indent=1)), "base": base, "check": check_report, "debate": debate}
if len(sys.argv) < 2 or sys.argv[1] not in CMDS:
    raise SystemExit(__doc__)
CMDS[sys.argv[1]](*sys.argv[2:])
