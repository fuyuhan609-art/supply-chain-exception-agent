"""agent 的工具：每个工具 = 一个 Python 函数 + 一份给模型看的说明书（JSON schema）。

原则（notes/agent-design.md 第 3 节）：工具只返回事实，不做判断。
判断「是哪个环节的问题」是模型的工作，工具只负责把数据库里的事实查出来。

自测（在仓库根目录）：python agent/tools.py [order_id ...]
"""

import json
import sys
from datetime import date, datetime
from pathlib import Path

import duckdb

# 用脚本自己的位置定位数据库，这样不管在哪个目录运行都能找到
DB_PATH = Path(__file__).resolve().parent.parent / "olist.duckdb"

# ---------------------------------------------------------------------------
# Part A：工具函数（真正干活的，由你的代码执行，模型碰不到）
# ---------------------------------------------------------------------------

# SQL 基本就是 sql/09，改了三处：
#   1. 样本 CTE 换成 WHERE o.order_id = ?（查一单）
#   2. JOIN 换成 LEFT JOIN（还没签收的订单 delivered 为 NULL，也要能查到）
#   3. 多加了状态、下单/预计日期、delay_days、金额、买卖双方州
ORDER_FACTS_SQL = """
WITH item_agg AS (
    -- items 是一件商品一行 → 先聚合成一单一行（同 sql/08、sql/09 的「先聚合再 JOIN」）
    SELECT i.order_id,
           CAST(MAX(i.shipping_limit_date) AS DATE)                 AS limit_date,
           COUNT(*)                                                 AS n_items,
           STRING_AGG(DISTINCT s.seller_state, ',')                 AS seller_states,
           STRING_AGG(DISTINCT i.seller_id, ',')                    AS seller_ids
    FROM items i
    JOIN sellers s ON s.seller_id = i.seller_id
    WHERE i.order_id = ?
    GROUP BY i.order_id
),
pay AS (
    SELECT order_id, ROUND(SUM(payment_value), 2) AS payment_total
    FROM payments
    WHERE order_id = ?
    GROUP BY order_id
)
SELECT o.order_id,
       o.order_status,
       c.customer_state,
       ia.seller_states,
       ia.seller_ids,
       ia.n_items,
       p.payment_total,
       CAST(o.order_purchase_timestamp      AS DATE) AS purchase_date,
       ia.limit_date,
       CAST(o.order_delivered_carrier_date  AS DATE) AS carrier_date,
       CAST(o.order_delivered_customer_date AS DATE) AS delivered_date,
       CAST(o.order_estimated_delivery_date AS DATE) AS estimated_date,
       -- 派生字段：都按「日期」比较，和 delivered_orders 视图口径一致
       date_diff('day', estimated_date, delivered_date) AS delay_days,            -- > 0 = 晚于承诺
       date_diff('day', ia.limit_date,  carrier_date)   AS seller_handover_days,  -- > 0 = 卖家交晚了
       date_diff('day', carrier_date,   delivered_date) AS transit_days           -- 物流运输天数
FROM orders o
LEFT JOIN customers c ON c.customer_id = o.customer_id
LEFT JOIN item_agg ia ON ia.order_id = o.order_id
LEFT JOIN pay p       ON p.order_id  = o.order_id
WHERE o.order_id = ?
"""


def _to_jsonable(value):
    """DuckDB 返回的 date 对象 json.dumps 不认识，转成 '2018-03-01' 这样的字符串。"""
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def get_order_facts(order_id: str) -> dict:
    """查一单的时间线事实和派生字段。查不到时返回 error，而不是抛异常。"""
    # read_only=True：agent 只能读，不可能改坏数据库
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        # 用 ? 占位传参，不用 f-string 拼 SQL。order_id 是模型生成的，
        # 拼接的话，模型（或者评论里的恶意文字）就可能注入任意 SQL
        cur = con.execute(ORDER_FACTS_SQL, [order_id, order_id, order_id])
        row = cur.fetchone()  # 一单只有一行；查不到是 None
        if row is None:
            # 返回一个结果告诉模型「没查到」，模型可以据此回答或换个 ID；
            # 抛异常的话整个 agent 循环会崩掉
            return {"error": "order_not_found", "order_id": order_id}
        columns = [d[0] for d in cur.description]  # 列名，顺序和 row 一致
    facts = {col: _to_jsonable(val) for col, val in zip(columns, row)}
    return add_exception_fields(facts)


def add_exception_fields(facts: dict) -> dict:
    """算好运输超出天数，以及物流优先例外是否成立，不让模型自己算。"""
    p90 = get_state_baseline(facts["customer_state"]).get("p90_transit_days")
    transit = facts["transit_days"]
    handover = facts["seller_handover_days"]
    delay = facts["delay_days"]
    if None in (p90, transit, handover, delay):  # 日期不全，算不了
        return facts
    excess = round(transit - p90, 1)
    facts["transit_excess_days"] = excess
    facts["logistics_exception"] = handover > 0 and excess > handover and delay > handover
    return facts


