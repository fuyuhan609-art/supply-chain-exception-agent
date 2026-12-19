"""最小 agent 循环：模型自己决定调哪个工具，直到给出最终回答。

用法（在仓库根目录）：python agent/loop.py <完整 order_id>

两道保险：
- 最多调 MAX_API_CALLS 次 API，到了上限就返回说明，不会无限花钱；
- 工具出错（工具名不存在 / 参数不是合法 JSON / 执行抛异常）都变成 {"error": ...}
  传回给模型，程序不崩，模型还有机会自己补救。
"""

import json
import os
import sys

from dotenv import load_dotenv
from openai import OpenAI

from tools import TOOL_FUNCTIONS, TOOLS  # 同目录的 tools.py：对照表 + 说明书

sys.stdout.reconfigure(encoding="utf-8")

load_dotenv()
api_key = os.getenv("DEEPSEEK_API_KEY")
if api_key is None:
    sys.exit("没读到 DEEPSEEK_API_KEY：检查仓库根目录的 .env 和变量名")
client = OpenAI(api_key=api_key, base_url="https://api.deepseek.com")

# 最大 API 调用次数。正常一单 2 次（查一次工具 + 给结论），5 次留出出错重试的余量
MAX_API_CALLS = 5

# 和 classify_review.py 的区别：那时模型只看得到评论，现在能查字段，所以写的是字段规则
# （来自 notes/attribution-taxonomy.md）
SYSTEM_PROMPT = """你是巴西电商平台延迟订单的归因分析员。用户给你一个订单 ID，你判断延迟主要出在哪个环节。

先用工具查询订单事实，再判断。不要编造工具没有返回的数据。

primary_cause 只能取下面的值之一，按顺序检查，取第一个符合的：
1. seller_fulfillment（卖家环节）：seller_handover_days > 0，卖家晚于截止日才交给物流。
2. logistics（物流环节）：seller_handover_days <= 0 且 transit_days > 15。
3. delivery_promise（承诺环节）：seller_handover_days <= 0 且 transit_days <= 15，但 delay_days > 0。
4. unknown（无法判断）：查不到订单，或者判断需要的字段缺失。

你看不到顾客评论，所以不要猜测商品缺件、发错货之类的问题。

用中文回答，格式：
primary_cause: <取值>
理由：<一到两句话，引用具体的字段数字>"""


def execute_tool(call) -> dict:
    """执行一个工具调用。任何错误都变成 {"error": ...} 返回给模型，而不是让程序崩掉。"""
    name = call.function.name

    # a. 模型要了一个不存在的工具：告诉它有哪些可用，它可以自己改正
    if name not in TOOL_FUNCTIONS:
        return {"error": "unknown_tool", "name": name, "available": list(TOOL_FUNCTIONS)}

    # b. 参数不是合法 JSON（模型偶尔会生成残缺的字符串）
    try:
        args = json.loads(call.function.arguments)
    except json.JSONDecodeError as e:
        return {"error": "invalid_arguments", "detail": str(e)}

    # c. 执行时出错：参数名不对（TypeError）、数据库被占用（duckdb 的异常）等都落在这里
    try:
        return TOOL_FUNCTIONS[name](**args)
    except Exception as e:
        return {"error": "tool_failed", "detail": f"{type(e).__name__}: {e}"}


def run(order_id: str, max_api_calls: int = MAX_API_CALLS) -> str:
    """对一个订单跑完整个循环，返回模型的最终回答；到了上限返回一条说明。"""
    # messages 就是 agent 的全部「记忆」：API 本身不记事，每次都要把完整历史发过去
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"订单 {order_id} 延迟了，请判断主要责任环节。"},
    ]
    api_calls = tool_calls = total_tokens = 0

    # 数的是 API 调用次数（花钱的是它），条件不满足就跳出循环，走到最下面的 return
    while api_calls < max_api_calls:
        # ① 调模型：每次都带上完整的 messages 和工具说明书
        response = client.chat.completions.create(
            model="deepseek-flash",
            max_tokens=1000,
            messages=messages,
            tools=TOOLS,
            extra_body={"thinking": {"type": "disabled"}},  # 关掉思考，否则要回传 reasoning_content
        )
        choice = response.choices[0]
        msg = choice.message
        api_calls += 1
        total_tokens += response.usage.total_tokens
        print(f"[API 第 {api_calls} 次] finish_reason={choice.finish_reason}  tokens={response.usage.total_tokens}")

        # ② 把模型这条消息原样追加进历史（SDK 对象 → dict，去掉值为 None 的字段）
        messages.append(msg.model_dump(exclude_none=True))

        # ③ 退出条件：模型不再要求调工具。正常是 stop；length 表示回答被截断
        if choice.finish_reason != "tool_calls":
            if choice.finish_reason != "stop":
                print(f"⚠ 非正常结束：{choice.finish_reason}，回答可能不完整")
            print(f"[合计] API {api_calls} 次，工具 {tool_calls} 次，tokens {total_tokens}")
            return msg.content

        # ④ 执行模型要求的每一个工具，每个调用都要回一条 role: "tool" 消息
        #    成功还是失败都要回一条，少一条 API 会报 400
        for call in msg.tool_calls:
            result = execute_tool(call)
            tool_calls += 1
            print(f"[工具] {call.function.name}({call.function.arguments})")
            print(f"       → {json.dumps(result, ensure_ascii=False)}")
            messages.append({
                "role": "tool",
                "tool_call_id": call.id,  # 和模型那次调用配对
                "content": json.dumps(result, ensure_ascii=False),  # 必须是字符串
            })
        # 回到 while 开头：带着工具结果再调一次模型

    # 走到这里说明用完了次数还没得出结论。返回说明而不是抛异常：
    # 以后批量跑 500 单，一单卡住不应该让整批都停下来
    print(f"[合计] API {api_calls} 次，工具 {tool_calls} 次，tokens {total_tokens}")
    return f"⚠ 达到上限 {max_api_calls} 次 API 调用，未得出结论"


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("用法：python agent/loop.py <完整 order_id>")
    answer = run(sys.argv[1])
    print("\n最终回答：\n" + answer)
