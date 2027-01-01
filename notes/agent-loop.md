1. How the Agent Loop Works

When the model requests two order lookups in one response, the message flow is:

Step

Role

Content

1

user

User's request

2

assistant

Two tool_calls requesting order facts

3

tool

Result for the first call, matched by tool_call_id

4

tool

Result for the second call, matched by tool_call_id

5

assistant

Final analysis based on both tool results

Flow: User → Assistant tool calls → Execute tools → Return all tool results → Assistant final response.

Every tool call must have a corresponding tool result before the model continues.

2. Two Layers of Protection

Maximum API calls: 5. Count model API requests rather than individual tool calls because one response may contain multiple tool calls. This limits API costs and prevents endless loops. Tool failures return structured error messages instead of crashing the program, allowing the model to retry or explain the problem.

execute_tool handles three main errors:

Unknown tool: return unknown_tool.

Invalid JSON arguments: return invalid_arguments.

Database execution failure: return database_error, log the exception, and avoid unlimited retries.

All tool results are serialized with json.dumps() before being returned to the model.

3. Implementation Lessons

Append the assistant message containing tool_calls to the conversation history before appending tool results. Otherwise, the conversation history becomes inconsistent.

call.function.arguments is a JSON string, not a Python dictionary. Parse it with json.loads() before accessing its fields.

When using DeepSeek reasoning mode, preserve and pass back reasoning_content as required by the API's conversation format.

The model name used in this project changed from deepseek-chat to deepseek-flash; keep the configured model name consistent with the API's supported model identifiers.

4.  Real Run: Order Investigation

**Order ID:** `be9d88133ac0473fda4ebbdc48d5140c`

- The Agent completed the investigation with **2 API calls and 2 tool calls**, using 2,911 tokens in total.
- `get_order_facts` returned structured order information: delivery was 8 days late, seller handover took 1 day, and transit took 23 days.
- `get_reviews` returned one review with a score of 1. The customer complained that the product had not arrived and that the seller had not responded after being asked to investigate the postal transfer.
- The Agent classified the primary cause as `seller_fulfillment`, with **low confidence**, and added `no_response` as a secondary tag.

**My interpretation:**

The seller handed the order to the carrier one day after the estimated handover date, which supports a seller-side issue. However, the 23-day transit time also suggests a possible logistics issue. The review mentions a postal transfer problem and no response from the seller.

The Agent correctly identified conflicting evidence instead of treating the classification as certain. A useful next improvement would be to distinguish the initial seller handover delay from the subsequent carrier transit delay more explicitly.

Rerun with new tools (12/27)

| 版本              | 调用的工具                                       | API 次数 | tokens | primary_cause      | confidence |
| ----------------- | ------------------------------------------------ | -------- | ------ | ------------------ | ---------- |
| 旧提示词（12/19） | get_order_facts、get_reviews                     | 2        | 2,911  | seller_fulfillment | low        |
| 新提示词（12/27） | 上面 2 个 + get_state_baseline、get_seller_stats | 3        | 6,936  | logistics          | high       |

变化的原因：
新版增加了 get_state_baseline 和 get_seller_stats，提供目的地州的运输时间基准和卖家历史交接表现；同时修改了归因规则，允许在运输异常明显且运输延迟贡献大于卖家交接延迟时，优先归因为 logistics。因此 #10 从 seller_fulfillment 变成 logistics，confidence 从 low 提升到 high。

#10、#8 和人工标注不同，我的判断：
Agent 的归因是基于现有规则和证据做出的判断，不一定等于人工标注。需要逐单检查订单时间线、评论和历史基准，判断差异来自证据不足、规则边界还是人工标注本身存在主观性。不能为了让结果一致而直接修改 Agent 结论。

## 6. Rule v2 check (12/28)