# 一单可能有 0 条、1 条或多条评论（Olist 里 547 单有多条，768 单没有评论）
REVIEWS_SQL = """
SELECT review_score,
       review_comment_title,
       review_comment_message,
       CAST(review_creation_date AS DATE) AS review_date
FROM reviews
WHERE order_id = ?
ORDER BY review_creation_date
"""


def get_reviews(order_id: str) -> dict:
    """查一单的全部评论。没有评论返回空列表；订单本身不存在返回 error。"""
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        # 先确认订单存在：否则「假 ID」和「真订单但没评论」都会返回空列表，模型分不清
        exists = con.execute("SELECT 1 FROM orders WHERE order_id = ?", [order_id]).fetchone()
        if exists is None:
            return {"error": "order_not_found", "order_id": order_id}

        cur = con.execute(REVIEWS_SQL, [order_id])
        rows = cur.fetchall()  # 多行 → fetchall；0 行时是空列表 []
        columns = [d[0] for d in cur.description]

    # 每一行转成一个 dict。只打分不写字的评论，message 是 None → json 里变成 null，原样保留
    reviews = [{col: _to_jsonable(val) for col, val in zip(columns, row)} for row in rows]
    # 空列表不是错误：这单的事实就是「顾客没有写评论」
    return {"order_id": order_id, "n_reviews": len(reviews), "reviews": reviews}


# 先压成「一个卖家的一单 = 一行」再算比率：items 是一件商品一行，
# 直接 COUNT 会把 #10 卖家的 1,772 单数成 1,949
SELLER_STATS_SQL = """
WITH seller_orders AS (
    SELECT i.seller_id,
           i.order_id,
           d.delay_days,                                                      -- > 0 = 晚于承诺
           date_diff('day', CAST(MAX(i.shipping_limit_date) AS DATE),
                            CAST(o.order_delivered_carrier_date AS DATE)) AS handover_days  -- > 0 = 卖家交晚了
    FROM items i
    JOIN delivered_orders d ON d.order_id = i.order_id   -- 视图：只含已签收订单
    JOIN orders o           ON o.order_id = i.order_id
    GROUP BY i.seller_id, i.order_id, d.delay_days, o.order_delivered_carrier_date
)
-- 带 FILTER 的列只统计这个卖家，不带的统计全站，所以一次查询两边都有
SELECT COUNT(*) FILTER (WHERE seller_id = ?)                                                      AS n_orders,
       ROUND(100.0 * AVG(CAST(delay_days > 0 AS INTEGER))    FILTER (WHERE seller_id = ?), 2)     AS delay_rate_pct,
       ROUND(100.0 * AVG(CAST(handover_days > 0 AS INTEGER)) FILTER (WHERE seller_id = ?), 2)     AS late_handover_rate_pct,
       ROUND(AVG(handover_days)                              FILTER (WHERE seller_id = ?), 2)     AS avg_handover_days,
       ROUND(100.0 * AVG(CAST(delay_days > 0 AS INTEGER)), 2)                                     AS overall_delay_rate_pct,
       ROUND(100.0 * AVG(CAST(handover_days > 0 AS INTEGER)), 2)                                  AS overall_late_handover_rate_pct
FROM seller_orders
"""


def get_seller_stats(seller_id: str) -> dict:
    """查一个卖家的历史表现。没有已签收订单时 n_orders = 0、比率为 None；卖家不存在返回 error。"""
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        # 先确认卖家存在：否则「假 ID」和「真卖家但没有已签收订单」都是 n_orders = 0，模型分不清
        exists = con.execute("SELECT 1 FROM sellers WHERE seller_id = ?", [seller_id]).fetchone()
        if exists is None:
            return {"error": "seller_not_found", "seller_id": seller_id}

        cur = con.execute(SELLER_STATS_SQL, [seller_id] * 4)  # SQL 里有 4 个 ?
        row = cur.fetchone()  # 没有 GROUP BY 的聚合永远返回一行
        columns = [d[0] for d in cur.description]
    return {"seller_id": seller_id, **dict(zip(columns, row))}


