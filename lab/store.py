"""文件读写。所有路径以仓库根目录为准,测试时用 LAB_ROOT 换掉。"""
import json
import os
from pathlib import Path

import pandas as pd


def root() -> Path:
    return Path(os.environ.get("LAB_ROOT") or Path(__file__).resolve().parent.parent)


def config(name):
    return json.loads((root() / "config" / f"{name}.json").read_text("utf-8"))


def slug(sid):
    return sid.replace("^", "_")


def registry():
    """指标编号 -> 元数据。基金、股票、基准都并入同一张表。"""
    reg = dict(config("series")["series"])
    funds, stocks = config("funds"), config("stocks")
    for group in (funds["funds"], stocks["stocks"], stocks["benchmarks"]):
        for t, m in group.items():
            reg[t] = {"kind": "price", "src": "yahoo", "code": t, "freq": "w", "base": "mult",
                      "name": m.get("theme", t), **m}
    return reg


def load_series(sid):
    p = root() / "data" / "series" / f"{slug(sid)}.csv"
    if not p.exists():
        return None
    s = pd.read_csv(p, index_col=0, parse_dates=True).iloc[:, 0].dropna()
    return s if len(s) else None


def save_series(sid, s):
    p = root() / "data" / "series" / f"{slug(sid)}.csv"
    p.parent.mkdir(parents=True, exist_ok=True)
    out = s.copy()
    out.index = pd.to_datetime(out.index).strftime("%Y-%m-%d")
    out.rename("value").to_csv(p, index_label="date", float_format="%.6g", lineterminator="\n")


def read_jsonl(rel):
    p = root() / rel
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text("utf-8").splitlines() if x.strip()]


def append_jsonl(rel, rows):
    if not rows:
        return
    p = root() / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")


def write_text(rel, text):
    p = root() / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")
