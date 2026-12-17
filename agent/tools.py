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
           STRING_AGG(DISTINCT s.seller_state, ',')                 AS seller_states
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
    return {col: _to_jsonable(val) for col, val in zip(columns, row)}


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
                "seller_handover_days（>0 表示卖家晚于截止日交给物流）、transit_days（物流运输天数），"
                "还有订单状态、金额、买卖双方所在州。"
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
]

# 名字 → 函数 的映射。明天的循环收到 tool_calls 时，按 function.name 在这里找函数执行
TOOL_FUNCTIONS = {
    "get_order_facts": get_order_facts,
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
