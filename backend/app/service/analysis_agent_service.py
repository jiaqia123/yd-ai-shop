"""经营分析中心：LangGraph Supervisor 多智能体

    supervisor（规则）
      ├─ analyst_sales   销售分析师   固定指标 + 单次 LLM
      ├─ analyst_funnel  漏斗分析师   固定指标 + 单次 LLM
      └─ analyst_goods   商品分析师   固定指标 + 单次 LLM
            ↓ 三路并行汇聚
          critic（规则）   查缺：三份齐不齐、有没有标 error、关键字段空不空
            ├─ retry（规则）  只重派失败角色，最多一次，回 supervisor
            └─ reporter      综合报告（单次 LLM）

和客服多智能体的本质区别（别照抄那边的设计）：
    客服是「一次对话走一条分支」，主管由 LLM 分类；
    这里是「一次请求走三条并行分支」，主管是**规则**，不花模型调用去决定派谁 ——
    因为要分析哪三块是产品定义好的，不是每次都要模型想一遍。
    三个分析师的自主权只在「怎么解读给你的数字」，不在「查什么」。

为什么指标必须进图前查好：
    三个分析师并行跑，如果各自开数据库会话，不仅并发压库，
    更麻烦的是三次查询落在三个时刻 —— 三个角色描述的可能不是同一份数据。
    analysis_metrics.collect() 一个会话查完，快照塞进 state，图里不再碰数据库。

为什么不用 checkpointer：
    一次分析就是个一次性的 DAG，跑完就落 biz_analysis_runs 一行。
    图状态没有"下一步继续"的需求，存了反而是第二份真相。

降级（ANALYSIS_LLM=off 或没有密钥）：
    三个 analyst 走 _rule_report()，用指标拼结论；reporter 走 _rule_markdown()。
    这样回归测试不连外网也能验证整张图、接口、前端。
"""
import json
import logging
import os
import threading
from datetime import date
from typing import Annotated, Any, TypedDict
import operator

from pydantic import BaseModel

from app.service import analysis_metrics
from app.utils.analysis_prompts import (
    FUNNEL_PROMPT,
    GOODS_PROMPT,
    REPORTER_PROMPT,
    SALES_PROMPT,
)

logger = logging.getLogger(__name__)

MODEL_NAME = os.getenv("ANALYSIS_MODEL", "qwen-plus")
ANALYSTS = ("sales", "funnel", "goods")
MAX_RETRY = 1              # 失败角色最多重跑一次，再失败就在报告里写"缺失"

NODE_OF = {
    "sales": "analyst_sales",
    "funnel": "analyst_funnel",
    "goods": "analyst_goods",
}
# 给前端/日志看的角色名
ROLE_LABEL = {
    "supervisor": "分析任务主管",
    "sales": "销售分析师",
    "funnel": "漏斗分析师",
    "goods": "商品分析师",
    "critic": "数据核验员",
    "retry": "失败重试",
    "reporter": "综合报告",
}
PROMPTS = {"sales": SALES_PROMPT, "funnel": FUNNEL_PROMPT, "goods": GOODS_PROMPT}

_graph = None
_lock = threading.Lock()


class AnalystReport(BaseModel):
    """一个角色对外的四段结论。结构固定，前端卡片和报告都好摆"""

    headline: str
    findings: list[str]
    suggestions: list[str]
    risks: list[str]


class AnalysisState(TypedDict, total=False):
    metrics: dict
    start: str
    end: str
    days: int
    note: str
    engine: str         # auto / rule，rule 时全走规则结论
    retry_targets: list[str]
    retry_count: Annotated[int, operator.add]
    sales: dict
    funnel: dict
    goods: dict
    failed_targets: list[str]
    report: str
    degraded: bool
    emit: Any          # 进度回调（service 注入），不是业务数据


# ---------------------------------------------------------------- 模型

def llm_enabled() -> bool:
    """有密钥且没被显式关掉才调模型。测试与离线环境走规则结论"""
    return os.getenv("ANALYSIS_LLM", "on").lower() not in ("off", "0", "false") \
        and bool(os.getenv("DASHSCOPE_API_KEY"))


