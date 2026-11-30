-- 01_data_check.sql：数据质量检查（11/28）
-- 运行环境：DuckDB，数据库 olist.duckdb（由 00_load.sql 生成）

-- 1. 每张表各列的缺失率（只关注 null_percentage > 0 的列）
SELECT column_name, null_percentage FROM (SUMMARIZE orders);
SELECT column_name, null_percentage FROM (SUMMARIZE items);
SELECT column_name, null_percentage FROM (SUMMARIZE payments);
SELECT column_name, null_percentage FROM (SUMMARIZE reviews);
SELECT column_name, null_percentage FROM (SUMMARIZE customers);
SELECT column_name, null_percentage FROM (SUMMARIZE products);
SELECT column_name, null_percentage FROM (SUMMARIZE sellers);
SELECT column_name, null_percentage FROM (SUMMARIZE geolocation);
SELECT column_name, null_percentage FROM (SUMMARIZE category);

-- 2. order_status 分布：了解订单都停在履约流程的哪一步
SELECT order_status, COUNT(*) AS n
FROM orders
GROUP BY 1
ORDER BY n DESC;

-- 3. 各状态下签收时间为空的单数：找出状态和时间戳矛盾的订单
SELECT
    order_status,
    COUNT(*) AS total_orders,
    COUNT(*) - COUNT(order_delivered_customer_date) AS missing_delivery_date_orders
FROM orders
GROUP BY order_status
ORDER BY total_orders DESC;

