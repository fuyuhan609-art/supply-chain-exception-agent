-- 整体延迟率 + 平均延迟天数, 以及根据延迟天数分桶
select 
 COUNT(*) AS total_orders,
 COUNT(*) FILTER (
        WHERE delay_days > 0
    ) AS delay_orders,
 ROUND (
	100.0*delay_orders/total_orders,
    2
 ) AS delay_rate,
 ROUND(AVG(delay_days) FILTER  (
        WHERE delay_days > 0
    ), 2) AS avg_delay_days
FROM delivered_orders;

select
CASE
    WHEN delay_days BETWEEN 1 AND 3 THEN '1-3'
    WHEN delay_days BETWEEN 4 AND 7 THEN '4-7'
    WHEN delay_days BETWEEN 8 AND 14 THEN '8-14'
    WHEN delay_days >= 15 THEN '15+'
END AS bucket ,
COUNT(*) AS n ,
ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER () , 2) AS pct
FROM delivered_orders
WHERE delay_days > 0
GROUP BY bucket
ORDER BY MIN(delay_days);


