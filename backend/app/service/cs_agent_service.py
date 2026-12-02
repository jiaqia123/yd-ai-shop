"""客服多智能体：一个路由 + 八个专职节点。

    route（LLM 分类，无工具循环）
      ├─ policy      政策问答助手    固定检索 + 单次 LLM
      ├─ order       订单查询助手    固定查询 + 单次 LLM
      ├─ goods_faq   商品问答智能体  ReAct：自己决定查什么、查几次
      ├─ account     账户服务智能体  ReAct：余额 / 资料 / 地址 / 话术
      ├─ after_sales 售后服务智能体  ReAct：订单 / 明细 / 话术
      ├─ clarify     意图澄清助手    单次 LLM，只负责追问
      ├─ chitchat    闲聊助手        单次 LLM
      └─ human       转人工          模型只写工单摘要，转人工与建单由代码执行

为什么商品/账户/售后要做成「会自己调工具」的智能体，而政策和订单不做：
    政策和订单的路径是确定的 —— 一个检索、一个查库，多给模型选择只会多几次往返；
    而「想买双鞋」要搜什么词、要不要看详情、看完要不要再搜一次，是没法预编排的，
    必须让模型自己看工具结果决定下一步。

为什么不用 checkpointer 存图状态：
    对话历史本来就在 cs_messages 里（界面也要用），图里再存一份必然对不齐；
    「连续几轮没答上来」放在 cs_sessions.miss_streak 一个整数字段上，重启不丢。
"""
import logging
import os
import threading
from typing import Literal, TypedDict

from pydantic import BaseModel

from app.service import cs_kb_service, cs_tools
from app.utils.cs_config import CsError
from app.utils.cs_prompts import (
    ACCOUNT_PROMPT,
    AFTER_SALES_PROMPT,
    CHITCHAT_PROMPT,
    CLARIFY_PROMPT,
    GOODS_PROMPT,
    ORDER_ANSWER_PROMPT,
    POLICY_ANSWER_PROMPT,
    ROUTER_PROMPT,
    TICKET_PROMPT,
)

logger = logging.getLogger(__name__)

MODEL_NAME = os.getenv("CS_MODEL", "qwen-plus")
HISTORY_LIMIT = 8          # 带进模型的最近消息条数（太多了既慢又容易跑题）
HISTORY_CHARS = 400        # 单条历史截断，防止用户贴一整篇长文把上下文撑爆
MAX_HANDOFF_STREAK = 2     # 连续几轮检索不到就主动建议转人工
AGENT_MAX_STEPS = 4        # 智能体最多调几轮工具（再多的场景该转人工了）

UNSURE_REPLY = "这个问题我这边不太确定，建议转人工确认一下，需要我帮您转吗？"
CHAT_FALLBACK = "在的，请问有什么可以帮您？"
CLARIFY_FALLBACK = "您能具体说下要办什么吗？比如查订单、退换货，还是问某个商品？"
BUSY_REPLY = "客服这边有点忙，请稍后再试。"

# intent → 节点名。八个 intent 与八个节点一一对应，不做二次解释
NODE_OF = {
    "policy": "policy",
    "order": "order",
    "product": "goods_faq",
    "account": "account",
    "after_sales": "after_sales",
    "clarify": "clarify",
    "chitchat": "chitchat",
    "human": "human",
}

# 给后台看的节点中文名（meta.agent 用），不参与决策
AGENT_LABEL = {
    "policy": "政策问答",
    "order": "订单查询",
    "goods_faq": "商品问答",
    "account": "账户服务",
    "after_sales": "售后服务",
    "clarify": "意图澄清",
    "chitchat": "闲聊",
    "human": "转人工",
}

_graph = None
_lock = threading.Lock()


class RouteDecision(BaseModel):
    intent: Literal["policy", "order", "product", "account", "after_sales",
                    "chitchat", "human", "clarify"]
    query: str


class TicketDraft(BaseModel):
    summary: str


class CsState(TypedDict, total=False):
    text: str
    history: list
    user_id: int | None
    miss_streak: int
    intent: str
    query: str
    agent: str
    citations: list
    orders: list
    facts: str
    reply: str
    tools_used: list
    ticket_summary: str
    suggest_handoff: bool
    need_handoff: bool


# ---------------------------------------------------------------- 模型