def _use_llm(state: AnalysisState) -> bool:
    """单次运行还可以再强制关掉（engine=rule）：运营想省额度、或模型在抖时用"""
    return state.get("engine", "auto") != "rule" and llm_enabled()


def _model(temperature: float = 0.2):
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model=MODEL_NAME,
        api_key=os.environ["DASHSCOPE_API_KEY"],
        base_url=os.getenv("DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
        temperature=temperature,
        timeout=60,
        max_retries=1,
        extra_body={"enable_thinking": False},
    )


def _emit(state: AnalysisState, node: str, status: str, **extra) -> None:
    """进度回调。回调失败不能影响分析本身"""
    fn = state.get("emit")
    if not callable(fn):
        return
    try:
        fn({"node": node, "role": ROLE_LABEL.get(node, node), "status": status, **extra})
    except Exception as exc:  # noqa: BLE001
        logger.warning("经营分析进度回调失败（%s: %s）", type(exc).__name__, exc)


# ---------------------------------------------------------------- 规则结论（降级 & 兜底）

def _pct_text(value) -> str:
    return f"{value}%" if value is not None else "无上期可比"


def _m(value) -> str:
    """金额统一两位小数 + 千分位。规则结论里随手 f-string 会漏出 29387.0 这种"""
    return f"¥{float(value or 0):,.2f}"


def _delta_text(value) -> str:
    if value is None:
        return "无上期可比"
    return f"环比{'增长' if value >= 0 else '下滑'} {abs(value)}%"


def _rule_sales(metrics: dict) -> dict:
    gmv = metrics.get("gmv", 0)
    orders = metrics.get("orders", 0)
    aov = metrics.get("aov", 0)
    delta = metrics.get("gmv_delta")
    period = metrics.get("period") or {}
    days = period.get("days") or 0

    findings = []
    if delta is None:
        findings.append(f"上期无成交，本期 {_m(gmv)} 无法算环比。")
    else:
        findings.append(f"成交额较上期{'增长' if delta >= 0 else '下滑'} {abs(delta)}%"
                        f"（上期 {_m((metrics.get('prev') or {}).get('gmv', 0))}）。")

    trend = metrics.get("trend") or []
    if trend:
        peak = max(trend, key=lambda p: p.get("amount") or 0)
        findings.append(f"区间内最高单日 {peak['date']}，成交 {_m(peak['amount'])}、{peak['orders']} 单。")

    lost = metrics.get("refund_cancel") or {}
    if lost.get("orders"):
        findings.append(f"退款/取消 {lost['orders']} 单，涉及 {_m(lost.get('amount', 0))}。")
    if metrics.get("pending_pay"):
        findings.append(f"待付款 {metrics['pending_pay']} 单，尚未计入成交。")

    suggestions = []
    if metrics.get("pending_pay"):
        suggestions.append(f"对 {metrics['pending_pay']} 笔待付款订单做一次催付，看支付率是否回升。")
    if lost.get("orders") and orders and lost["orders"] * 2 >= orders:
        suggestions.append("退款/取消占比偏高，抽查最近 5 笔的退款原因，确认是否集中在某个商品或某个履约环节。")
    if delta is not None and delta < 0:
        suggestions.append("成交额环比下滑，检查主推位与热销商品是否断货。")
    if not suggestions:
        suggestions.append("保持当前节奏，下一周期重点观察客单价是否稳定。")

    risks = []
    if lost.get("orders"):
        risks.append("售后压力持续会拉低实际毛利，且占用客服与仓储工时。")
    if metrics.get("pending_pay"):
        risks.append("待付款订单占着库存，超时不处理会变成取消单。")
    if not risks:
        risks.append("样本期较短，单日波动容易被误读为趋势。")

    return {
        "headline": f"近 {days} 天成交 {_m(gmv)}、{orders} 单，客单价 {_m(aov)}，{_delta_text(delta)}",
        "findings": findings[:4],
        "suggestions": suggestions[:3],
        "risks": risks[:2],
        "_source": "rule",
    }


