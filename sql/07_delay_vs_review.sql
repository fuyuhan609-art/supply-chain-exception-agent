WITH reviews_table AS (              
    SELECT 
    AVG (review_score) AS score,
    order_id
    FROM reviews
    GROUP BY order_id               
)
SELECT
CASE
	WHEN delay_days BETWEEN 1 AND 3 THEN '1-3'
    WHEN delay_days BETWEEN 4 AND 7 THEN '4-7'
    WHEN delay_days BETWEEN 8 AND 14 THEN '8-14'
    WHEN delay_days >= 15 THEN '15+'
    ELSE 'on_time' 
    END
AS delay_group, 
 COUNT(*)      AS total_orders,
 ROUND(AVG(rt.score), 2) AS avg_score,

COUNT(*) FILTER (
        WHERE rt.score <= 2
    ) AS low_orders,
 ROUND (
	100.0*COUNT(*) FILTER (WHERE rt.score <= 2)/total_orders,
    2
 ) AS low_score_rate

FROM delivered_orders d
JOIN reviews_table rt ON d.order_id = rt.order_id
GROUP BY delay_group
ORDER BY MIN(d.delay_days);

 