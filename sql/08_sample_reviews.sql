-- 08_sample_reviews.sql
-- 目的：抽 30 条「延迟 + 评分 1–2 分 + 有评论文字」的订单，供第 3 周人工阅读、定归因类别。
-- 输出：data/sample_reviews.csv（一单一行，正好 30 行 + 表头）
-- 运行：COPY 会写文件，所以连接时不能用 read_only=True。

COPY (
    -- ① 评论 → 一单一行
    --    一单可能有多条评论：分数取平均（和 07 一致）；
    --    文字只取「去掉空格后不为空」的那条，用 MAX 从多条里挑一条。
    --    只写 IS NOT NULL 不够：有的评论只有空格，TRIM 后是 ''。
    WITH order_reviews AS (
        SELECT
            order_id,
            AVG(review_score) AS score,
            MAX(review_comment_title)
                FILTER (WHERE TRIM(review_comment_title) <> '')   AS comment_title,
            MAX(review_comment_message)
                FILTER (WHERE TRIM(review_comment_message) <> '') AS comment_message
        FROM reviews
        GROUP BY order_id
    ),

    -- ② 商品 → 一单一行（粒度陷阱）
    --    一单可以有多件商品、多个卖家、多个品类。直接 JOIN items 会把一单拆成多行。
    --    所以先按 order_id 聚合：
    --      n_sellers / n_items：让读的人知道这单是不是多卖家、多件
    --      STRING_AGG(DISTINCT ...)：把多个卖家 / 品类拼成一格，不丢信息
    order_items AS (
        SELECT
            i.order_id,
            COUNT(*)                     AS n_items,
            COUNT(DISTINCT i.seller_id)  AS n_sellers,
            STRING_AGG(DISTINCT i.seller_id, ',')    AS seller_ids,
            STRING_AGG(DISTINCT s.seller_state, ',') AS seller_states,
            STRING_AGG(DISTINCT COALESCE(t.product_category_name_english, 'unknown'), ',')
                                         AS categories
        FROM items i
        JOIN sellers s       ON i.seller_id = s.seller_id
        JOIN products p      ON i.product_id = p.product_id
        LEFT JOIN category t ON p.product_category_name = t.product_category_name
        GROUP BY i.order_id
    )

    -- ③ 主查询：拼起来 + 三个筛选条件 + 可重复的随机抽样
    SELECT
        d.order_id,
        d.delay_days,
        ROUND(r.score, 1)   AS score,
        c.customer_state,
        oi.seller_states,
        oi.n_sellers,
        oi.n_items,
        oi.categories,
        oi.seller_ids,
        r.comment_title,
        r.comment_message
    FROM delivered_orders d
    JOIN order_reviews r ON d.order_id = r.order_id
    JOIN orders o        ON d.order_id = o.order_id     -- orders 里才有 customer_id
    JOIN customers c     ON o.customer_id = c.customer_id
    JOIN order_items oi  ON d.order_id = oi.order_id
    WHERE d.delay_days > 0                  -- 延迟（沿用 delivered_orders 的口径）
      AND r.score <= 2                      -- 差评（平均分，1.5 也算）
      AND r.comment_message IS NOT NULL     -- 有文字（空白已在 CTE 里排除）
    -- 为什么不直接 LIMIT 30：不排序时拿到的是存储顺序最前面的 30 条，不随机。
    -- hash(order_id) 对同一单永远得到同一个值 → 顺序「看起来随机」，但每次重跑都一样。
    ORDER BY hash(d.order_id)
    LIMIT 30
) TO 'data/sample_reviews.csv' (HEADER, DELIMITER ',');
