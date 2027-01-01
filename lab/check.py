"""检查报告写法:数字有没有来源编号,失败预演有没有写全。只查格式,不判断内容对不对。

来源编号:正文用 [1],文末「## 来源」逐条写 `[1] 标题,YYYY-MM-DD,网址或 data/ 路径`。
"""
import json
import re

REF = re.compile(r"\[(\d+)\](?!\((?:https?:|\.|\/))")      # 排除 markdown 链接,但允许 [1](计算)
SRC = re.compile(r"^\s*(?:[-*]\s*)?\[(\d+)\]\s*(.*)$")
FIGURE = re.compile(r"\d[\d,.]*\s*(?:%|％|亿|万|倍|个百分点|个基点|bp)")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
PLACE = re.compile(r"https?://\S+|\b(?:data|reports|ledger|runs|research)/\S+")
OWN = ("预测", "分歧", "辩论", "模拟组合", "待查", "失败预演", "怎么验证", "上期核对", "来源")     # 这些段落是自己的判断,不要求编号
CAUSES = 3
ROLES = {"bull": "多头", "bear": "空头", "baserate": "基率", "priced": "估值", "linkage": "关联"}


def _sections(text):
    out, title, rows = [], "", []
    for line in text.splitlines():
        if line.startswith("## "):
            out.append((title, rows))
            title, rows = line[3:].strip(), []
        else:
            rows.append(line)
    return out + [(title, rows)]


def _uncited(rows):
    """带单位的数字所在的行要有编号;表头有编号时,整张表算已标。"""
    covered = False
    for i, line in enumerate(rows):
        s = line.strip()
        if s.startswith("|"):
            if i == 0 or not rows[i - 1].strip().startswith("|"):
                covered = bool(REF.search(s))
                continue
            if covered:
                continue
        if FIGURE.search(s) and not REF.search(s):
            yield s


def problems(text, premortem=True):
    bad, secs = [], _sections(text)
    src = {}
    for title, rows in secs:
        if title.startswith("来源"):
            for line in rows:
                m = SRC.match(line)
                if not m:
                    continue
                if m[1] in src:
                    bad.append(f"来源 [{m[1]}] 重复")
                src[m[1]] = m[2]
    if not src:
        bad.append("「## 来源」里没有编号来源")
    for n, s in src.items():
        if not DATE.search(s):
            bad.append(f"来源 [{n}] 没有日期")
        if not PLACE.search(s):
            bad.append(f"来源 [{n}] 没有网址或数据路径")
    body = [(t, r) for t, r in secs if not t.startswith("来源")]
    used = {n for _, rows in body for n in REF.findall("\n".join(rows))}
    bad += [f"正文引用了 [{n}],来源里没有" for n in sorted(used - set(src), key=int)]
    bad += [f"来源 [{n}] 正文没有用到" for n in sorted(set(src) - used, key=int)]
    for title, rows in body:
        if not any(title.startswith(o) for o in OWN):
            bad += [f"数字没有来源编号:{s[:50]}" for s in _uncited(rows)]
    if premortem:
        rows = next((r for t, r in secs if t.startswith("辩论")), None)
        if rows is None:
            bad.append("缺少「## 辩论结果」")
        else:
            bad += [f"辩论结果没写 {n} 的意见" for n in (*ROLES.values(), "裁决") if n not in "\n".join(rows)]
        rows = next((r for t, r in secs if t.startswith("失败预演")), None)
        if rows is None:
            bad.append("缺少「## 失败预演」")
        else:
            causes = re.split(r"(?m)^\s*\d+\.\s", "\n".join(rows))[1:]
            if len(causes) < CAUSES:
                bad.append(f"失败预演要写 {CAUSES} 个原因,现在 {len(causes)} 个")
            for i, c in enumerate(causes, 1):
                bad += [f"失败预演第 {i} 条缺「{k}」" for k in ("早期信号", "现在") if k not in c]
    return bad


def debate(doc, shock=False):
    """辩论存档:每个角色的原话、交锋、失败预演、裁决是否齐全。"""
    if not isinstance(doc, dict):
        return ["辩论存档顶层必须是对象"]
    need = ("bull", "bear", "linkage") if shock else tuple(ROLES)
    roles = doc.get("roles") if isinstance(doc.get("roles"), dict) else {}
    bad = [f"辩论存档缺少 {ROLES[k]} 的原话" for k in need if not str(roles.get(k) or "").strip()]
    if not doc.get("tickers") and not doc.get("topic"):
        bad.append("辩论存档缺少 tickers 或 topic")
    for k, name in (("crossfire", "交锋"), ("premortem", "失败预演"), ("verdict", "裁决")):
        if not doc.get(k) and not (shock and k != "verdict"):
            bad.append(f"辩论存档缺少 {name}")
    return bad


def debate_file(path):
    if not path.exists():
        return [f"缺少辩论存档 debates/{path.name}"]
    try:
        return debate(json.loads(path.read_text("utf-8")), path.name.startswith("shock-"))
    except ValueError as e:
        return [f"辩论存档无法解析:{e}"]


def file(path):
    return problems(path.read_text("utf-8"), premortem=not path.name.startswith("shock-"))