def _rule_funnel(metrics: dict) -> dict:
    steps = metrics.get("steps") or []
    by_key = {s["key"]: s for s in steps}
    max_drop = metrics.get("max_drop")
    drop_label = by_key.get(max_drop, {}).get("label", "关键环节")
    drop_rate = metrics.get("max_drop_rate", 0)

    created = by_key.get("created", {}).get("count", 0)
    if max_drop and created:
        headline = f"{drop_label}环节流失 {drop_rate}%，是当前最大漏点"
    else:
        headline = f"本期 {created} 单，各环节衔接正常"

    findings = [f"{s['label']} {s['count']} 单，相对上一段 {s['step_rate']}%（累计 {s['overall_rate']}%）。"
                for s in steps[1:]]
    if metrics.get("refund_cancel"):
        findings.append(f"退款/取消 {metrics['refund_cancel']} 单，已在漏斗之外单独计。")
    findings.append("无埋点数据，本漏斗从下单开始，不含浏览与加购转化。")

    suggestions = []
    if max_drop == "paid":
        suggestions.append("对待付款订单发一次支付提醒，并检查支付方式是否只有余额可选。")
    elif max_drop == "valid":
        suggestions.append("成交段掉单，优先核对库存与地址校验，避免下单即失败。")
    elif max_drop == "completed":
        suggestions.append("完成段掉单集中在履约时效，跟进待收货订单的发货与签收。")
    if not suggestions:
        suggestions.append("漏斗无明显瓶颈，维持现状并扩大样本期再观察。")
    suggestions.append("把加购/收藏作为意向指标单独跟踪，不要塞进本漏斗算转化率。")

    risks = ["漏斗只看订单链路，无法解释「为什么没人下单」，流量侧问题需另建埋点。"]
    return {
        "headline": headline,
        "findings": findings[:4],
        "suggestions": suggestions[:3],
        "risks": risks,
        "_source": "rule",
    }


def _rule_goods(metrics: dict) -> dict:
    top = metrics.get("top") or []
    split = metrics.get("category_split") or []
    low = metrics.get("low_stock") or {}
    stale = metrics.get("stale") or []
    on_sale = metrics.get("on_sale", 0)

    if top:
        headline = f"在售 {on_sale} 款，销量第一是「{top[0]['name']}」（{top[0]['quantity']} 件）"
    else:
        headline = f"在售 {on_sale} 款，本期没有商品成交"

    findings = []
    if top:
        total_qty = sum(t["quantity"] for t in top) or 1
        findings.append(f"Top1 占前 {len(top)} 名销量的 {round(top[0]['quantity'] * 100 / total_qty, 1)}%。")
    if split:
        findings.append(f"销售额最高分类「{split[0]['category']}」占 {split[0]['share']}%。")
    if low.get("sku_count"):
        findings.append(f"库存告急 SKU {low['sku_count']} 个（≤{low.get('threshold')} 件）；"
                        f"整款库存都低于该阈值的商品 {len(low.get('goods') or [])} 款。")
    if stale:
        findings.append(f"有 {len(stale)} 款在售商品本期零销量，库存最高的是「{stale[0]['name']}」（{stale[0]['stock']} 件）。")

    suggestions = []
    if low.get("goods"):
        suggestions.append(f"优先补货「{low['goods'][0]['name']}」，当前仅剩 {low['goods'][0]['stock']} 件。")
    if stale:
        suggestions.append(f"对零销量商品做清库存或换主推，先试「{stale[0]['name']}」。")
    if split:
        suggestions.append(f"主推资源向「{split[0]['category']}」倾斜，验证是否会挤压其他分类。")
    if not suggestions:
        suggestions.append("商品结构无明显异常，继续按现有节奏上新。")

    risks = []
    if low.get("sku_count"):
        risks.append("断货会直接损失成交，且恢复后流量权重需要时间回升。")
    if len(stale) > 5:
        risks.append("滞销占用库存与资金，越晚处理折价越深。")
    if not risks:
        risks.append("样本期内销量集中在少数商品，头部一旦缺货整体波动会放大。")

    return {
        "headline": headline,
        "findings": findings[:4],
        "suggestions": suggestions[:3],
        "risks": risks[:2],
        "_source": "rule",
    }