def _model(temperature: float = 0.2):
    from langchain_openai import ChatOpenAI

    if not os.getenv("DASHSCOPE_API_KEY"):
        raise CsError("客服智能体尚未配置模型密钥。", "NOT_CONFIGURED", 503)
    return ChatOpenAI(
        model=MODEL_NAME,
        api_key=os.environ["DASHSCOPE_API_KEY"],
        base_url=os.getenv("DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
        temperature=temperature,
        timeout=30,
        max_retries=1,
        extra_body={"enable_thinking": False},
    )


def _text(message) -> str:
    """取消息正文。langchain 1.x 的 content 可能是字符串，也可能是内容块数组。"""
    content = getattr(message, "content", message)
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") in (None, "text"):
                parts.append(str(block.get("text") or ""))
        return "".join(parts).strip()
    return str(content or "").strip()


def _history_messages(state: CsState) -> list:
    from langchain_core.messages import AIMessage, HumanMessage

    out = []
    for item in (state.get("history") or [])[-HISTORY_LIMIT:]:
        content = str(item.get("content") or "")[:HISTORY_CHARS]
        if not content:
            continue
        # 坐席说的话在用户视角里也是「对面说的」，统一当 AI 轮，别让模型以为是自己在自言自语
        out.append(AIMessage(content=content) if item.get("role") in ("assistant", "agent")
                   else HumanMessage(content=content))
    return out


def _complete(prompt: str, header: str, state: CsState, temperature: float = 0.3) -> str:
    """单次自由文本调用：系统提示 + 历史 + 「资料/事实 + 用户问题」。"""
    from langchain_core.messages import HumanMessage, SystemMessage

    messages = [SystemMessage(content=prompt), *_history_messages(state),
                HumanMessage(content=f"{header}\n\n用户问题：{state['text']}")]
    return _text(_model(temperature).invoke(messages))


# ---------------------------------------------------------------- 路由

def route_node(state: CsState) -> dict:
    from langchain_core.messages import HumanMessage, SystemMessage

    messages = [SystemMessage(content=ROUTER_PROMPT), *_history_messages(state),
                HumanMessage(content=state["text"])]
    try:
        decision = _model(0.0).with_structured_output(RouteDecision).invoke(messages)
        intent = decision.intent if decision.intent in NODE_OF else "clarify"
        query = (decision.query or state["text"]).strip()
    except Exception as exc:
        # 分类失败不能让整条链路挂掉：退回关键词规则，宁可少一次检索也不要 500
        logger.warning("客服意图分类失败（%s: %s），退回关键词规则", type(exc).__name__, exc)
        intent, query = _keyword_route(state["text"]), state["text"]
    return {"intent": intent, "query": query or state["text"]}


def _keyword_route(text: str) -> str:
    """兜底分类。只用来在模型抖的时候保命，正常路径走模型。"""
    if any(w in text for w in ("人工", "转人工", "真人", "投诉", "叫你们领导", "找客服")):
        return "human"
    if any(w in text for w in ("退货", "换货", "退款", "售后", "坏了", "破损", "发错",
                               "少发", "漏发", "取消订单", "催一下", "一直不发", "补发")):
        return "after_sales"
    if any(w in text for w in ("订单", "快递", "物流", "发货", "到货", "签收", "买的")):
        return "order"
    if any(w in text for w in ("余额", "收货地址", "手机号", "昵称", "头像", "密码", "登录", "注册")):
        return "account"
    if any(w in text for w in ("运费", "发票", "保修", "尺码", "包邮", "服务时间", "多久到账")):
        return "policy"
    if any(w in text for w in ("多少钱", "价格", "有货", "推荐", "材质", "哪款", "规格")):
        return "product"
    if any(w in text for w in ("你好", "您好", "在吗", "谢谢", "好的", "辛苦")):
        return "chitchat"
    return "clarify"


# ---------------------------------------------------------------- 固定流程节点

def policy_node(state: CsState) -> dict:
    """固定检索 + 一次 LLM。检索为空时不给模型发挥的机会，直接「拿不准 + 转人工」。"""
    try:
        rows = cs_kb_service.search(state.get("query") or state["text"])
    except Exception as exc:
        # Milvus 挂了也要能回话：当没检索到，走「拿不准 + 建议转人工」
        logger.warning("客服知识库检索失败（%s: %s），按未命中处理", type(exc).__name__, exc)
        rows = []

    streak = 0 if rows else int(state.get("miss_streak") or 0) + 1
    if not rows:
        return {"citations": [], "miss_streak": streak, "agent": "policy",
                "reply": UNSURE_REPLY, "suggest_handoff": True,
                "need_handoff": streak >= MAX_HANDOFF_STREAK}

    facts = "\n\n".join(f"【{r['doc']} › {r['section']}】\n{r['content']}" for r in rows)
    reply = _complete(POLICY_ANSWER_PROMPT, f"资料：\n{facts}", state)
    return {"citations": rows, "miss_streak": 0, "agent": "policy",
            "reply": reply or UNSURE_REPLY, "suggest_handoff": False}


def order_node(state: CsState) -> dict:
    """固定查询 + 一次 LLM。未登录不报错，而是给一句引导 —— 客服不能因为没登录就不说话。"""
    user_id = state.get("user_id")
    if not user_id:
        facts = "用户当前未登录，系统查不到任何订单。请提示用户在右上角登录后再问，或转人工核对。"
        return _order_answer(state, facts, [])

    from app.db.postgres import SessionLocal
    from app.models.users import User
    from app.service import order_service

    db = SessionLocal()
    try:
        user = db.get(User, user_id)
        if user is None:
            return _order_answer(state, "用户账号已不存在。", [])
        _, items = order_service.list_mine(db, user, page=1, limit=5)
    finally:
        db.close()

    if not items:
        return _order_answer(state, "该用户名下没有任何订单。", [])

    lines = []
    for order in items:
        names = "、".join(order.get("item_names") or []) or "商品"
        lines.append(
            f"- 订单 {order['order_no']}：{names}，金额 ¥{order['amount']:.2f}，"
            f"状态「{order.get('status_label') or order['status']}」"
            f"，下单时间 {str(order.get('created_at'))[:16]}"
        )
    return _order_answer(state, "该用户最近的订单如下：\n" + "\n".join(lines), items)


def _order_answer(state: CsState, facts: str, orders: list) -> dict:
    reply = _complete(ORDER_ANSWER_PROMPT, f"订单事实：\n{facts}", state)
    return {"orders": orders, "miss_streak": 0, "agent": "order",
            "reply": reply or UNSURE_REPLY, "suggest_handoff": False}


def human_node(state: CsState) -> dict:
    """转人工节点：模型只写工单摘要，真正的转人工与建单在 cs_service 里由代码执行。

    reply 留空 —— 用户看到的那句「已为您转接」是系统消息，不是模型编的，
    否则每家模型给的措辞都不一样，坐席和用户对不上同一句话。
    """
    from langchain_core.messages import HumanMessage, SystemMessage

    summary = ""
    try:
        draft = _model(0.0).with_structured_output(TicketDraft).invoke(
            [SystemMessage(content=TICKET_PROMPT), *_history_messages(state),
             HumanMessage(content=state["text"])])
        summary = (draft.summary or "").strip()[:400]
    except Exception as exc:
        # 摘要写不出来不影响转人工本身，代码侧有兜底摘要
        logger.warning("客服工单摘要生成失败（%s: %s），用规则摘要兜底", type(exc).__name__, exc)

    return {"reply": "", "agent": "human", "need_handoff": True,
            "suggest_handoff": False, "ticket_summary": summary}


def clarify_node(state: CsState) -> dict:
    try:
        reply = _complete(CLARIFY_PROMPT, "（用户这句话信息不足）", state, temperature=0.4)
    except Exception as exc:
        logger.warning("客服澄清追问失败（%s: %s）", type(exc).__name__, exc)
        reply = CLARIFY_FALLBACK
    return {"reply": reply or CLARIFY_FALLBACK, "agent": "clarify", "suggest_handoff": False}


def chitchat_node(state: CsState) -> dict:
    """寒暄、感谢、无关话题。这类话不检索、也不套「拿不准」模板。"""
    try:
        reply = _complete(CHITCHAT_PROMPT, "（这句话不需要查资料）", state, temperature=0.5)
    except Exception as exc:
        logger.warning("客服寒暄回复失败（%s: %s）", type(exc).__name__, exc)
        reply = CHAT_FALLBACK
    return {"reply": reply or CHAT_FALLBACK, "agent": "chitchat", "suggest_handoff": False}


# ---------------------------------------------------------------- 会调工具的智能体

def _run_agent(state: CsState, prompt: str, tools: list) -> tuple[str, list]:
    """跑一个 ReAct 智能体，返回 (最终回复, 用过的工具名)。"""
    from langchain_core.messages import HumanMessage
    from langgraph.prebuilt import create_react_agent

    agent = create_react_agent(_model(0.2), tools, prompt=prompt)
    result = agent.invoke(
        {"messages": [*_history_messages(state), HumanMessage(content=state["text"])]},
        # 每一步 = 模型一次 + 工具一次；给 4 轮工具的余量，超了就停（再多该转人工）
        config={"recursion_limit": AGENT_MAX_STEPS * 2 + 2},
    )
    messages = result.get("messages") or []

    used = [call.get("name") for message in messages
            for call in (getattr(message, "tool_calls", None) or []) if call.get("name")]

    reply = ""
    for message in reversed(messages):
        # 最后一条「不带工具调用」的 AI 消息才是给用户看的答案
        if getattr(message, "type", "") == "ai" and not getattr(message, "tool_calls", None):
            reply = _text(message)
            if reply:
                break
    return reply, used


def _agent_node(state: CsState, name: str, prompt: str, tools: list,
                retry_hint: str = "") -> dict:
    try:
        reply, used = _run_agent(state, prompt, tools)
        # 兜底：这三个节点答的每一句都该有工具结果作依据。模型偶尔会跳过工具直接凭常识说
        # （售后尤其危险：它会把「七天无理由」当成事实讲出来），所以一次没调就带着
        # 明确提示重跑一次；仍然不调就照发，但不再重试 —— 死循环比答得不完美更糟。
        if not used and retry_hint and state.get("user_id"):
            logger.info("客服智能体 %s 未调用工具，带提示重跑一次", name)
            reply, used = _run_agent({**state, "text": f"{state['text']}\n\n{retry_hint}"},
                                     prompt, tools)
    except Exception as exc:
        # 工具/模型任一环节出问题都不要把异常甩给用户 —— 客服场景优先「还能说话」
        logger.warning("客服智能体 %s 执行失败（%s: %s）", name, type(exc).__name__, exc,
                       exc_info=True)
        return {"reply": BUSY_REPLY, "agent": name, "tools_used": [],
                "suggest_handoff": True}

    if not reply:
        return {"reply": UNSURE_REPLY, "agent": name, "tools_used": used,
                "suggest_handoff": True}
    return {"reply": reply, "agent": name, "tools_used": used, "suggest_handoff": False}


def goods_node(state: CsState) -> dict:
    tools = [*cs_tools.build_goods_tools(state.get("user_id")), cs_tools.search_faq]
    return _agent_node(state, "goods_faq", GOODS_PROMPT, tools,
                       retry_hint="（回答前先调用 search_goods 或 goods_detail 拿到真实商品信息，不要凭印象说。）")


def account_node(state: CsState) -> dict:
    tools = [*cs_tools.build_account_tools(state.get("user_id")), cs_tools.search_faq]
    return _agent_node(state, "account", ACCOUNT_PROMPT, tools,
                       retry_hint="（回答前先调用 my_profile 或 my_addresses 取真实数据，不要凭印象说。）")


def after_sales_node(state: CsState) -> dict:
    tools = [*cs_tools.build_after_sales_tools(state.get("user_id")), cs_tools.search_faq]
    return _agent_node(state, "after_sales", AFTER_SALES_PROMPT, tools,
                       retry_hint="（回答前必须先调用 my_orders 或 order_detail 核对这笔订单，政策要查 search_faq，不许凭常识回答。）")


# ---------------------------------------------------------------- 图

def _branch(state: CsState) -> str:
    return NODE_OF.get(state.get("intent", ""), "clarify")


def build_graph():
    from langgraph.graph import END, StateGraph

    graph = StateGraph(CsState)
    graph.add_node("route", route_node)
    graph.add_node("policy", policy_node)
    graph.add_node("order", order_node)
    graph.add_node("goods_faq", goods_node)
    graph.add_node("account", account_node)
    graph.add_node("after_sales", after_sales_node)
    graph.add_node("clarify", clarify_node)
    graph.add_node("chitchat", chitchat_node)
    graph.add_node("human", human_node)

    graph.set_entry_point("route")
    graph.add_conditional_edges("route", _branch, {name: name for name in NODE_OF.values()})
    for name in NODE_OF.values():
        graph.add_edge(name, END)
    return graph.compile()


def get_graph():
    global _graph
    with _lock:
        if _graph is None:
            _graph = build_graph()
        return _graph


def respond(text: str, history: list | None = None, user_id: int | None = None,
            miss_streak: int = 0) -> dict:
    """跑一轮客服。

    返回 {reply, intent, agent, agent_label, citations, orders, tools_used,
          ticket_summary, need_handoff, suggest_handoff, miss_streak}。
    """
    text = (text or "").strip()
    if not text:
        raise CsError("请输入您的问题。", "EMPTY_MESSAGE")

    state: CsState = {"text": text, "history": history or [], "user_id": user_id,
                      "miss_streak": miss_streak}
    try:
        result = get_graph().invoke(state)
    except CsError:
        raise
    except Exception as exc:
        logger.warning("客服图执行失败（%s: %s）", type(exc).__name__, exc, exc_info=True)
        raise CsError("客服这边有点忙，请稍后再试。", "MODEL_UNAVAILABLE", 503) from exc

    agent = result.get("agent") or result.get("intent") or ""
    return {
        "reply": result.get("reply") or "",
        "intent": result.get("intent", "clarify"),
        "agent": agent,
        "agent_label": AGENT_LABEL.get(agent, agent),
        "citations": result.get("citations") or [],
        "orders": result.get("orders") or [],
        "tools_used": result.get("tools_used") or [],
        "ticket_summary": result.get("ticket_summary") or "",
        "need_handoff": bool(result.get("need_handoff")),
        "suggest_handoff": bool(result.get("suggest_handoff")),
        "miss_streak": int(result.get("miss_streak") or 0),
    }
