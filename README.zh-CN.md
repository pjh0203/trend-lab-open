# trend-lab-open

[English](README.md)

**让 AI 做长线投资研究,再用程序检验它到底准不准。**

Claude 负责研究、辩论和写预测;普通 Python 程序负责取数、锁定预测、判对错。模型不能给自己打分。

> 仅供研究和学习,不构成投资建议,不下单,不给买卖评级。示例名单不是推荐。

## 现状
早期实验。**还没有任何一条预测到期,所以没有证据说明这套方法准。** 它的用处就是把这件事测出来,结果也可能是“辩论没有比历史频率更准”。

## 它怎么做
| 做法 | 为什么 |
|---|---|
| 预测写成程序能判的规则,带概率和到期日 | 事后没法改口 |
| 收录后加 sha256 哈希链 | 改动旧预测会报错 |
| 每条都和历史基率比误差分 | 猜对不算本事,比“按历史频率猜”更准才算 |
| 五个角色先各自盲评,再交锋;**原话存档** | 减少互相附和,以后能查谁说过什么、谁更准 |
| **财报验证**:“下一季利润率 ≥X;若达标,60 天内跑赢大盘” | 财报一出,程序自动判数字,再判股价反应 |
| **失败预演**:先假设一年后错了,再倒推原因 | 逼出早期信号,裁决时必须回应 |
| **来源编号**:每个带单位的数字标 `[1]` | 一眼看出数字从哪来;程序会查漏标 |

哈希链能发现改动,但挡不住仓库主人重写整条历史。需要对外证明时,请另做外部时间戳。

先看示例(全部虚构):[报告](examples/runs/stock-DEMO-2026-09-30.md) · [辩论存档](examples/debates/stock-DEMO-2026-09-30.json) · [预测](examples/inbox/stock-DEMO-2026-09-30.json)

## 怎么运转
```
周六  GitHub Actions(只用 Python):取数 → 判定到期预测 → 更新成绩单和待办
周日  Claude 云端定时任务:读待办 → 辩论 → 写报告和预测 → 推送
推送后 GitHub Actions:检查并锁定新预测
```
研究部分用 Claude 订阅的定时任务,不需要另买 API。额度和可用性以你的套餐为准。

## 开始使用
1. 点 **Use this template**,建一个**私有**仓库。取到的行情数据会存进仓库,不宜公开转发。
2. 改 `config/stocks.json` 和 `config/funds.json`。计价货币默认折成瑞典克朗。
3. Settings → Secrets and variables → Actions → Variables,新建 `LAB_ENABLED` = `true`。
4. 在 Actions 页手动运行一次 `lab`,取历史数据。
5. 按 [docs/scheduled-prompt.md](docs/scheduled-prompt.md) 建定时任务。

本机试用:
```
pip install -r requirements.txt
python -m pytest -q
python -m lab check examples/runs/stock-DEMO-2026-09-30.md
```

## 局限
- 行情来自 Yahoo Finance 的非官方接口,可能中断、有错,也受其使用条款约束。
- 财报数字只支持 Yahoo 有的几项(收入、利润、现金流等);订单、分部利润判不了,一次性项目也可能造成“假达标”。
- 五个角色是同一个模型,独立性有限。
- `lab check` 只查写法,不能证明来源真的支持那个数字。
- 程序能判的多是价格和宏观指标,不等于公司论点本身对错。
- 长期趋势要多年才能验证;同类不足 10 条判定时不下结论。
- 提示词和程序提示目前只有中文。

## 类似项目
锁定预测再打分并不是这里首创,可以一起看:
[brier](https://github.com/Noisyxl/brier)、
[llm-forecast-pipeline](https://github.com/9jaboii/llm-forecast-pipeline)、
[forecasting-swarm](https://github.com/hayderi/forecasting-swarm)。
角色分工、来源编号和失败预演受
[TradingAgents](https://github.com/TauricResearch/TradingAgents) 启发,没有使用它的代码。

## 许可
代码用 [MIT](LICENSE)。数据不包含在内。
