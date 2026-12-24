# Agent 工具设计 v1（2026-12-22）

## 通用约定

- **只返回事实，不做判断**：归因留给 agent，避免工具预先带入主观判断。
- **数据库只读**；参数用 `?` 占位，不拼 SQL。
- **出错时返回 `{"error": "..."}`，不抛异常**：agent 能读到错误并决定下一步，循环不会中断。
- **延迟口径**：按日期比较，签收日期 > 预计日期才算延迟。
- **统计范围**（工具 3–5）：已签收订单，即 `order_status = 'delivered'` 且有签收日期，共 96,470 单。工具 1–2 可以查任何订单。
- **比率用百分数**，保留 2 位小数，字段名以 `_pct` 结尾（`9.71` 表示 9.71%）。

## 工具总览

| 工具 | 一句话用途 | 给谁用 | 状态 |
| --- | --- | --- | --- |
| `get_order_facts` | 查一个订单的时间线、状态和各环节天数 | agent | 已实现 |
| `get_reviews` | 查一个订单的顾客评分和评论原文 | agent | 已实现 |
| `get_seller_stats` | 查一个卖家的历史表现，看这次晚交是偶发还是一贯 | agent | 已实现 |
| `get_state_baseline` | 查一个州的正常运输时间，看这次运输算不算异常 | agent | 12/25 |
| `list_delayed_orders` | 分页列出所有延迟订单 | 批量脚本 | 12/26 |

## 1. get_order_facts(order_id)

- **用途**：判断延迟责任环节之前先调用。不包含评论。
- **参数**：`order_id`（string，必填），完整的 32 位订单 ID。
- **返回字段**：

| 字段 | 含义 |
| --- | --- |
| `order_id`、`order_status` | 订单 ID、订单状态 |
| `customer_state`、`seller_states` | 顾客所在州；卖家所在州（多个用逗号分隔） |
| `seller_ids` | 卖家 ID（多个用逗号分隔），用来调用 `get_seller_stats` |
| `n_items`、`payment_total` | 商品件数；支付总额 |
| `purchase_date` | 下单日期 |
| `limit_date` | 卖家交接截止日期 |
| `carrier_date` | 交给物流的日期 |
| `delivered_date` | 签收日期 |
| `estimated_date` | 预计送达日期 |
| `delay_days` | 签收 − 预计；> 0 表示延迟 |
| `seller_handover_days` | 交给物流 − 交接截止；> 0 表示卖家交晚了 |
| `transit_days` | 签收 − 交给物流；物流运输天数 |

- **没有数据时**：还没签收的订单，`delivered_date`、`delay_days`、`transit_days` 为 null，不算错误。
- **出错时**：订单不存在 → `{"error": "order_not_found", "order_id": "..."}`

## 2. get_reviews(order_id)

- **用途**：需要顾客的说法时调用，例如缺件、发错、快递问题、联系不上卖家。不包含订单日期。
- **参数**：`order_id`（string，必填），完整的 32 位订单 ID。
- **返回字段**：

| 字段 | 含义 |
| --- | --- |
| `order_id`、`n_reviews` | 订单 ID、评论条数 |
| `reviews` | 评论列表，每条包含下面 4 个字段 |
| `review_score` | 评分，1–5 |
| `review_comment_title`、`review_comment_message` | 标题、正文（葡萄牙语原文）；只打分不写字时为 null |
| `review_date` | 评论日期 |

- **没有数据时**：订单存在但没有评论 → `n_reviews: 0`、`reviews: []`，不算错误。
- **出错时**：订单不存在 → `{"error": "order_not_found", "order_id": "..."}`

## 3. get_seller_stats(seller_id)

- **用途**：订单显示卖家晚交接时，查这个卖家的历史表现。
- **参数**：`seller_id`（string，必填），完整的 32 位卖家 ID。
- **参数来源**：`get_order_facts` 返回的 `seller_ids`；一单有多个卖家时，每个卖家各调用一次。
- **返回字段**：

| 字段 | 含义 | #10 的卖家 |
| --- | --- | ---: |
| `seller_id` | 卖家 ID | `4a3ca931…` |
| `n_orders` | 已签收订单数 | 1,772 |
| `delay_rate_pct` | 延迟率，**混有物流的责任** | 9.71 |
| `late_handover_rate_pct` | 晚交接率，**主要反映卖家自己** | 3.67 |
| `avg_handover_days` | 平均交接天数，负数表示提前 | -3.13 |
| `overall_delay_rate_pct` | 全站延迟率，用来对比 | 6.69 |
| `overall_late_handover_rate_pct` | 全站晚交接率，用来对比 | 5.73 |

