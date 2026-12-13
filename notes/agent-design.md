# Agent 设计草稿 v0（2026-12-10）

> 目标：把第 1–2 周的 SQL 分析和人工归因规则，变成一个**每天能跑一次的延迟异常 agent**。
> 原则：**SQL 负责算数，AI 负责读评论和做判断，人负责拍板。**

---

## 1. 这个 agent 每天交付什么

一份**每日异常简报**（Markdown，后面可以换成看板）。运营负责人扫一眼，就知道今天该先处理哪几单。

```
# 延迟异常简报 · 2018-03-15（as-of 日期）

## 今日概览
- 在途订单 1,234 单，其中已逾期 56 单，3 天内将逾期 41 单
- 今日新增异常卖家 2 个（延迟率超过同州基准 3 倍）

## 优先处理（前 10 单，按优先级分数排序）
| # | 订单 | 状态 | 逾期/剩余天数 | 金额 | 主原因 | 证据 | 建议动作 |
|---|------|------|---------------|------|--------|------|----------|
| 1 | 9aad86a6 | 已逾期 4 天 | +4 | R$ 189 | 卖家环节 | 交接晚 12 天；评论"开票很慢" | 催卖家 + 主动通知客户 |
| … |

## 需要升级处理
- 卖家 xxxx：近 30 天延迟率 30.14%，同州基准 5.35%，建议约谈或降权

## 无法判断（需人工看）
- 4 单：评论只有情绪，没有环节线索
```

**为什么这样设计：** 延迟 1–7 天是差评率上升最快的区间（9% → 68%），所以简报重点是**还来得及挽回的订单**，不是事后统计。

---

## 2. 两种模式

| 模式 | 处理对象 | 输出 |
|------|----------|------|
| **A. 事后归因**（先做） | 已签收、已延迟、带评论的订单 | 每单一个主原因 + 证据 + 建议动作 |
| **B. 事前预警**（后做） | 某个 as-of 日期时还没签收的订单 | 已逾期 / 即将逾期清单，按优先级排序 |

### 模式 B 的关键：用"回放日期"模拟每天运行
Olist 是 2016-09 到 2018-10 的历史数据，没有"今天"。做法是选一个 **as-of 日期**（例如 2018-03-15），假装今天就是这一天：

- 在途 = 下单时间 ≤ as-of，且签收时间为空或 > as-of
- **只能用 as-of 当天已经知道的信息**：不能用最终签收日期、不能用之后才写的评论。否则就是"偷看答案"（数据泄露）。
- 这样还能做评测：预警说"会逾期"的订单，事后看是不是真的逾期了。

（数据里还有 1,107 单状态是 `shipped`、一直没签收，可以单独列为"长期在途/疑似丢件"。）

---

## 3. 工具（agent 能调用的函数）

AI **不自己写 SQL**，只能调用下面这些固定函数。每个函数背后是一条已经核对过口径的 SQL（对应 `notes/metrics.md`）。这样数字永远一致，AI 也不会算错。

| 工具函数 | 返回什么 | 来自 |
|----------|----------|------|
| `get_order_facts(order_id)` | 下单/交接截止/交给物流/签收/预计送达日期、`delay_days`、`seller_handover_days`、`transit_days`、金额、买卖双方州 | `sql/02`、`sql/09` |
| `get_review(order_id)` | 评分、评论标题和正文（葡萄牙语原文） | reviews 表 |
| `get_seller_baseline(seller_id)` | 该卖家延迟率、同州卖家整体延迟率、订单数 | `sql/05` |
| `get_route_baseline(seller_state, customer_state)` | 该路线准时订单的运输天数中位数和 90% 分位 | 新写 |
| `list_exception_orders(as_of, mode)` | 当天要处理的订单 ID 列表 | 新写 |

- 数据库用**只读方式**连接：`duckdb.connect("olist.duckdb", read_only=True)`
- 工具只返回事实，不做判断。

---

## 4. AI 负责的判断

### 4.1 归因（用 `notes/attribution-taxonomy.md` 的规则）
按优先级判断主原因：
1. 商品 / 履约问题 → 2. 卖家环节 → 3. 物流环节 → 4. 承诺环节 → 5. 无法判断

**硬规则（写进提示词，并在代码里再检查一遍）：**
- `seller_handover_days > 0` → 主原因优先归为卖家环节
- 卖家按时交接且 `transit_days > 15`（准时订单的 90% 分位）→ 归物流；评论只有症状时 `confidence = "medium"`，并加次要标签 `field_only`
- 字段没有异常、评论也没有线索，或者评论和字段矛盾 → 归"无法判断"
- 不能只根据延迟天数推断责任方

### 4.2 每单的输出格式（固定 JSON，方便检查和评测）
```json
{
  "order_id": "9aad86a6...",
  "primary_cause": "seller_fulfillment",
  "secondary_tags": ["slow_invoice"],
  "evidence": {
    "fields": ["seller_handover_days = 12", "transit_days = 18"],
    "review_quote": "nota fiscal ... demorou"
  },
  "confidence": "high",
  "suggested_action": "remind_seller",
  "escalate": false
}
```
- **必须给证据**：引用了哪个字段、数值多少，评论里的哪句话。
- 代码检查：字段数值必须和工具返回的一致，评论引用必须是原文里真的有的句子。不通过就退回重做，或者直接标为"无法判断"。

