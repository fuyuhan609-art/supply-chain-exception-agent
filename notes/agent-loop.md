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
