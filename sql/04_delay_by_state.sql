SELECT
    COUNT(*) AS n_orders,
    ROUND (
	100.0*COUNT(*) FILTER (WHERE d.delay_days > 0) /COUNT(*) ,
    2
    )as state_delay_rate,
    c.customer_state
FROM delivered_orders d
JOIN orders o
    ON d.order_id = o.order_id
JOIN customers c
    ON o.customer_id = c.customer_id
GROUP BY c.customer_state
HAVING COUNT(*) >= 500
ORDER BY state_delay_rate 
DESC LIMIT 10;
