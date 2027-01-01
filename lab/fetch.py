"""取数。不调用任何模型。单个来源失败时保留旧数据并记入 data/status.json。"""
import io
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pandas as pd
import requests

from . import store

UA = {"User-Agent": "trend-lab/1.0 (personal research script; python-requests)"}
START = "2010-01-01"


def _get(url):
    for last in (False, True):
        try:
            r = requests.get(url, headers=UA, timeout=(8, 20))
            if r.status_code == 429 and not last:     # 瑞典央行免密钥接口按分钟限流
                time.sleep(61)
            r.raise_for_status()
            return r
        except requests.RequestException:
            if last:
                raise


def bls(code):
    """美国劳工统计局公开接口;免密钥,每次最多 10 年。"""
    y = date.today().year
    j = _get(f"https://api.bls.gov/publicAPI/v1/timeseries/data/{code}?startyear={y - 9}&endyear={y}").json()
    if j.get("status") != "REQUEST_SUCCEEDED":
        raise ValueError(f"BLS: {j.get('message')}")
    d = {f"{x['year']}-{x['period'][1:]}-01": x["value"] for x in j["Results"]["series"][0]["data"]
         if x["period"] in {f"M{m:02d}" for m in range(1, 13)}}
    s = pd.to_numeric(pd.Series(d), errors="coerce").dropna()     # 停摆月份会是 "-"
    s.index = pd.to_datetime(s.index)
    return s.sort_index()


def nyfed(field):
    """纽约联储公布的联邦基金目标区间。"""
    j = _get("https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json"
             f"?startDate={date.today() - timedelta(days=400)}&endDate={date.today()}").json()
    d = {x["effectiveDate"]: x[field] for x in j["refRates"] if x.get(field) is not None}
    return pd.Series(d.values(), index=pd.to_datetime(list(d)), dtype=float).sort_index()


def _treasury_csv(kind, y):
    d = pd.read_csv(io.StringIO(_get(
        "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
        f"daily-treasury-rates.csv/{y}/all?type={kind}&field_tdr_date_value={y}&page&_format=csv").text),
        index_col=0)
    d.index = pd.to_datetime(d.index, format="%m/%d/%Y")
    d.columns = [c.upper() for c in d.columns]
    return d.sort_index()


def treasury(code):
    kind = "daily_treasury_real_yield_curve" if code == "10y_real" else "daily_treasury_yield_curve"
    parts = []
    for y in (date.today().year - 1, date.today().year):
        try:
            parts.append(_treasury_csv(kind, y))
        except (requests.RequestException, pd.errors.EmptyDataError):
            if parts == [] or y < date.today().year:
                raise                                   # 年初当年文件可能还没有,其他情况要报错
    d = pd.concat(parts)
    s = d["10 YR"] - d["2 YR"] if code == "10y-2y" else d["10 YR"]
    return s.dropna().round(4)


def future(code):
    import yfinance as yf
    s = yf.Ticker(code).history(start=START, timeout=20)["Close"].dropna()
    s.index = pd.to_datetime(s.index.date)
    return s


def riksbank(code):
    j = _get(f"https://api.riksbank.se/swea/v1/Observations/{code}/{START}/{date.today()}").json()
    return pd.Series([x["value"] for x in j], index=pd.to_datetime([x["date"] for x in j])).dropna()


def ecb(code):
    d = pd.read_csv(io.StringIO(_get(
        f"https://data-api.ecb.europa.eu/service/data/{code}?startPeriod={START}&format=csvdata").text))
    return pd.Series(d["OBS_VALUE"].values, index=pd.to_datetime(d["TIME_PERIOD"])).dropna()


def merge(old, new):
    """官方接口只回传近几年;新数据覆盖重叠部分,更早的历史保留。"""
    return new if old is None else pd.concat([old[old.index < new.index[0]], new])


MACRO = {"bls": bls, "nyfed": nyfed, "treasury": treasury, "future": future, "riksbank": riksbank, "ecb": ecb}


def to_weekly(s):
    """每周最后一个交易日;索引用真实交易日,不用未来的周五。"""
    return s.groupby(s.index.to_period("W-FRI")).tail(1)


def _prices(reg):
    import yfinance as yf
    out, errs = {}, {}
    fx = {"SEK": None}
    for ccy, sid in (("USD", "usdsek"), ("EUR", "eursek")):
        fx[ccy] = store.load_series(sid)
    raw = yf.download(list(reg), start=START, auto_adjust=True, group_by="ticker",
                      threads=4, progress=False, timeout=20)
    for t, m in reg.items():
        try:
            h = raw[t]["Close"].dropna() if t in raw.columns.get_level_values(0) else []
            if len(h) < 30:           # 批量偶尔漏一两只,单独补取
                h = yf.Ticker(t).history(start=START, auto_adjust=True, timeout=20)["Close"].dropna()
            h.index = pd.to_datetime(h.index.date)
            h = h[h.index >= START]
            if len(h) < 30:
                raise ValueError(f"只有 {len(h)} 条价格")
            rate = fx[m["ccy"]]
            if m["ccy"] != "SEK":
                if rate is None:
                    raise ValueError(f"缺 {m['ccy']} 汇率")
                h = (h * rate.reindex(h.index.union(rate.index)).ffill().reindex(h.index)).dropna()
            out[t] = to_weekly(h)
        except Exception as e:
            errs[t] = f"{type(e).__name__}: {e}"[:160]
    return out, errs


