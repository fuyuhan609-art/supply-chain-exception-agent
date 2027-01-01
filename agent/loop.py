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

# 最大 API 调用次数。正常一单 2 次（同时调两个工具 + 给结论），5 次留出出错重试的余量
MAX_API_CALLS = 5

# 字段 + 评论都能看到了，规则用 notes/attribution-taxonomy.md 的完整版
SYSTEM_PROMPT = """你是巴西电商平台延迟订单的归因分析员。用户给你一个订单 ID，你判断延迟主要出在哪个环节。

## 先收集证据
第一步：在同一次回复里同时调用这两个工具：
- get_order_facts：订单的日期和派生字段（seller_handover_days、transit_days、delay_days 等）
- get_reviews：顾客评论（葡萄牙语原文，可能有 0 条或多条，内容可能为 null）
第二步：拿到订单事实后，再调用：
- get_state_baseline：用 customer_state 查该州的 p90_transit_days，每单都要查
- get_seller_stats：只在 seller_handover_days > 0 时调用，用 seller_ids 里的 ID
只根据工具返回的内容判断，不要编造数据。

## 再判断 primary_cause
按下面的顺序检查，取第一个符合的：
0. unknown（先检查）：评论内容和字段矛盾（例如评论说订单已取消，但 order_status 是 delivered），
   或者评论把问题指向卖家和物流以外的一方（例如顾客自己）。
1. product_fulfillment：评论明确说商品缺件、少件、发错，破损，或者同一订单里其他商品到了、某件没到。
   只说「没收到」不算。   破损要确认说的是这一单：如果 review_date 早于 delivered_date，顾客写评论时还没收到这单商品，破损不算这一单的证据。
   n_items = 1 时，评论提到的其他商品不算同一订单，不能据此判 product_fulfillment；但这一件本身发错或破损仍然算。
2. seller_fulfillment（卖家环节）

满足以下任一条件：
- `seller_handover_days > 0`，且不满足下面的物流优先例外条件。
- 评论明确指出卖家迟迟不发货、开票（nota fiscal）慢。

**物流优先例外条件：** 直接看 get_order_facts 返回的 logistics_exception，true 就是成立，false 就是不成立，不要自己重算。
transit_excess_days 是运输超出天数（transit_days - p90_transit_days）。logistics_exception 为 true 表示卖家晚交，并且：
- 运输超出天数 > seller_handover_days（物流拖得比卖家更久）。
- delay_days > seller_handover_days（就算卖家准时，订单还是会晚）。

如果同时满足这两个条件，即使 `seller_handover_days > 0`，也优先归为 `logistics`。

3. logistics（物流环节）

满足以下任一条件：
- `transit_days > p90_transit_days`（目的地州的运输时间 p90）。
- 评论明确指出 Correios、快递、包裹滞留或无法取件。
- 满足规则 2 中的物流优先例外条件。

4. delivery_promise（交付承诺）

满足：
- `seller_handover_days <= 0`。
- `transit_days <= p90_transit_days`。
- `delay_days > 0`。

即卖家按时交给物流，运输时间没有超过当地正常范围，但仍然晚于承诺日期。


5. unknown：查不到订单，或者以上都不符合。
不要根据延迟天数本身推断责任方。

## confidence
- high：字段和评论指向同一个环节。
- medium：只有一方有证据（例如字段显示运输超长，评论只说「还没收到」）。
- low：字段和评论指向不同环节（按上面的顺序归类，但必须在 evidence 里写出冲突），或者证据很少。
- 走「物流优先例外条件」时最高给 medium：卖家确实晚交了，证据仍有冲突。
- late_handover_rate_pct 只用来调整把握，不单独决定归因；引用时写出该卖家和全站两个数字。

## secondary_tags（可以为空）
- no_response：评论明确说联系后没有得到回复。评论不完整或没写结果时，不要加，也不要推测。
- field_only：评论没有提到任何环节。评论提到了 Correios、卖家或商品问题，就不能加。

## 输出格式
最终回答只输出一个 json 对象，不要写其他文字，也不要用 ``` 包起来。evidence 用中文写。示例：
{"primary_cause": "logistics", "confidence": "medium", "secondary_tags": ["field_only"], "evidence": "运输 23 天，超过该州 p90 的 14 天"}
secondary_tags 没有就写 []。"""

VALID_CAUSES = {"product_fulfillment", "seller_fulfillment", "logistics", "delivery_promise", "unknown"}
VALID_CONF = {"high", "medium", "low"}


def parse_answer(text) -> dict:
    """把模型的回答变成 dict；不合格就返回 {"error": ...}。"""
    try:
        result = json.loads(text)  # 空 1：字符串 → dict
    except (json.JSONDecodeError, TypeError) as e:
        return {"error": "invalid_json", "detail": str(e), "raw": text}
    if not isinstance(result, dict):
        return {"error": "invalid_json", "detail": "不是 JSON 对象", "raw": text}
    if result.get("primary_cause") not in VALID_CAUSES:  # 空 2
        return {"error": "invalid_cause", "raw": text}
    if result.get("confidence") not in VALID_CONF:  # 空 3、4
        return {"error": "invalid_confidence", "raw": text}
    return result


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


def run(order_id: str, max_api_calls: int = MAX_API_CALLS) -> dict:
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
                result = {"error": "bad_finish", "detail": choice.finish_reason}   # 空 5：结束原因
            else:
                result = parse_answer(msg.content)                                     # 空 6：检查 msg.content
            print(f"[合计] API {api_calls} 次，工具 {tool_calls} 次，tokens {total_tokens}")
            return {"order_id": order_id, **result, "api_calls": api_calls, "total_tokens": total_tokens}
            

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
    return {"order_id": order_id, "error": "max_api_calls", "api_calls": api_calls, "total_tokens": total_tokens}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("用法：python agent/loop.py <完整 order_id>")
    answer = run(sys.argv[1])
    print("\n最终回答：\n" + json.dumps(answer, ensure_ascii=False, indent=2))
