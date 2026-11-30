# Olist 指标卡片（Metrics）

> 数据粒度：以 `orders` 表中的一行代表一个订单。以下交付类指标默认只评估 `order_status = 'delivered'` 且所需时间字段不为 `NULL` 的订单。

## 1. OTIF（On Time In Full，准时且足量交付率）

**定义：** OTIF 衡量订单是否同时满足“在承诺日期或之前送达”以及“订购的全部商品均完整交付”两个条件。

**Olist 字段与可计算性：**

- 准时部分（On Time）：`orders.order_delivered_customer_date`（实际送达时间）与 `orders.order_estimated_delivery_date`（预计送达时间）。
- 足量部分（In Full）：需要订单承诺/订购数量与实际交付数量的可靠对照。
- Olist 的 `order_items` 提供订单商品行等信息，但没有可靠的实际交付数量字段，无法确认每件商品是否全部交付。

**结论：** Olist 可以计算 On-Time Delivery，但仅凭现有字段不能可靠计算完整 OTIF；缺少的是 In-Full（足量交付）信息。不要把准时交付率称为 OTIF。

## 2. Lead Time（下单到客户签收时长）

**定义：** Lead Time 是从客户下单到客户实际收到订单所经历的时间。

**Olist 字段（`orders`）：**

- 起点：`order_purchase_timestamp`
- 终点：`order_delivered_customer_date`

**计算：**

```sql
SELECT
    order_id,
    (epoch(order_delivered_customer_date)
     - epoch(order_purchase_timestamp)) / 86400.0 AS lead_time_days
FROM orders
WHERE order_status = 'delivered'
  AND order_purchase_timestamp IS NOT NULL
  AND order_delivered_customer_date IS NOT NULL;
```

单位为天，保留小数。计算平均值时，对同一筛选范围使用 `AVG(lead_time_days)`。

## 3. 准时交付率（On-Time Delivery Rate）

**定义：** 在实际交付时间和预计交付时间都完整的已交付订单中，实际送达时间不晚于预计送达时间的订单占比。

**Olist 字段（`orders`）：**

- 实际送达：`order_delivered_customer_date`
- 预计送达：`order_estimated_delivery_date`
- 状态筛选：`order_status`

**计算口径：**

- 分子：`order_delivered_customer_date <= order_estimated_delivery_date` 的订单数。
- 分母：`order_status = 'delivered'` 且上述两个时间字段均非 `NULL` 的订单数。
- 排除未交付、取消，以及缺少任一比较时间戳的订单；缺失日期的已交付订单应单独报告，不判定为准时或延迟。

**计算：**

```sql
SELECT
    COUNT(*) FILTER (
        WHERE order_delivered_customer_date
              <= order_estimated_delivery_date
    ) AS on_time_orders,
    COUNT(*) AS eligible_delivered_orders,
    ROUND(
        100.0 * COUNT(*) FILTER (
            WHERE order_delivered_customer_date
                  <= order_estimated_delivery_date
        ) / NULLIF(COUNT(*), 0),
        2
    ) AS on_time_rate_pct
FROM orders
WHERE order_status = 'delivered'
  AND order_delivered_customer_date IS NOT NULL
  AND order_estimated_delivery_date IS NOT NULL;
```

## 4. 延迟天数（Delivery Delay Days）

**定义：** 延迟天数是实际送达时间减去预计送达时间的时间差；正数代表晚到，零代表准时，负数代表提前送达。

**Olist 字段（`orders`）：**

- 实际送达：`order_delivered_customer_date`
- 预计送达：`order_estimated_delivery_date`

**计算：**

```sql
SELECT
    order_id,
    (epoch(order_delivered_customer_date)
     - epoch(order_estimated_delivery_date)) / 86400.0
        AS delay_days
FROM orders
WHERE order_status = 'delivered'
  AND order_delivered_customer_date IS NOT NULL
  AND order_estimated_delivery_date IS NOT NULL;
```

单位为天，保留小数。若只想统计“延迟天数”，可将负数截为 0：

```sql
GREATEST(
    (epoch(order_delivered_customer_date)
     - epoch(order_estimated_delivery_date)) / 86400.0,
    0
) AS late_days
```

## 口径与数据质量备注

- 所有时间差都使用实际时间戳计算；`epoch(timestamp)` 的差值除以 `86400.0`，得到可带小数的天数。
- 交付表现指标仅纳入 `delivered` 订单，并按各指标要求排除缺失时间戳的记录。
- `delivered` 但 `order_delivered_customer_date IS NULL` 是数据质量异常：不归类为准时或延迟，应报告数量/比例并调查。
- 准时交付率与延迟天数是两个不同指标：前者是比例，后者是每笔订单的时间差。
- 计算结果应注明筛选条件和分母，避免把“可评估订单中的准时率”误解为“全部订单中的准时率”。
