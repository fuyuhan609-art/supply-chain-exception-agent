"""5 个工具的冒烟测试。运行：python scripts/test_tools.py"""
import sys
from pathlib import Path

# tools.py 在 agent/ 里，先告诉 Python 去哪里找
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "agent"))

from tools import (
    get_order_facts,
    get_reviews,
    get_seller_stats,
    get_state_baseline,
    list_delayed_orders,
)

ORDER_10 = "be9d88133ac0473fda4ebbdc48d5140c"
SELLER_10 = "4a3ca9315b744ce9f8e9374361493884"

# 1. get_order_facts
facts = get_order_facts(ORDER_10)
assert facts["transit_days"] == 23
assert facts["seller_ids"] == SELLER_10
assert get_order_facts("abc")["error"] == "order_not_found"

# 2. get_reviews
assert get_reviews(ORDER_10)["n_reviews"] == 1
assert get_reviews("abc")["error"] == "order_not_found"

# 3. get_seller_stats
stats = get_seller_stats(SELLER_10)
assert stats["n_orders"] == 1772  # 1949 = 忘了先按「卖家 + 订单」聚合
assert stats["late_handover_rate_pct"] == 3.67
assert get_seller_stats("abc")["error"] == "seller_not_found"

# 4. get_state_baseline
rj = get_state_baseline("rj")  # 故意小写，检查会不会转成大写
assert rj["customer_state"] == "RJ"
assert rj["delay_rate_pct"] == 12.11  # 6.77 = 漏了 FILTER，算成全站
assert rj["p90_transit_days"] == 16  # 24 = 把延迟订单也算进去了
assert get_state_baseline("XX")["error"] == "state_not_found"

# 5. list_delayed_orders
page = list_delayed_orders(limit=500)  # 故意超过上限，检查会不会截断
assert page["total"] == 6534
assert page["limit"] == 100
assert len(page["orders"]) == 100
assert all(order["delay_days"] > 0 for order in page["orders"])  # 失败 = 漏了 WHERE，混进准时订单
assert list_delayed_orders(limit=0)["error"] == "invalid_arguments"

print("ALL OK")
