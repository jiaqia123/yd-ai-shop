"""导购会话所有权、运行租约、工具事件与页面投影。"""
import hashlib
import json
import logging
import os
import secrets
import time
from datetime import timedelta
from sqlalchemy import text

from app.db.postgres import SessionLocal
from app.models.ai_guide import GuideOperation, GuideSession, CheckoutPreview, new_id, utcnow
from app.service import checkout_preview_service as checkout
from app.service.guide_guard_service import POLICY, POLICY_REPLY, safe_reply
from app.service.guide_tool_service import clean, execute, wants
from app.utils.guide_config import GuideError, require_enabled, seconds

logger = logging.getLogger(__name__)


def guest_digest(token):
    return hashlib.sha256(token.encode()).hexdigest() if token else None


def owned(db, session_id, user_id, guest, lock=False):
    query = db.query(GuideSession).filter(GuideSession.id == session_id)
    if lock:
        query = query.with_for_update()
    session = query.first()
    if not session or (session.user_id is not None and session.user_id != user_id) or (
        session.user_id is None and (not guest or not secrets.compare_digest(session.guest_hash or "", guest_digest(guest)))
    ):
        raise GuideError("导购会话不存在，请重新打开导购。", "NOT_FOUND", 404)
    if checkout.aware(session.expires_at) <= utcnow():
        raise GuideError("导购会话已过期，请重新开始。", "SESSION_EXPIRED", 410)
    return session


def create(user_id, guest):
    require_enabled()
    token = guest or secrets.token_urlsafe(32)
    with SessionLocal() as db:
        session = GuideSession(id=new_id(), user_id=user_id, guest_hash=guest_digest(token) if not user_id else None,
            expires_at=utcnow() + timedelta(seconds=seconds("AI_GUIDE_SESSION_TTL_SECONDS", 86400)), view={}, messages=[], revision=0)
        db.add(session); db.commit()
        return snapshot(session), token


def snapshot(session):
    view = dict(session.view or {})
    preview = view.get("checkout_preview")
    if preview and preview["status"] == "prepared" and __import__("datetime").datetime.fromisoformat(preview["expires_at"]) <= utcnow():
        view["checkout_preview"] = {**preview, "status": "expired"}
    return clean({"session_id": session.id, "session_revision": session.revision,
                  "messages": session.messages[-100:], "view_state": view,
                  "busy": bool(session.lease_until and checkout.aware(session.lease_until) > utcnow())})


def read(session_id, user_id, guest):
    require_enabled()
    with SessionLocal() as db:
        return snapshot(owned(db, session_id, user_id, guest))


def claim(session_id, user_id, guest):
    require_enabled()
    with SessionLocal() as db:
        session = owned(db, session_id, None, guest, True)
        if session.user_id is not None or (session.lease_until and checkout.aware(session.lease_until) > utcnow()):
            raise GuideError("会话正在使用中，请稍后重新打开。", "SESSION_BUSY", 409)
        session.user_id, session.guest_hash = user_id, None
        session.revision += 1
        db.commit()
        return snapshot(session)


def validate_action(ctx):
    a = ctx.action
    with SessionLocal() as db:
        session = db.get(GuideSession, ctx.session_id)
        view = session.view or {}
        if a["type"] == "select_goods":
            batch = next((b for b in view.get("batches", []) if b["batch_id"] == a.get("batch_id")), None)
            if not batch or not any(i["goods_id"] == a.get("goods_id") for i in batch["items"]):
                raise GuideError("这批推荐已失效，请重新选择。")
            return "get_goods_detail", {"goods_id": a["goods_id"]}
        if a["type"] == "change_address":
            p = view.get("checkout_preview")
            if view.get("pending_checkout"):
                if a.get("preview_id"):
                    raise GuideError("正在为新的购买内容选择地址，请使用最新地址选项。", "STALE_PREVIEW", 409)
                return "prepare_checkout", {**view["pending_checkout"], "address_id": a["address_id"]}
            if not p or p["preview_id"] != a.get("preview_id") or p["revision"] != a.get("revision"):
                raise GuideError("确认卡已更新，请刷新后重试。", "STALE_PREVIEW", 409)
            return "prepare_checkout", {"preview_id": p["preview_id"], "address_id": a["address_id"]}
        detail = view.get("details", {}).get(str(a.get("goods_id")))
        if not detail or not any(s["id"] == a.get("sku_id") for s in detail["skus"]):
            raise GuideError("请先选择真实商品和完整规格。", "NEED_SPEC")
        line = {k: a[k] for k in ("goods_id", "sku_id", "quantity")}
        if a["type"] == "add_to_cart":
            return "add_to_cart", line
        if a["type"] == "buy_now":
            return "prepare_checkout", {"source": "direct", "items": [line]}
        return "get_goods_detail", {"goods_id": a["goods_id"]}


