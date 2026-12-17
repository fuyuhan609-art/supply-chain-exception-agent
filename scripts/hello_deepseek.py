"""第一次调用 DeepSeek：读 key → 建 client → 调用 → 取文字和用量。

用法（在仓库根目录）：python scripts/hello_deepseek.py [第几条评论，默认 1]
"""

import csv
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

sys.stdout.reconfigure(encoding="utf-8")  # PowerShell 里正常显示中文/葡语

# ① 读 key：load_dotenv() 从脚本所在目录往上找 .env，把里面的变量放进环境变量
load_dotenv()
api_key = os.getenv("DEEPSEEK_API_KEY")
if api_key is None:
    sys.exit("没读到 DEEPSEEK_API_KEY：检查仓库根目录的 .env 和变量名")

# ② 建 client：DeepSeek 兼容 OpenAI 格式，所以用 OpenAI 的 SDK，只换 base_url
client = OpenAI(api_key=api_key, base_url="https://api.deepseek.com")

# 从抽样文件里取一条差评（默认第 1 条）
n = int(sys.argv[1]) if len(sys.argv) > 1 else 1
csv_path = Path(__file__).resolve().parent.parent / "data" / "sample_reviews.csv"
with open(csv_path, encoding="utf-8") as f:
    row = list(csv.DictReader(f))[n - 1]
review = row["comment_message"]

# ③ 调用：OpenAI 格式里 system 是 messages 的第一条（Claude 是单独的 system= 参数）
response = client.chat.completions.create(
    model="deepseek-flash",
    max_tokens=200,  # 一句话够用；太小会被截断，finish_reason 会变成 length
    messages=[
        {"role": "system", "content": "你是电商客服分析员。用一句中文说出顾客在抱怨什么。"},
        {"role": "user", "content": review},
    ],
)

# ④ 取结果：choices 是候选回答列表，默认只有 1 个
print(f"订单 {row['order_id'][:8]}，延迟 {row['delay_days']} 天")
print("原文:", review)
print("回复:", response.choices[0].message.content)
print("停止原因:", response.choices[0].finish_reason)  # stop = 正常结束
print("输入 tokens:", response.usage.prompt_tokens)
print("输出 tokens:", response.usage.completion_tokens)