def _rule_report(key: str, metrics: dict) -> dict:
    return {"sales": _rule_sales, "funnel": _rule_funnel, "goods": _rule_goods}[key](metrics)


# ---------------------------------------------------------------- 节点

def supervisor_node(state: AnalysisState) -> dict:
    """规则派发。首次派三路，重试只派 failed_targets（由 retry 节点写入）"""
    targets = [t for t in (state.get("retry_targets") or ANALYSTS) if t in ANALYSTS]
    if not targets:
        targets = list(ANALYSTS)
    _emit(state, "supervisor", "done", targets=targets,
          note="重试失败角色" if state.get("retry_count") else "派发三路分析")
    return {"retry_targets": targets}


def _dispatch(state: AnalysisState) -> list:
    """返回 list 才会并行 fan-out；返回字符串就退化成串行"""
    targets = state.get("retry_targets") or list(ANALYSTS)
    nodes = [NODE_OF[t] for t in targets if t in ANALYSTS]
    return nodes or ["reporter"]


def _analyst_node(state: AnalysisState, key: str) -> dict:
    node = NODE_OF[key]
    metrics = (state.get("metrics") or {}).get(key) or {}
    _emit(state, node, "running")

    try:
        report = _compose_report(state, key, metrics)
    except Exception as exc:  # noqa: BLE001
        # 单个角色自己炸了（字段缺失、结构化解析异常）不能让整张图崩 ——
        # 另外两个角色的结论还有价值。标 error 交给核验员，由它决定要不要重试。
        logger.warning("经营分析角色 %s 执行失败（%s: %s）", key, type(exc).__name__, exc,
                       exc_info=True)
        report = {"error": f"{type(exc).__name__}: {exc}"[:300], "headline": "",
                  "findings": [], "suggestions": [], "risks": []}
        _emit(state, node, "error", error=report["error"])
        return {key: report}

    # 结构化输出偶尔给出空数组，这里补一句兜底，免得 critic 判失败后白重试
    if not report.get("findings"):
        report["findings"] = ["本期该维度无可分析的变化。"]
    if not (report.get("headline") or "").strip():
        report["headline"] = "本期数据不足以形成结论。"

    _emit(state, node, "done", headline=report["headline"])
    return {key: report}


def _compose_report(state: AnalysisState, key: str, metrics: dict) -> dict:
    """有模型就用模型解读，没有就规则拼结论。模型挂了降级而不是标失败 ——
    重试打的是同一个不可用的模型，只会白等一轮。"""
    if not _use_llm(state):
        return _rule_report(key, metrics)

    from langchain_core.messages import HumanMessage, SystemMessage

    payload = json.dumps(metrics, ensure_ascii=False)
    human = (f"分析区间：{state.get('start')} ~ {state.get('end')}\n"
             f"口径说明：成交只算待发货/待收货/已完成。\n\n"
             f"指标数据（JSON，只许用这些数字）：\n{payload}")
    try:
        result = _model(0.2).with_structured_output(AnalystReport).invoke(
            [SystemMessage(content=PROMPTS[key]), HumanMessage(content=human)])
        report = result.model_dump()
        report["_source"] = "llm"
        return report
    except Exception as exc:  # noqa: BLE001
        logger.warning("经营分析角色 %s 调用模型失败（%s: %s），降级规则结论",
                       key, type(exc).__name__, exc)
        report = _rule_report(key, metrics)
        report["degraded"] = True
        return report


def sales_node(state: AnalysisState) -> dict:
    return _analyst_node(state, "sales")


def funnel_node(state: AnalysisState) -> dict:
    return _analyst_node(state, "funnel")