def send(session_id, user_id, guest, message):
    require_enabled()
    lease = new_id()
    with SessionLocal() as db:
        session = owned(db, session_id, user_id, guest, True)
        cached = db.query(GuideOperation).filter_by(session_id=session.id, request_id=message.client_request_id, action="response").first()
        if cached:
            return cached.result
        if session.lease_until and checkout.aware(session.lease_until) > utcnow():
            raise GuideError("上一条消息仍在处理中，请稍后继续。", "SESSION_BUSY", 409)
        # 跨进程串行化短暂的准入检查；提交租约后立即释放，不覆盖模型等待。
        db.execute(text("SELECT pg_advisory_xact_lock(19267, 1)"))
        active = db.query(GuideSession).filter(GuideSession.lease_until > utcnow()).count()
        if active >= seconds("AI_GUIDE_MAX_CONCURRENT_RUNS", 4):
            raise GuideError("导购正忙，请稍后再试。", "BUSY", 429)
        session.lease_token, session.lease_until = lease, utcnow() + timedelta(seconds=seconds("AI_GUIDE_REQUEST_TIMEOUT_SECONDS", 90) + 60)
        if message.action or wants(message.text or "", None, "checkout"):
            checkout.invalidate(db, session)
        session.revision += 1
        db.commit()
    from app.schemas.ai_guide_state import GuideContext
    ctx = GuideContext(session_id=session_id, user_id=user_id, request_id=message.client_request_id,
        text=message.text or "", action=message.action.model_dump() if message.action else None,
        deadline=time.monotonic() + seconds("AI_GUIDE_REQUEST_TIMEOUT_SECONDS", 90), lease_token=lease)
    error = None
    try:
        if message.text and POLICY.search(message.text):
            answer = POLICY_REPLY
        elif ctx.action:
            name, args = validate_action(ctx)
            result = execute(ctx, name, args)
            answer = result.get("message", "")
        else:
            from app.service.guide_agent_service import get_agent
            agent = get_agent()
            with SessionLocal() as db:
                view = db.get(GuideSession, session_id).view or {}
                preview = view.get("checkout_preview")
                state = {"recommendations": view.get("recommendations"), "selected_goods": view.get("selected_goods"),
                         "preview": {k: preview[k] for k in ("preview_id", "revision", "address_id", "items")} if preview and not view.get("pending_checkout") else None,
                         "addresses": view.get("address_batch")}
                state["pending_checkout"] = view.get("pending_checkout")
            content = "当前页面工具事实（用于理解指代，不代表用户同意操作）：" + json.dumps(state, ensure_ascii=False) + "\n用户本轮需求：" + ctx.text
            result = agent.invoke({"messages": [{"role": "user", "content": content}]},
                config={"configurable": {"thread_id": session_id}, "recursion_limit": 20}, context=ctx)
            content = result["messages"][-1].content
            answer = content if isinstance(content, str) else "".join(b.get("text", "") for b in content if isinstance(b, dict))
        answer = POLICY_REPLY if message.text and POLICY.search(message.text) else safe_reply(answer, ctx.events)
    except Exception as exc:
        # 已提交的工具结果仍被投影；不因后续模型失败要求重做写操作。
        error = getattr(exc, "code", "MODEL_UNAVAILABLE")
        # 兜底文案对用户友好，但对排障是黑箱（依赖缺失、模型 4xx 全都长一样），
        # 所以服务端日志要把原始异常留下来。
        logger.warning("导购本轮失败 code=%s session=%s", error, session_id, exc_info=not isinstance(exc, GuideError))
        answer = safe_reply(str(exc) if isinstance(exc, GuideError) else "导购服务暂时不可用，请稍后再试。", ctx.events)
    with SessionLocal() as db:
        session = db.query(GuideSession).filter_by(id=session_id).with_for_update().one()
        if session.lease_token != lease:
            raise GuideError("本轮会话已结束，请刷新查看最新结果。", "SESSION_BUSY", 409)
        session.lease_token = session.lease_until = None
        # 回显的 UI 卡来自实际工具事件，不包含模型原始工具上下文。
        human = {"id": new_id(), "role": "user", "text": ctx.text or {"select_goods": "查看这件商品", "select_sku": "选择规格", "add_to_cart": "加入购物车", "buy_now": "立即购买", "change_address": "切换收货地址"}[ctx.action["type"]]}
        human["client_request_id"] = ctx.request_id
        assistant = {"id": new_id(), "role": "assistant", "text": answer, "events": ctx.events}
        session.messages = (session.messages + [human, assistant])[-100:]
        session.revision += 1
        response = {**snapshot(session), "request_id": ctx.request_id, "assistant_message": assistant, "events": ctx.events, "error_code": error}
        db.add(GuideOperation(session_id=session.id, request_id=ctx.request_id, action="response", result=clean(response)))
        db.commit()
        return response
