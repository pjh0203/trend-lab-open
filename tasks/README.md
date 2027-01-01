# 定时任务入口

1. `pip install -q -r requirements.txt`,再运行 `python -m lab due`。
2. 列表为空:什么都不改,直接结束。
3. 否则按 funds → shock → stock → group 的顺序,**每次最多做 2 个任务**,其余留给下次。
   - `funds` 按 `tasks/funds.md`
   - `shock` 按 `tasks/shock.md`
   - `stock` 按 `tasks/stock.md`
   - `group` 按 `tasks/group.md`
4. 每个任务写三个文件,文件名用任务给的 `run`:
   - `runs/<run>.md` 报告(汇总,给人看)
   - `debates/<run>.json` 辩论存档(原话,供以后调用)
   - `inbox/<run>.json` 预测(没有预测就不写)
5. 只提交这三类文件,推送到 `main`。推送被拒绝就先 `git pull --rebase` 再试一次;仍失败就推到 `claude/<run>` 分支,并在结尾说明。

## 辩论步骤(各任务共用)
1. **盲评**:并行调用 bull、bear、baserate、priced、linkage 五个子代理。给同一份材料,互相看不到对方的意见。
2. **交锋**:只把分歧最大的 1–2 点交给对立双方再各答一次。
3. **失败预演**(shock 不做):单独再调用一次 bear,告诉它「一年后这个判断已经错了」,让它倒推原因,不讨论会不会发生。股票线假设股价跌了三分之一;基金线假设首选趋势的基金落后全球宽基 15 个百分点。要 3 个互不相同的原因,每个写清机制、早期信号、现在有没有出现。
4. **裁决**:由你汇总。不投票、不取平均。失败预演里已经出现的信号,必须在裁决里回应;能由程序判定的早期信号,优先写成预测。写清分歧在事实还是在目标,哪些是同一个赌注。

## 辩论存档 `debates/<run>.json`
```json
{"run": "…", "date": "YYYY-MM-DD", "tickers": ["ERIC-B.ST"], "topic": "",
 "roles": {"bull": "原话全文", "bear": "…", "baserate": "…", "priced": "…", "linkage": "…"},
 "crossfire": [{"topic": "争的是什么", "bull": "回应原话", "bear": "回应原话", "conceded": "谁让了什么"}],
 "premortem": "原话全文",
 "verdict": "裁决:采纳了谁、没采纳谁、为什么"}
```
角色的话**原样保存,不改写、不美化**。shock 只需三个角色和裁决。

报告里写「## 辩论结果」:一张表,列出多头、空头、基率、估值、关联各自的结论和概率,再写交锋后谁让步,最后写裁决。

## 报告写法:来源编号
- 正文里每个带单位的数字(%、亿、万、倍等)后面标 `[1]`、`[2]`。整张表同一个来源时,标在表头即可。
- 文末「## 来源」逐条写:`[1] 标题,YYYY-MM-DD,网址或 data/ 路径`。日期是资料发布日,数据文件写最后一条数据的日期。
- 只读到搜索摘要、没读到原文的,在标题后注明「仅摘要」。自己算出来的,标所用的来源并写「计算」。
- 「## 失败预演」写成 1. 2. 3.,每条都要有「早期信号:」和「现在:」(已出现 / 未出现 / 未查到)。
- 提交前运行 `python -m lab check runs/<run>.md`,通过才提交。它只查写法,不代表内容正确。

## 预测格式
```json
{
  "predictions": [{
    "line": "fund",
    "trend": "趋势名,跨期保持一致",
    "statement": "一句人话",
    "why": "依据,一两句",
    "p": 0.6,
    "due": "2027-06-30",
    "rule": {"type": "relative", "series": "VVSM.DE", "vs": "EUNL.DE", "op": ">=", "value": 0.0}
  }],
  "portfolios": []
}
```
- 规则写法见 `lab/rules.py` 开头,可用指标见 `config/series.json`、`config/funds.json`、`config/stocks.json`。小数 0.05 = 5%。
- `p` 是这句话**成真**的概率,0.05–0.95。写之前先用 `lab base` 查基率,再读 `reports/lessons.md`;偏离基率超过 0.15 要在 `why` 里说明证据。
- 到期日在 60–400 天之后。一个长期趋势拆成约 3、6、12 个月的检查点。
- 每个任务 3–6 条,覆盖不同的驱动因素,不要把同一个赌注写很多遍。
- 每条预测尽量写 `"roles": {"bull": 0.6, "bear": 0.4, …}`:各角色在**盲评时**给这句话的概率。程序会据此算出哪个角色更准。没给过概率的角色不写,不要代填。

### 财报类预测(写法见 `lab/filings.py` 开头)
用来验证“下一季某个数字如果怎样,股价会怎样”。一组三条:
```json
{"p": 0.55, "rule": {"type": "report", "ticker": "ERIC-B.ST", "period": "2026-12-31", "metric": "op_margin", "op": ">=", "value": 0.22}}
{"p": 0.60, "rule": {"type": "reaction", "when": {"ticker": "ERIC-B.ST", "period": "2026-12-31", "metric": "op_margin", "op": ">=", "value": 0.22}, "vs": "^OMXSBGI", "days": 60, "op": ">=", "value": 0.0}}
{"p": 0.65, "rule": {"type": "reaction", "when": {"ticker": "ERIC-B.ST", "period": "2026-12-31", "metric": "op_margin", "op": "<=", "value": 0.22}, "vs": "^OMXSBGI", "days": 60, "op": "<=", "value": 0.0}}
```
(还要写 line、trend、statement、why;`due` 由程序按财报日算,不用写。)
- reaction 的 `p` 是**条件成立时**的概率;条件没出现就不计分。
- 去年同一季可能含一次性项目(出售收益、对价调整、重组费)。定门槛前先查原文剔除;有公司指引时先倒推,双方都给 80% 以上的门槛没有检验价值,要改。
- 门槛用 `data/stocks.json` 的口径,先用 `lab base` 看最近几季的数字。季节性强的公司要对照去年同一季。
- 订单、市场份额这类数据源里没有的数字,程序判不了,写进「待查问题」。
- 程序判不了的重要问题,写进报告的「待查问题」,不要硬凑成预测。