# 延迟率用全部已签收订单，中位数和 p90 只用准时订单：
# 两种口径用 FILTER 分开，不能写进最外层 WHERE（那样延迟率会变成 0）
STATE_BASELINE_SQL = """
WITH state_orders AS (
    -- 一单 = 一行
    SELECT c.customer_state,
           d.delay_days,
           date_diff('day', CAST(o.order_delivered_carrier_date AS DATE), d.delivered_date) AS transit_days
    FROM delivered_orders d
    JOIN orders o    ON o.order_id = d.order_id
    JOIN customers c ON c.customer_id = o.customer_id
)
SELECT COUNT(*) FILTER (WHERE customer_state = ?) AS n_orders,
       ROUND(100.0 * AVG(CAST(delay_days > 0 AS INTEGER)) FILTER (WHERE customer_state = ?), 2) AS delay_rate_pct,
       MEDIAN(transit_days)             FILTER (WHERE customer_state = ? AND delay_days <= 0) AS median_transit_days,
       QUANTILE_CONT(transit_days, 0.9) FILTER (WHERE customer_state = ? AND delay_days <= 0) AS p90_transit_days,
       ROUND(100.0 * AVG(CAST(delay_days > 0 AS INTEGER)), 2) AS overall_delay_rate_pct
FROM state_orders
"""


def get_state_baseline(customer_state: str) -> dict:
    """查一个州的延迟率和准时订单的运输天数基准。州不存在返回 error。"""
    state = customer_state.strip().upper()  # 模型可能传 'rj' 或 ' RJ '，统一成 'RJ'；下面都用 state
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        # 先确认这个州存在：否则假州会得到 n_orders = 0，看起来像真的
        exists = con.execute("SELECT 1 FROM customers WHERE customer_state = ? LIMIT 1", [state]).fetchone()
        if exists is None:
            return {"error": "state_not_found", "customer_state": state}

        cur = con.execute(STATE_BASELINE_SQL, [state] * 4)  # SQL 里有 4 个 ?
        row = cur.fetchone()
        columns = [d[0] for d in cur.description]
    return {"customer_state": state, **dict(zip(columns, row))}


# 给批量脚本用的「名单」：先数一共几单，再按页取。
# 只要延迟订单，所以直接用 WHERE（不像上面要同时算两种口径，才用 FILTER）
DELAYED_TOTAL_SQL = "SELECT COUNT(*) FROM delivered_orders WHERE delay_days > 0"

DELAYED_PAGE_SQL = """
SELECT d.order_id, d.delay_days, c.customer_state
FROM delivered_orders d
JOIN orders o    ON o.order_id = d.order_id
JOIN customers c ON c.customer_id = o.customer_id
WHERE d.delay_days > 0
ORDER BY d.order_id   -- 固定顺序，翻页才不会重复或遗漏
LIMIT ? OFFSET ?
"""


def list_delayed_orders(limit: int = 100, offset: int = 0) -> dict:
    """分页列出已签收的延迟订单。给批量脚本用，不放进 TOOLS。"""
    if limit < 1 or offset < 0:
        return {"error": "invalid_arguments", "message": "limit 必须 >= 1，offset 必须 >= 0"}
    limit = min(limit, 100)  # 一页最多 100 单，超过就按 100 处理

    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        total = con.execute(DELAYED_TOTAL_SQL).fetchone()[0]  # 从 (6534,) 里取出数字
        cur = con.execute(DELAYED_PAGE_SQL, [limit, offset])  # 顺序和 SQL 里的 ? 一致
        rows = cur.fetchall()
        columns = [d[0] for d in cur.description]
    orders = [dict(zip(columns, row)) for row in rows]  # 每一行转成一个 dict
    return {"total": total, "limit": limit, "offset": offset, "orders": orders}


