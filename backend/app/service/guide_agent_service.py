"""LangChain create_agent + 百炼 qwen-plus；延迟加载，关闭时不影响商城。"""
import atexit
import logging
import os
import re
import threading
import time
from pathlib import Path

from app.utils.guide_config import AI_GUIDE_SCHEMA, GuideError

logger = logging.getLogger(__name__)

_agent = None
_pool = None
_lock = threading.Lock()
_saver_kind = None


def needs_product_search(text):
    """明确选品请求先检索，详情指代与交易请求仍走原有工具选择。"""
    text = text.strip()
    if re.search(r"加购|加入购物车|结算|下单|地址|收货|支付|对比|比较|第[一二三四五六七八九十\d]+[件款个]|不要推荐|不用推荐|别推荐", text):
        return False
    return bool(re.search(r"推荐|(?:帮我|给我|替我|麻烦).{0,4}(?:选|挑|找|搜)|^(?:请)?(?:挑选|选购|找|搜索|搜一下)|换一批", text))


def checkpoint_connection_string(base, schema=AI_GUIDE_SCHEMA):
    from psycopg.conninfo import conninfo_to_dict, make_conninfo
    options = conninfo_to_dict(base).get("options", "")
    # 不回退 public：schema 缺失时应要求显式迁移，不能意外使用/重建旧表。
    return make_conninfo(base, options=(options + f" -csearch_path={schema}").strip())


def connection_string():
    from app.db.postgres import SQLALCHEMY_DATABASE_URL
    base = os.getenv("AI_GUIDE_CHECKPOINT_URL") or SQLALCHEMY_DATABASE_URL.replace("postgresql+psycopg2://", "postgresql://", 1)
    return checkpoint_connection_string(base)


def build_agent(checkpointer, model=None):
    from langchain.agents import create_agent
    from langchain_openai import ChatOpenAI
    from app.schemas.ai_guide_state import GuideContext, GuideState
    from app.service.guide_tool_service import make_tools
    from app.utils.guide_prompts import GUIDE_SYSTEM_PROMPT
    from langchain.agents.middleware import before_model, wrap_model_call
    from langchain_core.messages import trim_messages

    @wrap_model_call
    def limit_context(request, handler):
        # 从完整 user 轮次开始，避免截断 tool_call/tool_result 配对。
        messages = trim_messages(request.messages, max_tokens=12000, token_counter="approximate",
                                 strategy="last", start_on="human", allow_partial=False)
        if not messages:
            raise GuideError("本轮商品信息较多，请缩小选品范围。", "CONTEXT_LIMIT")
        overrides = {"messages": messages}
        ctx = request.runtime.context
        if ctx.calls == 0 and needs_product_search(ctx.text):
            overrides["tool_choice"] = {"type": "function", "function": {"name": "search_goods"}}
        return handler(request.override(**overrides))

    @before_model
    def enforce_deadline(state, runtime):
        if runtime.context.deadline and time.monotonic() > runtime.context.deadline:
            raise GuideError("本轮查询时间较长，请稍后继续。", "TIMEOUT", 504)
    if model is None:
        if not os.getenv("DASHSCOPE_API_KEY"):
            raise GuideError("智能导购尚未配置模型密钥，请联系商城运营方。", "NOT_CONFIGURED", 503)
        model = ChatOpenAI(model="qwen-plus", api_key=os.environ["DASHSCOPE_API_KEY"],
            base_url=os.getenv("DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
            temperature=0.2, timeout=40, max_retries=1, extra_body={"enable_thinking": False})
    return create_agent(model=model, tools=make_tools(), system_prompt=GUIDE_SYSTEM_PROMPT,
                        state_schema=GuideState, context_schema=GuideContext, checkpointer=checkpointer,
                        middleware=[enforce_deadline, limit_context])


DEFAULT_SQLITE_CHECKPOINT = Path(__file__).resolve().parents[2] / "data" / "guide_checkpoint.sqlite"


def _postgres_saver():
    """首选：Postgres 检查点（会话跨重启持久化）。

    需要 psycopg(v3) + psycopg_pool + langgraph-checkpoint-postgres 三件套；
    表由 scripts/migrate_ai_guide.py 显式迁移，这里不 setup。
    """
    from psycopg_pool import ConnectionPool
    from langgraph.checkpoint.postgres import PostgresSaver

    global _pool
    _pool = ConnectionPool(connection_string(), min_size=0, max_size=4,
        kwargs={"autocommit": True, "prepare_threshold": 0}, timeout=10)
    atexit.register(_pool.close)
    return PostgresSaver(_pool)


def _sqlite_saver():
    """降级：本地 SQLite 检查点（langgraph-checkpoint-sqlite，已随 langgraph 装好）。"""
    import sqlite3
    from langgraph.checkpoint.sqlite import SqliteSaver

    path = Path(os.getenv("AI_GUIDE_CHECKPOINT_SQLITE") or DEFAULT_SQLITE_CHECKPOINT)
    path.parent.mkdir(parents=True, exist_ok=True)
    # check_same_thread=False：连接是进程级共享的，agent 在请求线程里调用。
    saver = SqliteSaver(sqlite3.connect(path, check_same_thread=False, timeout=10))
    saver.setup()
    return saver


def _memory_saver():
    """最后兜底：进程内存，重启即丢，但保证导购能用。"""
    from langgraph.checkpoint.memory import InMemorySaver
    return InMemorySaver()


def open_checkpointer():
    """按「能用就用」的顺序挑会话检查点存储。

    原实现直接 import psycopg_pool，缺包就 ModuleNotFoundError，
    被 guide_service 的 except Exception 吞成「导购服务暂时不可用」——
    装不上这三个包，整个导购一行都用不了。这里改成能力降级：
    Postgres 三件套装齐时行为完全不变，装之前也能跑起来。
    """
    global _saver_kind
    for kind, factory in (("postgres", _postgres_saver),
                          ("sqlite", _sqlite_saver),
                          ("memory", _memory_saver)):
        try:
            saver = factory()
        except Exception as exc:  # 缺包、无写权限、连不上库都往下退一级
            logger.warning("导购检查点 %s 不可用（%s: %s），尝试下一级", kind, type(exc).__name__, exc)
            continue
        _saver_kind = kind
        if kind != "postgres":
            logger.warning("导购会话检查点降级为 %s；装上 psycopg[binary] psycopg_pool "
                           "langgraph-checkpoint-postgres 后重启即自动切回 postgres", kind)
        return saver
    raise GuideError("导购会话存储不可用，请联系商城运营方。", "NOT_CONFIGURED", 503)


def get_agent():
    global _agent
    with _lock:
        if _agent is None:
            if not os.getenv("DASHSCOPE_API_KEY"):
                raise GuideError("智能导购尚未配置模型密钥。", "NOT_CONFIGURED", 503)
            _agent = build_agent(open_checkpointer())
        return _agent
