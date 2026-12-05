-- 按日期比较；延迟天数 = 签收日期 − 预计送达日期；大于 0 才算延迟
CREATE OR REPLACE VIEW delivered_orders AS
SELECT 
 order_id,
 CAST(order_delivered_customer_date AS DATE) AS delivered_date, 
 CAST(order_estimated_delivery_date AS DATE) AS estimated_date,
 date_diff('day',
		  estimated_date,
          delivered_date) 
	AS delay_days                                        
FROM orders            
WHERE order_status = 'delivered'
      And order_delivered_customer_date is NOT NULL;            

-- 随机抽 10 行
SELECT * FROM delivered_orders USING SAMPLE 10;

-- 总行数和满足某条件的行数
SELECT
    COUNT(*)                                AS total,
    COUNT(*) FILTER (WHERE delay_days > 0) AS over_0_days
FROM delivered_orders;


-- 检查
SELECT
    COUNT(*) AS total,
    COUNT(*) FILTER (
        WHERE delay_days > 0
    ) AS delayed_orders,
    COUNT(*) FILTER (
        WHERE delay_days <= 0
    ) AS on_time_orders,
    ROUND(
        100.0 * COUNT(*) FILTER (
            WHERE delay_days <= 0
        ) / COUNT(*),
        2
    ) AS on_time_rate
FROM delivered_orders;