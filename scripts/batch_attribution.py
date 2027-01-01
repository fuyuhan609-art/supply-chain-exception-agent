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
PAGE_SIZE = 100  # list_delayed_orders 一页最多 100 单

def load_done() -> set:
    """读结果文件，返回已经成功的 order_id。失败的不算，下次会重跑。"""
    done = set()                          # 空集合：像列表，但不会有重复
    if not OUT_PATH.exists():             # 第一次运行，文件还不存在
        return done
    with open(OUT_PATH, encoding="utf-8") as f:
        for line in f:                    # 一次读一行，一行就是一单
            try:
                row = json.loads(line)    # 空 1：这一行字符串 → dict
            except json.JSONDecodeError:
                continue                  # 坏行（中断时只写了一半）跳过
            if "error" not in row:        # 空 2：这一单是成功的
                done.add(row["order_id"])  # 空 3：放进这一单的 ID
    return done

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

def load_orders(n: int) -> list:
    """一页一页地取名单，直到取够 n 单。"""
    orders = []
    for offset in range(0, n, PAGE_SIZE):       # n=250 时，offset 是 0、100、200
        page = list_delayed_orders(limit=min(PAGE_SIZE, n - offset), offset=offset)  # 空 1、2
        orders.extend(page["orders"])           # 空 3：把这一页的订单逐个加进去
    return orders

def main(n: int) -> None:
    orders = load_orders(n)
    done = load_done()
    todo = [o for o in orders if o["order_id"] not in done]  # 只留下还没完成的
    print(f"名单 {len(orders)} 单，已完成 {len(orders) - len(todo)} 单，这次要跑 {len(todo)} 单")
    ok = failed = 0
    for i, order in enumerate(todo, 1):
        print(f"\n===== {i}/{len(todo)} {order['order_id']} =====")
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