### 4.3 建议动作（固定选项，不让 AI 自由发挥）
| 主原因 | 建议动作 |
|--------|----------|
| 卖家环节 | `remind_seller`（催卖家）；同一卖家反复出现 → `escalate_seller` |
| 物流环节 | `contact_carrier`（联系物流）+ `notify_customer`（通知客户） |
| 承诺环节 | `review_promise_date`（复查预计送达日期的设置） |
| 商品 / 履约 | `reship_or_refund`（补发或退款） |
| 无法判断 | `human_review`（转人工） |

agent **只给建议，不执行任何动作**（不发消息、不退款）。

---

## 5. 优先级分数（决定简报里的排序）

```
优先级 = 差评风险 × 订单金额 × 是否还来得及
```
- **差评风险**：直接用第 2 周算出的曲线。已逾期 1–3 天 ≈ 0.32，4–7 天 ≈ 0.68，8 天以上 ≈ 0.80；即将逾期的订单用 1–3 天的值估计。
- **订单金额**：`payments.payment_value` 按订单加总。
- **是否还来得及**：逾期 ≤ 7 天的权重高；超过 7 天，差评率已经到顶，权重降低（但仍列出，用于售后补偿）。

第一版先用这个简单公式，**排序理由要能一句话讲清楚**。以后再考虑用模型预测。

---

## 6. 评测（怎么证明 agent 做得对）

1. **扩充标注集**：在现有 30 单的基础上，再人工标注到约 100 单。按延迟天数分组抽样，每组都要有。
2. **归因准确率**：agent 的主原因和人工标注一致的比例，同时看每个类别各自的准确率。重点看"物流"：现在样本里物流占 70%（21 单），其中 16 单只有字段证据（`field_only`）。要分开统计"把握高"和"把握中"两组的准确率，并检查 15 天门槛换成按路线（`get_route_baseline`）以后，结果会不会变。
3. **证据检查通过率**：输出里引用的字段和评论，是否都能在原数据里找到。
4. **预警命中率（模式 B）**：as-of 日期时说"3 天内会逾期"的订单，事后真的逾期了多少；漏掉了多少。
5. **成本**：每 100 单花多少 token、多少钱。

结果写进 `notes/eval-results.md`，每改一次提示词就重跑一次，记录变化。

---

## 7. 日志和留痕

每次运行保存一份 `runs/YYYY-MM-DD/`：
- `trace.jsonl`：每单调用了哪些工具、返回了什么、AI 输出了什么
- `brief.md`：当天的简报
- `eval.json`（如果有标注）

这样任何一条建议都能追溯："为什么说这单是卖家的问题？"

---

## 8. 开工前要先修的一个口径问题

`notes/metrics.md` 里的准时规则用的是**精确到时分秒的时间戳**，而 `sql/02_delay.sql` 和所有 findings 用的是**按日期比较**（先 `CAST AS DATE` 再比）。两种算法结果不同：

| 算法 | 延迟单数（已签收 96,470 单中） |
|------|------|
| 按时间戳比较（metrics.md 的写法） | 7,826 |
| 按日期比较（sql/02 和 findings 的写法） | 6,534（= 6.77%） |

差别是"预计送达当天送到"的 1,292 单。预计送达日期在数据里是当天零点，按时间戳比较，当天任何时候送到都算"晚"，这不合理。
**建议：统一用"按日期比较"，并改掉 metrics.md 里的 SQL。** agent 的工具函数只用这一种定义。

---

## 9. 开发顺序（第 2 个月）

| 周 | 做什么 | 完成标准 |
|----|--------|----------|
| 1 | 统一口径；写 `tools.py`（第 3 节的函数），每个函数配一个小测试 | 用 30 单样本调用，结果和 `notes/review-reading.md` 一致 |
| 2 | 模式 A：单个订单的归因（提示词 + JSON 输出 + 证据检查） | 30 单跑通，算出第一版准确率 |
| 3 | 标注到约 100 单；改提示词；写评测脚本 | `eval-results.md` 有至少两轮对比 |
| 4 | 每日简报 + 优先级排序；模式 B 预警（as-of 回放） | 选 3 个 as-of 日期生成简报，并检查预警命中率 |

技术栈：Python + DuckDB + Claude API（工具调用）。API 密钥放在 `.env`（已在 `.gitignore` 里）。第一版**不需要**框架，直接写一个循环就够了；以后需要时再考虑 LangGraph。

---

## 10. 做完以后，简历上可以如实写的内容

（只在真正做完、有结果之后才写，数字以评测结果为准）
- Built an LLM agent (Claude API, tool calling) that attributes delivery delays to seller, logistics or promise-date causes, with field-level evidence for every decision
- Defined KPI metrics (on-time rate, delay days, lead time) in SQL/DuckDB and resolved an inconsistency between two delay definitions
- Created a labelled evaluation set (~100 orders) and measured attribution accuracy across prompt versions
- Produced a daily exception report ranking at-risk orders by review-risk × order value
