"""第一次调用 Claude（目前 .env 里是假 key，预期结果是 AuthenticationError）。

充值后把 .env 里的 ANTHROPIC_API_KEY 换成真 key，代码不用改。
用法（在仓库根目录）：python scripts/hello_claude.py
"""

import sys

import anthropic
from dotenv import load_dotenv

sys.stdout.reconfigure(encoding="utf-8")

# ① 读 key：Anthropic() 会自动读环境变量 ANTHROPIC_API_KEY，不用手动传
load_dotenv()

# ② 建 client
client = anthropic.Anthropic()

review = "Produto não chegou até agora e ninguém responde."

try:
    # ③ 调用：system 是单独参数，不放在 messages 里
    response = client.messages.create(
        model="claude-haiku-5-5",
        max_tokens=1024,
        system="你是电商客服分析员。用一句中文说出顾客在抱怨什么。",
        messages=[{"role": "user", "content": review}],
    )
except anthropic.AuthenticationError:
    sys.exit("AuthenticationError：key 无效（用假 key 时这是预期结果，说明 SDK、.env、网络都通了）")

# ④ 取结果：content 是块的列表，可能先有 thinking 块，所以按 type 筛选，不按位置取
for block in response.content:
    if block.type == "text":
        print("回复:", block.text)
print("停止原因:", response.stop_reason)  # end_turn = 正常结束
print("输入 tokens:", response.usage.input_tokens)
print("输出 tokens:", response.usage.output_tokens)
