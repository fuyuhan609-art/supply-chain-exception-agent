SELECT
    COUNT(DISTINCT d.order_id) AS n_orders,
    ROUND (
	100.0*COUNT(DISTINCT d.order_id) FILTER (WHERE d.delay_days > 0) /COUNT(DISTINCT d.order_id) ,
    2
    )as category_delay_rate,
    COALESCE(t.product_category_name_english, 'unknown') AS category
FROM delivered_orders d
JOIN items i
    ON d.order_id = i.order_id
JOIN products p
    ON i.product_id = p.product_id
LEFT JOIN category t
    ON p.product_category_name = t.product_category_name
GROUP BY category
HAVING COUNT(DISTINCT d.order_id)>= 500
ORDER BY category_delay_rate DESC, n_orders DESC
LIMIT 10;