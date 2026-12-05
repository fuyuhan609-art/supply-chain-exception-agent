SELECT
    COUNT(DISTINCT d.order_id) AS n_orders,
    ROUND (
	100.0*COUNT(DISTINCT d.order_id) FILTER (WHERE d.delay_days > 0) /COUNT(DISTINCT d.order_id) ,
    2
    )as seller_delay_rate,
    i.seller_id
FROM delivered_orders d
JOIN items i
    ON d.order_id = i.order_id
GROUP BY i.seller_id
HAVING COUNT(DISTINCT d.order_id)>= 50
ORDER BY seller_delay_rate DESC, n_orders DESC
LIMIT 10;