def goods_node(state: AnalysisState) -> dict:
    return _analyst_node(state, "goods")


def critic_node(state: AnalysisState) -> dict:
    """规则核验：只要"齐不齐 + 有没有标 error"，不评价结论好坏

    为什么不让模型当核验员：核验的标准必须是可复现的。
    模型判"这份分析不够深入"没有边界，重试也无从改起；
    而"缺 headline"是可以修的具体缺陷。
    """
    failed = []
    for key in ANALYSTS:
        report = state.get(key) or {}
        if not report or report.get("error"):
            failed.append(key)
        elif not (report.get("headline") or "").strip() or not report.get("findings"):
            failed.append(key)
    _emit(state, "critic", "done", failed=failed)
    return {"failed_targets": failed}


def _after_critic(state: AnalysisState) -> str:
    failed = state.get("failed_targets") or []
    if failed and int(state.get("retry_count") or 0) < MAX_RETRY:
        return "retry"
    return "reporter"


def retry_node(state: AnalysisState) -> dict:
    """只把失败角色标回去，不自己决定怎么修 —— 修复靠重新跑那个角色的节点"""
    failed = state.get("failed_targets") or []
    _emit(state, "retry", "done", targets=failed)
    # retry_count 用 operator.add 累加，这里给 1 就是"已经用掉一次机会"
    return {"retry_targets": failed, "retry_count": 1}


def _report_materials(state: AnalysisState) -> str:
    metrics = state.get("metrics") or {}
    parts = [f"分析区间：{state.get('start')} ~ {state.get('end')}（{state.get('days')} 天）"]
    if state.get("note"):
        parts.append(f"运营备注：{state['note']}")
    parts.append("\n【指标快照】\n" + json.dumps({
        "sales": {k: v for k, v in (metrics.get("sales") or {}).items() if k != "trend"},
        "funnel": metrics.get("funnel"),
        "goods": metrics.get("goods"),
    }, ensure_ascii=False))
    for key in ANALYSTS:
        report = state.get(key) or {}
        if report.get("error"):
            parts.append(f"\n【{ROLE_LABEL[key]}】数据缺失：{report['error']}")
            continue
        parts.append(f"\n【{ROLE_LABEL[key]}】\n" + json.dumps(
            {k: v for k, v in report.items() if not k.startswith("_")}, ensure_ascii=False))
    return "\n".join(parts)


def _rule_markdown(state: AnalysisState) -> str:
    """规则版报告：没有模型时也能出一份结构完整的 Markdown"""
    metrics = state.get("metrics") or {}
    sales = metrics.get("sales") or {}
    funnel = metrics.get("funnel") or {}
    goods = metrics.get("goods") or {}

    lines = ["## 一句话结论", ""]
    top_find = (state.get("sales") or {}).get("headline") or "本期数据不足"
    lines += [f"{top_find}。", ""]

    lines += ["## 关键指标", "", "| 指标 | 本期 | 对比 | 说明 |", "| --- | --- | --- | --- |"]
    prev = sales.get("prev") or {}
    lines.append(f"| 成交额 | {_m(sales.get('gmv', 0))} | 上期 {_m(prev.get('gmv', 0))} | {_delta_text(sales.get('gmv_delta'))} |")
    lines.append(f"| 订单数 | {sales.get('orders', 0)} | 上期 {prev.get('orders', 0)} | 客单价 {_m(sales.get('aov', 0))} |")
    paid = next((s for s in funnel.get("steps") or [] if s["key"] == "paid"), {})
    created = next((s for s in funnel.get("steps") or [] if s["key"] == "created"), {})
    lines.append(f"| 支付单量 | {paid.get('count', 0)} | 下单 {created.get('count', 0)} | 支付率 {paid.get('step_rate', 0)}% |")
    lines.append(f"| 库存告急 SKU | {(goods.get('low_stock') or {}).get('sku_count', 0)} | - | 阈值 ≤{(goods.get('low_stock') or {}).get('threshold')} |")
    lines.append("")

    lines += ["## 主要发现", ""]
    for key in ANALYSTS:
        report = state.get(key) or {}
        lines.append(f"**{ROLE_LABEL[key]}**")
        if report.get("error"):
            lines.append(f"- 该部分数据缺失：{report['error']}")
        else:
            lines += [f"- {item}" for item in report.get("findings") or []]
        lines.append("")

    lines += ["## 建议动作", ""]
    idx = 1
    for key in ANALYSTS:
        for item in (state.get(key) or {}).get("suggestions") or []:
            if idx > 5:          # 超过 5 条运营不会看，规则版也要守这个上限
                break
            lines.append(f"{idx}. {item}")
            idx += 1
    if idx == 1:
        lines.append("1. 本期数据不足，先确认数据量与口径，再决定动作。")
    lines.append("")

    lines += ["## 风险提示", ""]
    for key in ANALYSTS:
        for item in (state.get(key) or {}).get("risks") or []:
            lines.append(f"- {item}")
    lines += ["", "> 口径：成交只算待发货/待收货/已完成；无埋点数据，漏斗不含浏览与曝光。"]
    return "\n".join(lines)


