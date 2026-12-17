"""结构化输出：让 DeepSeek 把差评按 5 类归因输出 JSON，并校验结果。

用法（在仓库根目录）：python scripts/classify_review.py 3 5 9 10 13
参数是 sample_reviews.csv 里的第几条（和 notes/review-reading.md 的 # 编号一致）。
"""

import csv
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

sys.stdout.reconfigure(encoding="utf-8")

# ① 读 key（同 hello_deepseek.py）
load_dotenv()
api_key = os.getenv("DEEPSEEK_API_KEY")
if api_key is None:
    sys.exit("没读到 DEEPSEEK_API_KEY：检查仓库根目录的 .env 和变量名")

# ② 建 client（同 hello_deepseek.py）
client = OpenAI(api_key=api_key, base_url="https://api.deepseek.com")

# ---------- 新增：system prompt ----------
# 四部分：角色 → 5 个取值及定义 → 判断规则 → 输出格式（含 "json" 一词 + 示例）
SYSTEM_PROMPT = """你是巴西电商平台延迟订单的归因分析员。输入是一条顾客写的葡萄牙语差评，订单已经晚于预计送达日期。

请判断问题主要出在哪个环节，primary_cause 只能取下面 5 个值之一：
- product_fulfillment：商品缺件、少件、发错，或同一订单里其他商品已到、某件没到。只说"没收到"不算。
- seller_fulfillment：卖家处理订单、开票（nota fiscal）或把商品交给承运商的环节晚了，例如"迟迟没有寄出"。
- logistics：交给承运商之后的运输、邮政（Correios）、末端配送出了问题，例如包裹滞留、无法取件、投递失败。
- delivery_promise：没有任何环节出错的迹象，只是预计送达日期定得太紧。
- unknown：评论只有情绪或"没收到"，看不出是哪个环节；或者评论内容自相矛盾、指向顾客自己等其他方。

判断规则：
1. 只根据评论内容判断，不要根据延迟天数推断责任方。
2. 先检查矛盾或指向其他方的情况，有就选 unknown。
3. 多个环节都有线索时，按 product_fulfillment > seller_fulfillment > logistics > delivery_promise 的顺序取第一个。
4. evidence 用一句中文写，并引用评论里的关键原话（葡萄牙语）。
5. confidence 取 high / medium / low：评论直接点名了环节为 high；只有间接线索为 medium；基本靠猜为 low。

只输出 json，不要任何其他文字。格式示例：
{"primary_cause": "logistics", "evidence": "顾客说包裹在邮局无法取件（'não consegui retirar nos Correios'）", "confidence": "high"}"""

# ---------- 新增：校验用的合法值 ----------
VALID_CAUSES = {"product_fulfillment", "seller_fulfillment", "logistics", "delivery_promise", "unknown"}
VALID_CONF = {"high", "medium", "low"}


def classify(review: str) -> tuple[dict | None, str, object]:
    """调一次模型，返回 (解析后的 dict 或 None, 原始字符串, usage)。"""
    # ③ 调用：response_format 打开 JSON 模式，保证返回的是合法 JSON 字符串
    response = client.chat.completions.create(
        model="deepseek-flash",
        max_tokens=300,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": review},
        ],
    )
    raw = response.choices[0].message.content
    if response.choices[0].finish_reason != "stop":  # length = 被截断，JSON 不完整
        return None, raw, response.usage

    # ④ 解析：模型返回的是字符串，json.loads 把它变成 Python dict
    try:
        return json.loads(raw), raw, response.usage
    except json.JSONDecodeError:
        return None, raw, response.usage


def validate(result: dict) -> list[str]:
    """⑤ 校验：返回问题列表，空列表表示通过。用 .get() 防止缺字段时报 KeyError。"""
    problems = []
    if result.get("primary_cause") not in VALID_CAUSES:
        problems.append(f"primary_cause 不合法: {result.get('primary_cause')!r}")
    if result.get("confidence") not in VALID_CONF:
        problems.append(f"confidence 不合法: {result.get('confidence')!r}")
    if not result.get("evidence"):
        problems.append("缺少 evidence")
    return problems


# CSV 只读一次，放在循环外
csv_path = Path(__file__).resolve().parent.parent / "data" / "sample_reviews.csv"
with open(csv_path, encoding="utf-8") as f:
    rows = list(csv.DictReader(f))

numbers = sys.argv[1:] or ["1"]
for n in numbers:
    row = rows[int(n) - 1]
    result, raw, usage = classify(row["comment_message"])

    print(f"\n#{n}  订单 {row['order_id'][:8]}  延迟 {row['delay_days']} 天")
    print("原文:", row["comment_message"])
    if result is None:
        print("⚠ 解析失败，原始输出:", raw)
        continue
    problems = validate(result)
    if problems:
        print("⚠ 校验不通过:", "；".join(problems))
    print(f"primary_cause: {result.get('primary_cause')}  confidence: {result.get('confidence')}")
    print("evidence:", result.get("evidence"))
    print(f"tokens: 输入 {usage.prompt_tokens} / 输出 {usage.completion_tokens}")
    