def _num(x):
    try:
        x = float(x)
        return None if x != x else x
    except (TypeError, ValueError):
        return None


def fund_facts(t):
    import yfinance as yf
    k, f = yf.Ticker(t), {}
    try:
        f["name"] = k.info.get("longName") or k.info.get("shortName")
    except Exception:
        pass
    try:
        d = k.funds_data
        f["sectors"] = {a: round(b, 4) for a, b in d.sector_weightings.items()}
        f["top"] = {str(i): round(float(r.iloc[-1]), 4) for i, r in d.top_holdings.iterrows()}
    except Exception:
        f["note"] = "数据源没有行业或持仓明细,需查基金公司资料"
    return f


ROWS = {"revenue": "Total Revenue", "op_income": "Operating Income", "net_income": "Net Income",
        "net_interest_income": "Net Interest Income", "pretax": "Pretax Income"}


def stock_facts(t):
    import yfinance as yf
    k, f = yf.Ticker(t), {"quarters": {}}
    q, b, c = k.quarterly_income_stmt, k.quarterly_balance_sheet, k.quarterly_cashflow
    for col in list(q.columns)[:6]:
        d = {n: _num(q.at[r, col]) for n, r in ROWS.items() if r in q.index}
        for n, src, r in (("cash", b, "Cash And Cash Equivalents"), ("debt", b, "Total Debt"),
                          ("fcf", c, "Free Cash Flow")):
            if r in src.index and col in src.columns:
                d[n] = _num(src.at[r, col])
        if d.get("revenue") is None and d.get("net_income") is None:   # 银行没有营收字段
            continue
        if d.get("revenue") and d.get("op_income") is not None:
            d["op_margin"] = round(d["op_income"] / d["revenue"], 4)
        f["quarters"][str(col.date())] = d
    if not f["quarters"]:
        raise ValueError("没有取到任何季度财报")
    i = k.info
    for a in ("longName", "financialCurrency", "trailingPE", "forwardPE", "priceToBook", "dividendYield"):
        f[a] = i.get(a)
    try:                     # 财报日期:过去几次加下一次
        d = {str(x.date()) for x in k.get_earnings_dates(limit=12).index}
    except Exception:
        d = set()
    try:
        d |= {str(x) for x in k.calendar.get("Earnings Date") or []}
    except Exception:
        pass
    f["earnings"] = sorted(d)
    return f


def keep(old, new):
    """数据源只给近五六季:旧季度和缺失的格子用存过的补上。"""
    if not old or "quarters" not in new:
        return new
    q = {k: dict(v) for k, v in old.get("quarters", {}).items()}
    for k, v in new["quarters"].items():
        q[k] = {**q.get(k, {}), **{a: b for a, b in v.items() if b is not None or a not in q.get(k, {})}}
    dates = new.get("earnings") or []
    past = [d for d in old.get("earnings", []) if not dates or d < dates[0]]   # 改期后旧日期不留
    return {**new, "quarters": dict(sorted(q.items(), reverse=True)), "earnings": past + dates}


def _facts(names, fn, rel, errs):
    p = store.root() / rel
    old = json.loads(p.read_text("utf-8")) if p.exists() else {}
    out = {}

    def one(t):
        for n in range(3):      # Yahoo 偶尔返回空表,隔几秒再试
            try:
                return t, fn(t), None
            except Exception as e:
                err = f"{type(e).__name__}: {e}"[:160]
                if n < 2:
                    time.sleep(3 * (n + 1))
        return t, None, err

    with ThreadPoolExecutor(4) as p2:
        for t, d, e in p2.map(one, names):
            if e:
                errs[f"{t} 明细"] = e
            if d is not None or t in old:
                out[t] = keep(old.get(t), d) if d is not None else old[t]
    store.write_text(rel, json.dumps(out, ensure_ascii=False, indent=1) + "\n")


def run():
    reg, errs, t0 = store.registry(), {}, time.time()

    def lap(what):
        print(f"[{time.time() - t0:5.0f}s] {what}", flush=True)

    macro = {k: m for k, m in reg.items() if m["kind"] == "macro"}

    def one(item):
        sid, m = item
        try:
            s = MACRO[m["src"]](m["code"])
            if not len(s):
                raise ValueError("空数据")
            return sid, s, None
        except Exception as e:
            return sid, None, f"{type(e).__name__}: {e}"[:160]

    with ThreadPoolExecutor(4) as p:
        for sid, s, e in p.map(one, macro.items()):
            if e:
                errs[sid] = e
            else:
                store.save_series(sid, merge(store.load_series(sid), s))
    lap("宏观")
    prices, perr = _prices({k: m for k, m in reg.items() if m["kind"] == "price"})
    errs.update(perr)
    for t, s in prices.items():
        store.save_series(t, s)
    lap("价格")
    _facts(store.config("funds")["funds"], fund_facts, "data/funds.json", errs)
    _facts(store.config("stocks")["stocks"], stock_facts, "data/stocks.json", errs)
    lap("明细")
    ok = len(reg) - sum(1 for k in errs if k in reg)
    store.write_text("data/status.json", json.dumps(
        {"date": str(date.today()), "ok": ok, "total": len(reg), "errors": errs},
        ensure_ascii=False, indent=1) + "\n")
    print(f"取数 {ok}/{len(reg)} 成功", errs or "")
    if ok < len(reg) * 0.7:
        raise SystemExit("超过三成指标取不到,停止,避免用残缺数据结算")