- **计算口径**：一单有多个卖家时，每个卖家各算一单，全站对比值也按这个口径，所以全站延迟率是 6.69，而不是按订单算的 6.77；交接截止取该卖家在这一单里最晚的 `shipping_limit_date`。
- **样本量**：2,970 个有已签收订单的卖家里，1,733 个不到 10 单，比率不稳定，所以必须返回 `n_orders`。
- **没有数据时**：卖家存在但没有已签收订单（125 个）→ `n_orders: 0`，该卖家的比率和平均值为 null，不算错误。
- **出错时**：卖家不存在 → `{"error": "seller_not_found", "seller_id": "..."}`
- **帮助区分**：卖家环节 vs 物流环节。晚交接率高于全站，更支持卖家一贯慢；晚交接率低而延迟率高，说明延迟更可能来自交接之后。历史表现只能调整把握，不能代替这一单自己的证据。

## 4. get_state_baseline(customer_state)

- **用途**：判断一单的 `transit_days` 对该州来说是否异常。
- **参数**：`customer_state`（string，必填），两位州代码，如 `SP`；小写自动转成大写。
- **返回字段**：

| 字段 | 含义 | SP | RJ | MG（#10） |
| --- | --- | ---: | ---: | ---: |
| `customer_state` | 州代码 | SP | RJ | MG |
| `n_orders` | 已签收订单数 | 40,494 | 12,350 | 11,354 |
| `delay_rate_pct` | 延迟率 | 4.49 | 12.11 | 4.57 |
| `median_transit_days` | 准时订单运输天数的中位数：通常多久 | 4 | 8 | 7 |
| `p90_transit_days` | 准时订单运输天数的 90% 分位：多久算异常 | 10 | 16 | 14 |
| `overall_delay_rate_pct` | 全站延迟率，用来对比 | 6.77 | 6.77 | 6.77 |

- **计算口径**：运输天数只用准时订单计算，避免延迟订单把「正常」拉高。
- **样本量**：小州单数少（RR 只有 41 单），所以必须返回 `n_orders`。
- **出错时**：查不到这个州 → `{"error": "state_not_found", "customer_state": "..."}`
- **帮助区分**：物流环节 vs 承诺环节。卖家按时交接时，`transit_days` 超过该州 p90，更支持物流；没有超过却仍然延迟，更支持承诺日期定得太紧。

## 5. list_delayed_orders(limit, offset)

- **用途**：第 6 周批量归因时取订单清单。给批量脚本用，**不放进 agent 的 `TOOLS`**：agent 一次只归因一单。
- **参数**：
  - `limit`（integer，默认 100）：一页几单，范围 1–100；超过 100 按 100 处理。
  - `offset`（integer，默认 0）：跳过前几单，不能为负数。
- **返回字段**：

| 字段 | 含义 |
| --- | --- |
| `total` | 延迟订单总数，应为 6,534；用来判断有没有处理完 |
| `limit`、`offset` | 实际使用的值；`limit` 被截断时，调用方能看出来 |
| `orders` | 订单列表，每单只有 `order_id`、`delay_days`、`customer_state` |

- **排序**：按 `order_id` 升序，保证翻页时不重复、不遗漏。
- **没有数据时**：`offset` 超过总数 → `orders: []`，`total` 照常返回，不算错误。
- **出错时**：`limit < 1` 或 `offset < 0` → `{"error": "invalid_arguments", "message": "..."}`
- **帮助区分**：不参与归因，只负责取清单。

## 与 agent-design.md 的命名对照

以本文件的名字为准。

| 旧名 | 新名 | 改了什么 |
| --- | --- | --- |
| `get_review` | `get_reviews` | 改成复数：一单可能有 0 条或多条评论 |
| `get_seller_baseline` | `get_seller_stats` | 增加晚交接率；对比对象从同州卖家改为全站 |
| `get_route_baseline` | `get_state_baseline` | 从「卖家州 → 顾客州」路线简化为只看顾客州 |
| `list_exception_orders` | `list_delayed_orders` | 从按日期和模式取异常单，改为分页列出已签收的延迟单 |