| 订单     | primary_cause      | confidence          | tokens |
| -------- | ------------------ | ------------------- | ------ |
| #8       | delivery_promise   | medium              | 6,835  |
| #10      | logistics          | medium              | 7,172  |
| 6cf92785 | seller_fulfillment | medium              | 7,031  |
| b77b82b6 | seller_fulfillment | high（应为 medium） | 7,533  |

- 归因对了，不代表理由也对：6cf9 的 evidence 说 14 不大于 8，模型会比错大小。
- 只看评论内容不够，还要对日期：b77b 的破损说的不是这一单。

## 7. 500-order batch (01/01)

**运行数据**（代码版本 `1cf7614`，名单是按 `order_id` 排序的前 500 个延迟订单）

| 项目 | 结果 |
| --- | --- |
| 成功 / 失败 / 重复 | 500 / 0 / 0 |
| 重试过的单 | 5（都在第 2 次成功） |
| tokens | 共 3,689,785，平均 7,380（不含失败那次的用量） |
| 耗时 | 共约 24 分钟，平均 2.9 秒 |
| 费用 | 约 ¥1.2（按 50 单实际扣费 ¥0.12 推算） |

**归因分布**

| primary_cause | agent | 占比 | 只看字段规则 |
| --- | ---: | ---: | ---: |
| logistics | 387 | 77.4% | 394 |
| seller_fulfillment | 75 | 15.0% | 78 |
| delivery_promise | 27 | 5.4% | 28 |
| product_fulfillment | 8 | 1.6% | 0 |
| unknown | 3 | 0.6% | 0 |

- 489/500（97.8%）与字段规则一致。这是**执行规则的一致性，不是准确率**：agent 用的就是这套规则。准确率要等第 9 周人工标注后再算。
- 414 单（82.8%）带 `field_only`：评论没有提供环节线索，归因主要靠日期字段。
- 不一致的 11 单都是评论改变了结论：8 单归商品，3 单归 unknown。

**发现的问题**

1. **规则漏洞**：规则 1 只要求「破损」核对评论日期，没有写「发错 / 缺件」要不要核对。评论早于签收时，模型处理不一致：`11f13470` 没有采用，`01015fb6`、`0d6cc221`、`11804550` 采用了。
2. **签收日期可能不准**：`0096668e`、`01015fb6` 的顾客在系统签收日之前就说已经收到商品，延迟天数不一定可信。
3. **confidence 不稳定**：`0030d783` 用同样的规则跑两次，归因都是 `seller_fulfillment`，把握一次 medium、一次 low。
4. **evidence 会写错**：`01015fb6` 先写评论「晚于签收」，又改口说「实际早于」。

现在不改 prompt：影响约 1% 的单，留到第 10 周改进时一起处理，避免 500 单混入两套规则。

**抽查 5 单**

| 订单 | agent | 关键事实 | 我的判断 | 理由 |
| --- | --- | --- | --- | --- |
| `11f13470` | unknown / low | 2018-01-19 评论要求退「发错的商品」，02-07 才签收；卖家晚交 5 天，运输超出 p90 25 天，例外成立 | 待填 | 待填 |
| `01015fb6` | product_fulfillment / low | 2018-02-01 评论说收到的和图片不符，02-06 才签收；卖家按时，运输超出 p90 15 天 | 待填 | 待填 |
| `04a28263` | product_fulfillment / medium | 2018-03-07 评论说墨盒不能用，03-11 才签收；卖家晚交 12 天，运输超出 p90 3 天，例外不成立 | 待填 | 待填 |
| `0096668e` | logistics / medium | 2018-07-21 评论说商品满足需求，09-17 才签收；卖家按时，运输超出 p90 57 天 | unknown | 评论比系统签收日早 58 天，时间线矛盾。只能说系统记录晚了 60 天，要先核实签收时间 |
| `0017afd5` | logistics / medium | 1 星，没有文字；卖家提前 7 天交货，运输超出 p90 10.1 天，延迟 4 天 | 待填 | 待填 |