def reporter_node(state: AnalysisState) -> dict:
    _emit(state, "reporter", "running")
    report = ""
    if _use_llm(state):
        try:
            from langchain_core.messages import HumanMessage, SystemMessage

            report = (_model(0.3).invoke([
                SystemMessage(content=REPORTER_PROMPT),
                HumanMessage(content=_report_materials(state)),
            ]).content or "").strip()
            if isinstance(report, list):
                report = "".join(part.get("text", "") if isinstance(part, dict) else str(part)
                                 for part in report).strip()
        except Exception as exc:  # noqa: BLE001
            logger.warning("经营分析汇总失败（%s: %s），降级规则报告", type(exc).__name__, exc)
            report = ""
    if not report:
        report = _rule_markdown(state)
    _emit(state, "reporter", "done", chars=len(report))
    return {"report": report}


# ---------------------------------------------------------------- 图

def build_graph():
    from langgraph.graph import END, START, StateGraph

    graph = StateGraph(AnalysisState)
    graph.add_node("supervisor", supervisor_node)
    graph.add_node("analyst_sales", sales_node)
    graph.add_node("analyst_funnel", funnel_node)
    graph.add_node("analyst_goods", goods_node)
    graph.add_node("critic", critic_node)
    graph.add_node("retry", retry_node)
    graph.add_node("reporter", reporter_node)

    graph.add_edge(START, "supervisor")
    # 返回列表 → 同一 superstep 并行；三个节点各写自己的 key，互不覆盖
    graph.add_conditional_edges("supervisor", _dispatch,
                                list(NODE_OF.values()) + ["reporter"])
    for node in NODE_OF.values():
        graph.add_edge(node, "critic")
    graph.add_conditional_edges("critic", _after_critic, ["retry", "reporter"])
    graph.add_edge("retry", "supervisor")
    graph.add_edge("reporter", END)
    return graph.compile()


def get_graph():
    global _graph
    with _lock:
        if _graph is None:
            _graph = build_graph()
        return _graph


def run(metrics: dict, start: date, end: date, note: str = "", emit=None,
        engine: str = "auto") -> dict:
    """跑一轮经营分析。metrics 是 analysis_metrics.collect() 的结果（图里不再查库）"""
    engine = "rule" if engine == "rule" else "auto"
    state: AnalysisState = {
        "metrics": metrics,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "days": (end - start).days + 1,
        "note": (note or "").strip(),
        "engine": engine,
        "retry_count": 0,
        "emit": emit,
    }
    result = get_graph().invoke(state, config={"recursion_limit": 40})
    reports = {key: result.get(key) or {} for key in ANALYSTS}
    return {
        "report": result.get("report") or "",
        "reports": reports,
        "failed_targets": result.get("failed_targets") or [],
        "retry_count": int(result.get("retry_count") or 0),
        "degraded": engine == "rule" or not llm_enabled()
        or any(r.get("degraded") for r in reports.values()),
    }