# ---------------------------------------------------------------------------
# Part B：工具说明书（发给模型的 tools 参数）
# 模型只看得到这一部分：name 决定它怎么称呼工具，description 决定它什么时候调用，
# parameters 是参数的 JSON schema，决定它怎么填参数
# ---------------------------------------------------------------------------
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_order_facts",
            "description": (
                "查询一个订单的时间线事实：下单、卖家交接截止（limit_date）、交给物流（carrier_date）、"
                "签收、预计送达日期，以及派生字段 delay_days（>0 表示晚于承诺）、"
                "seller_handover_days（>0 表示卖家晚于截止日交给物流）、transit_days（物流运输天数）、"
                "transit_excess_days（运输比该州 p90 多几天）、logistics_exception（物流优先例外是否成立），"
                "还有订单状态、金额、买卖双方所在州、卖家 ID（seller_ids，多个用逗号分隔）。"
                "在判断延迟责任环节（卖家 / 物流 / 承诺）之前先调用。不包含评论内容。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {
                        "type": "string",
                        "description": "完整的 32 位订单 ID，例如 be9d88133ac0473fda4ebbdc48d5140c",
                    },
                },
                "required": ["order_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_reviews",
            "description": (
                "查询一个订单的顾客评论：评分（1–5）、评论标题、评论内容（葡萄牙语原文）和发布日期。"
                "一单可能有 0 条或多条评论；只打分不写字时内容为 null。"
                "需要顾客的说法来判断时调用，例如商品缺件或发错、快递问题、联系不上卖家、"
                "评论和订单字段是否矛盾。不包含订单日期等字段。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {
                        "type": "string",
                        "description": "完整的 32 位订单 ID，例如 be9d88133ac0473fda4ebbdc48d5140c",
                    },
                },
                "required": ["order_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_seller_stats",
            "description": (
                "查询一个卖家的历史表现（只统计已签收订单）：订单数 n_orders、延迟率 delay_rate_pct、"
                "晚交接率 late_handover_rate_pct、平均交接天数 avg_handover_days（负数表示提前），"
                "以及全站对比值 overall_*。带 _pct 的字段是百分数，9.71 表示 9.71%。"
                "当订单显示卖家晚交接（seller_handover_days > 0），需要判断是偶发还是一贯时调用。"
                "延迟率包含物流造成的延迟，晚交接率主要反映卖家自己；n_orders 很小时比率不稳定。"
                "不包含单个订单的信息。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "seller_id": {
                        "type": "string",
                        "description": (
                            "完整的 32 位卖家 ID，来自 get_order_facts 的 seller_ids；"
                            "有多个卖家时每次只传一个"
                        ),
                    },
                },
                "required": ["seller_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_state_baseline",
            "description": (
                "查询顾客所在州的配送基准（只统计已签收订单）：订单数 n_orders、延迟率 delay_rate_pct、"
                "准时订单运输天数的中位数 median_transit_days（通常多久）和 90% 分位 p90_transit_days（多久算异常），"
                "以及全站延迟率 overall_delay_rate_pct。带 _pct 的字段是百分数，4.49 表示 4.49%。"
                "需要判断一单的 transit_days 对该州来说是否异常时调用，"
                "例如区分物流运输过慢和预计送达日期定得太紧。n_orders 很小时基准不稳定。"
                "不包含单个订单的信息。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "customer_state": {
                        "type": "string",
                        "description": "两位巴西州代码，例如 SP，来自 get_order_facts 的 customer_state",
                    },
                },
                "required": ["customer_state"],
            },
        },
    },
]

# 名字 → 函数 的映射。循环收到 tool_calls 时，按 function.name 在这里找函数执行
TOOL_FUNCTIONS = {
    "get_order_facts": get_order_facts,
    "get_reviews": get_reviews,
    "get_seller_stats": get_seller_stats,
    "get_state_baseline": get_state_baseline,
}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ids = sys.argv[1:] or [
        "be9d88133ac0473fda4ebbdc48d5140c",  # #10：预期 handover 1 / transit 23
        "9f1887ee4f71cd4db972aeac47ca54f7",  # #5：预期 handover 6 / transit 10
        "abc",                               # 假 ID：预期 order_not_found
    ]
    for oid in ids:
        # 传给模型时也是这样：结果 dict → json.dumps 成字符串 → 放进 role: "tool" 的 content
        print(json.dumps(get_order_facts(oid), ensure_ascii=False, indent=2))

    print("\n----- get_reviews -----")
    for oid in [
        "be9d88133ac0473fda4ebbdc48d5140c",  # #10：1 条，提到 correios 转运
        "0035246a40f520710769010f752e7507",  # 有 2 条评论的订单
        "00143d0f86d6fbd9f9b38ab440ac16f5",  # 没有评论的订单：预期 reviews = []
        "abc",                               # 假 ID：预期 order_not_found
    ]:
        print(json.dumps(get_reviews(oid), ensure_ascii=False, indent=2))

    print("\n----- get_seller_stats -----")
    for sid in [
        "4a3ca9315b744ce9f8e9374361493884",  # #10 的卖家：预期 1772 / 9.71 / 3.67 / -3.13
        "001e6ad469a905060d959994f1b41e4f",  # 真实卖家，没有已签收订单：预期 n_orders = 0
        "abc",                               # 假 ID：预期 seller_not_found
    ]:
        print(json.dumps(get_seller_stats(sid), ensure_ascii=False, indent=2))

    print("\n----- get_state_baseline -----")
    for st in [
        "SP",  # 预期 40494 / 4.49 / 中位数 4 / p90 10
        "rj",  # 故意小写：预期 RJ，12350 / 12.11 / 8 / 16
        "MG",  # #10 的州：预期 11354 / 4.57 / 7 / 14
        "XX",  # 假州：预期 state_not_found
    ]:
        print(json.dumps(get_state_baseline(st), ensure_ascii=False, indent=2))

    print("\n----- list_delayed_orders -----")
    print(json.dumps(list_delayed_orders(limit=2), ensure_ascii=False, indent=2))  # 预期 total = 6534
    big = list_delayed_orders(limit=500)
    print("limit=500 →", big["limit"], len(big["orders"]))     # 预期 100 100
    print("limit=0   →", list_delayed_orders(limit=0))         # 预期 invalid_arguments
    print("offset=99999 →", list_delayed_orders(offset=99999))  # 预期 orders = []
