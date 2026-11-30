# 数据质量检查（2026-11-28）

SQL 见 `sql/01_data_check.sql`。

## 1. 行数

| 表          | 行数      |
| ----------- | --------- |
| orders      | 99,441    |
| items       | 112,650   |
| payments    | 103,886   |
| reviews     | 99,224    |
| customers   | 99,441    |
| products    | 32,951    |
| sellers     | 3,095     |
| geolocation | 1,000,163 |
| category    | 71        |

发现：orders 里有 775 单在 items 表中没有商品行（99,441 − 98,666）。

## 2. 缺失值

只列缺失率大于 0 的列。items、payments、customers、sellers、geolocation、category 六张表**没有缺失**。

| 表       | 列                            | 缺失率 | 原因 / 影响                                  |
| -------- | ----------------------------- | ------ | -------------------------------------------- |
| orders   | order_approved_at             | 0.16%  |                                              |
| orders   | order_delivered_carrier_date  | 1.79%  |                                              |
| orders   | order_delivered_customer_date | 2.98%  | 大部分是未签收订单，见第 3 节                |
| reviews  | review_comment_title          | 88.34% | 多数顾客只打分、不写标题                     |
| reviews  | review_comment_message        | 58.70% | 同上                                         |
| products | product_category_name 等 4 列 | 1.85%  | 4 列缺失率完全相同，说明是同一批商品整行缺失 |
| products | 重量、长宽高 4 列             | 0.01%  |                                              |

## 3. 订单状态与签收时间

| 状态        | 总单数 | 签收时间为空 | 解读                          |
| ----------- | ------ | ------------ | ----------------------------- |
| delivered   | 96,478 | 8            | ⚠️ 矛盾：已签收却没有签收时间 |
| shipped     | 1,107  | 1,107        | 正常：还在路上                |
| canceled    | 625    | 619          | ⚠️ 6 单取消了却有签收时间     |
| unavailable | 609    | 609          | 正常                          |
| invoiced    | 314    | 314          | 正常                          |
| processing  | 301    | 301          | 正常                          |
| created     | 5      | 5            | 正常                          |
| approved    | 2      | 2            | 正常                          |

## 4. 结论与处理规则

- 8 单 delivered 订单缺少签收时间

这些订单的状态显示已经交付，但 order_delivered_customer_date 为 NULL，无法确认实际交付日期。

处理方式：

将这 8 单标记为数据质量异常。

在计算准时交付率和延迟天数时排除这些订单，因为缺少实际签收时间，无法判断是否准时或延迟。

单独记录缺失数量，不将它们默认归类为准时或延迟订单。

保留原始数据，不自行填补签收时间

6 单 canceled 订单存在签收时间

这些订单的状态显示已取消，但却存在实际签收时间，与正常业务逻辑不一致。

处理方式：

将这 6 单标记为数据质量异常。

不将它们纳入已交付订单的准时交付率和 Lead Time 计算。

保留原始签收时间，进一步调查订单状态与交付记录是否存在数据同步或状态更新问题。

在没有额外证据前，不自行修改订单状态。

- **延迟分析的有效样本**：delivered 且签收时间不为空，共 96,470 单
