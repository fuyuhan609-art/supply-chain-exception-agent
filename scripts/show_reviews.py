"""Print sampled reviews one by one for manual reading.

Usage (from the repo root):
    python scripts/show_reviews.py          # rows 1-15
    python scripts/show_reviews.py 16 30    # rows 16-30
"""
import csv
import sys

start = int(sys.argv[1]) if len(sys.argv) > 1 else 1
end = int(sys.argv[2]) if len(sys.argv) > 2 else 15

sys.stdout.reconfigure(encoding="utf-8")

with open("data/sample_reviews.csv", encoding="utf-8") as f:
    rows = list(csv.DictReader(f))

for i, r in enumerate(rows, 1):
    if not (start <= i <= end):
        continue
    print(
        f"#{i} | {r['order_id'][:8]} | 延迟{r['delay_days']}天 | {r['score']}分 | "
        f"{r['customer_state']}<-{r['seller_states']} | {r['categories']} | 卖家数{r['n_sellers']}"
    )
    print(f"   标题: {r['comment_title']}")
    print(f"   评论: {r['comment_message']}")
    print()
