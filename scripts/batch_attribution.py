"""批量归因：逐单调用 agent，每单结果追加一行到 data/attribution.jsonl。

用法（在仓库根目录）：python scripts/batch_attribution.py 10
"""

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "agent"))  # loop.py 和 tools.py 在 agent/ 里

from loop import run
from tools import list_delayed_orders

OUT_PATH = ROOT / "data" / "attribution.jsonl"
MAX_RETRIES = 2  # 第一次失败后，最多再试 2 次

def run_with_retry(order_id: str) -> dict:
    """跑一单；失败就重试，返回最后一次的结果。"""
    for attempt in range(MAX_RETRIES + 1):  # 空 1：第一次 + 重试次数
        try:
            result = run(order_id)  # 空 2：调用 agent
        except Exception as e:
            result = {"order_id": order_id, "error": "exception", "detail": f"{type(e).__name__}: {e}"}
        if "error" not in result:  # 空 3：成功了就停
            break
        print(f"⚠ 第 {attempt + 1} 次失败：{result['error']}")
        time.sleep(1)
    result["attempts"] = attempt + 1  # attempt 从 0 开始，所以 +1
    return result

def main(n: int) -> None:
    orders = list_delayed_orders(limit=n)["orders"]  # 空 4：取出订单列表
    ok = failed = 0
    for i, order in enumerate(orders, 1):
        print(f"\n===== {i}/{len(orders)} {order['order_id']} =====")
        start = time.time()
        result = run_with_retry(order["order_id"])  # 空 5：这一单的 ID
        result["seconds"] = round(time.time() - start, 1)

        with open(OUT_PATH, "a", encoding="utf-8") as f:  # 空 6：追加模式
            f.write(json.dumps(result, ensure_ascii=False) + "\n")  # 空 7：dict → 一行 JSON

        if "error" in result:
            failed += 1
        else:
            ok += 1
    print(f"\n完成：成功 {ok}，失败 {failed}，结果在 {OUT_PATH}")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 10)