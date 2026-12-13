-- 09_handover_transit.sql
-- 目的：给 30 条样本加两列字段证据，区分「卖家交接晚」还是「物流运输慢」
--   seller_handover_days = 交给物流的日期 − 应交接截止日期（> 0 = 卖家交晚了）
--   transit_days         = 签收日期 − 交给物流的日期（物流运输花了几天）

WITH sample AS (
    SELECT order_id
    FROM read_csv_auto('data/sample_reviews.csv')
),
ship_limit AS (
    -- shipping_limit_date 是每件商品一行 → 先按 order_id 聚合成一单一行
    -- MAX = 取最晚的截止时间，对卖家最宽松
    SELECT order_id,
           CAST(MAX(shipping_limit_date) AS DATE) AS limit_date
    FROM items
    GROUP BY order_id
)
SELECT s.order_id,
       l.limit_date,
       CAST(o.order_delivered_carrier_date  AS DATE) AS carrier_date,
       CAST(o.order_delivered_customer_date AS DATE) AS delivered_date,
       date_diff('day', limit_date,   carrier_date)   AS seller_handover_days,
       date_diff('day', carrier_date, delivered_date) AS transit_days
FROM sample s
JOIN ship_limit l ON l.order_id = s.order_id
JOIN orders o     ON o.order_id = s.order_id
ORDER BY seller_handover_days DESC;
