"""客服会话生命周期：建会话、发消息、转人工、坐席接管、结束。

规则都收在这一层，router 只收参数、套 response_model：

    · 同一身份存在未结束会话就复用，避免每刷一次页面就多一个空会话
    · `waiting` / `human` 状态下 AI 不自动回复 —— 否则排队时 AI 抢答，
      坐席接入后它还会继续插嘴
    · `closed` 不复用，用户点「新咨询」才开新会话
    · 模型或 Milvus 挂了不许把 500 甩给用户：转人工 + 固定话术，用户消息照常落库
"""
import hashlib
import logging
import secrets
from datetime import timedelta

from sqlalchemy import func, or_

from app.db.postgres import SessionLocal
from app.models.customer_service import CsMessage, CsSession, CsTicket, new_id, utcnow
from app.models.users import User
from app.service import cs_agent_service, order_service
from app.utils.cs_config import CsError, hours_text, hotline, in_service_hours, require_enabled

logger = logging.getLogger(__name__)

STATUS_AI, STATUS_WAITING, STATUS_HUMAN, STATUS_CLOSED = "ai", "waiting", "human", "closed"
STATUS_LABEL = {STATUS_AI: "智能助手", STATUS_WAITING: "等待接入", STATUS_HUMAN: "人工中", STATUS_CLOSED: "已结束"}

BUSY_REPLY = "抱歉，我这边暂时出了点问题，已为您转接人工客服。"
HISTORY_LIMIT = 12          # 送给模型的历史轮数
MAX_TEXT = 500


def guest_digest(token):
    return hashlib.sha256(token.encode()).hexdigest() if token else None


# ---------------------------------------------------------------- 归属校验

def _owned(db, session_id, user_id, guest):
    session = db.get(CsSession, session_id)
    if session is None:
        raise CsError("会话不存在，请重新打开客服。", "NOT_FOUND", 404)
    if session.user_id is not None:
        if session.user_id != user_id:
            raise CsError("会话不存在，请重新打开客服。", "NOT_FOUND", 404)
    elif not guest or not secrets.compare_digest(session.guest_hash or "", guest_digest(guest) or ""):
        raise CsError("会话不存在，请重新打开客服。", "NOT_FOUND", 404)
    return session


def _require_open(session):
    if session.status == STATUS_CLOSED:
        raise CsError("本次会话已结束，请点「新咨询」重新开始。", "SESSION_CLOSED", 409)


# ---------------------------------------------------------------- 投影

def _msg_dict(msg):
    return {"id": msg.id, "role": msg.role, "content": msg.content,
            "meta": msg.meta or {}, "created_at": msg.created_at.isoformat()}


def _messages(db, session_id, after=0):
    query = db.query(CsMessage).filter(CsMessage.session_id == session_id)
    if after:
        query = query.filter(CsMessage.id > after)
    return [_msg_dict(m) for m in query.order_by(CsMessage.id.asc()).limit(300).all()]


def _orders_brief(db, user_id):
    """进面板先给最近两单：客服场景十有八九在问订单，省一轮问答。"""
    if not user_id:
        return []
    user = db.get(User, user_id)
    if user is None:
        return []
    try:
        _, items = order_service.list_mine(db, user, page=1, limit=2)
    except Exception:  # 订单模块异常不该拖垮客服面板
        logger.warning("客服面板取订单摘要失败", exc_info=True)
        return []
    return [{"order_no": o["order_no"], "amount": o["amount"], "status": o["status"],
             "status_label": o.get("status_label") or o["status"],
             "item_names": o.get("item_names") or [],
             "created_at": str(o.get("created_at"))[:19]} for o in items]


def _service_info():
    return {"online": in_service_hours(), "hours": hours_text(), "hotline": hotline()}


def _assignee(db, session):
    if not session.assignee_id:
        return None
    admin = db.get(User, session.assignee_id)
    if admin is None:
        return None
    return {"id": admin.id, "name": admin.nickname or admin.username}


def _payload(db, session, with_messages=True):
    return {
        "session_id": session.id,
        "status": session.status,
        "status_label": STATUS_LABEL.get(session.status, session.status),
        "assignee": _assignee(db, session),
        "service": _service_info(),
        "orders": _orders_brief(db, session.user_id),
        "unread": session.unread_user,
        "messages": _messages(db, session.id) if with_messages else [],
    }


# ---------------------------------------------------------------- 前台

def open_session(user_id, guest):
    """建或复用会话。返回 (payload, 新发的游客 token 或 None)。"""
    require_enabled()
    token = guest
    if user_id is None and not token:
        token = secrets.token_urlsafe(24)

    db = SessionLocal()
    try:
        query = db.query(CsSession).filter(CsSession.status != STATUS_CLOSED)
        if user_id is not None:
            query = query.filter(CsSession.user_id == user_id)
        else:
            query = query.filter(CsSession.user_id.is_(None),
                                 CsSession.guest_hash == guest_digest(token))
        session = query.order_by(CsSession.last_msg_at.desc()).first()
        created = False
        if session is None:
            session = CsSession(id=new_id(), user_id=user_id,
                                guest_hash=guest_digest(token) if user_id is None else None,
                                status=STATUS_AI, last_msg_at=utcnow())
            db.add(session)
            db.flush()
            created = True
            # 新会话先自报一句，用户不会对着空白面板不知道能不能说话
            _add(db, session, "assistant",
                 f"您好，我是云东AI购的智能客服。退换货、运费、退款、发票、尺码都能问我；"
                 f"需要人工处理请直接说「人工」。人工坐席服务时间 {hours_text()}。",
                 {"intent": "greeting"})
        session.unread_user = 0
        db.commit()
        payload = _payload(db, session)
        return payload, (token if created else None)
    finally:
        db.close()


def read(session_id, user_id, guest):
    db = SessionLocal()
    try:
        session = _owned(db, session_id, user_id, guest)
        if session.unread_user:
            session.unread_user = 0
            db.commit()
        return _payload(db, session)
    finally:
        db.close()


def poll(session_id, user_id, guest, after=0):
    """增量拉取。2 秒一次，只回新消息，不重发全文。"""
    db = SessionLocal()
    try:
        session = _owned(db, session_id, user_id, guest)
        messages = _messages(db, session_id, after=after)
        if messages and session.unread_user:
            session.unread_user = 0
            db.commit()
        return {"session_id": session.id, "status": session.status,
                "status_label": STATUS_LABEL.get(session.status, session.status),
                "assignee": _assignee(db, session),
                "service": _service_info(),
                "messages": messages, "unread": session.unread_user}
    finally:
        db.close()


def send(session_id, user_id, guest, text):
    require_enabled()
    text = (text or "").strip()
    if not text:
        raise CsError("请输入您的问题。", "EMPTY_MESSAGE")
    if len(text) > MAX_TEXT:
        raise CsError(f"一次最多 {MAX_TEXT} 字，麻烦分几条发。", "TOO_LONG")

    db = SessionLocal()
    try:
        session = _owned(db, session_id, user_id, guest)
        _require_open(session)

        _add(db, session, "user", text)
        session.unread_admin += 1

        # 排队中/人工中：AI 闭嘴，只落库。坐席接入后能看到全部留言
        if session.status in (STATUS_WAITING, STATUS_HUMAN):
            db.commit()
            return _payload(db, session)

        history = [{"role": m["role"], "content": m["content"]}
                   for m in _messages(db, session.id)][-HISTORY_LIMIT - 1:-1]
        try:
            result = cs_agent_service.respond(text, history=history,
                                             user_id=session.user_id,
                                             miss_streak=session.miss_streak)
        except CsError as exc:
            # 模型/Milvus 挂了不把错误甩给用户：落一句固定话术并转人工
            logger.warning("客服智能体不可用（%s: %s），已转人工", exc.code, exc.message)
            _add(db, session, "assistant", BUSY_REPLY, {"intent": "fallback", "agent": "fallback"})
            _transfer(db, session, "智能助手不可用", intent="fallback")
            db.commit()
            return _payload(db, session)

        session.miss_streak = result["miss_streak"]
        # human 节点只写工单摘要，用户看到的那句「已为您转接」是转人工时发的系统消息，
        # 这里不能落一条空的 assistant 气泡
        if not result["reply"] and not result["need_handoff"]:
            # 理论上不会发生；真发生了也不能让用户对着空白等（宁可给一句能看的话）
            result["reply"] = BUSY_REPLY
        if result["reply"]:
            _add(db, session, "assistant", result["reply"],
                 {"intent": result["intent"],
                  "agent": result.get("agent") or result["intent"],
                  "agent_label": result.get("agent_label") or "",
                  "citations": result["citations"],
                  "tools_used": result.get("tools_used") or [],
                  "suggest_handoff": result["suggest_handoff"]})
        if result["need_handoff"]:
            _transfer(db, session,
                      "用户要求人工" if result["intent"] == "human" else "连续未命中话术库",
                      summary=result.get("ticket_summary"),
                      intent=result["intent"])
        db.commit()
        return _payload(db, session)
    finally:
        db.close()


def handoff(session_id, user_id, guest, reason=None):
    """主动转人工。重复调用是幂等的 —— 用户连点两下不该产生两条系统消息。"""
    require_enabled()
    db = SessionLocal()
    try:
        session = _owned(db, session_id, user_id, guest)
        _require_open(session)
        if session.status in (STATUS_WAITING, STATUS_HUMAN):
            return _payload(db, session)
        _transfer(db, session, (reason or "用户主动要求转人工")[:200])
        db.commit()
        return _payload(db, session)
    finally:
        db.close()


def close(session_id, user_id, guest, remark=None):
    db = SessionLocal()
    try:
        session = _owned(db, session_id, user_id, guest)
        if session.status == STATUS_CLOSED:
            return _payload(db, session)
        _close(db, session, remark or "用户结束会话")
        db.commit()
        return _payload(db, session)
    finally:
        db.close()


# ---------------------------------------------------------------- 后台

def queue(status=STATUS_WAITING, keyword=None, page=1, limit=20):
    db = SessionLocal()
    try:
        query = db.query(CsSession)
        if status and status != "all":
            query = query.filter(CsSession.status == status)
        else:
            query = query.filter(CsSession.status.in_([STATUS_WAITING, STATUS_HUMAN]))
        if keyword:
            like = f"%{keyword.strip()}%"
            query = query.outerjoin(User, CsSession.user_id == User.id).filter(
                or_(User.username.ilike(like), User.nickname.ilike(like)))
        total = query.count()
        # 排队按「谁先来」正序，其余按最近活跃倒序：待接入最怕的是等最久的被压在最底下
        order = CsSession.created_at.asc() if status == STATUS_WAITING else CsSession.last_msg_at.desc()
        rows = query.order_by(order).offset((page - 1) * limit).limit(limit).all()
        return total, [_queue_item(db, s) for s in rows]
    finally:
        db.close()


def _queue_item(db, session):
    # 队列里要看的是「用户说了什么」，不是系统那句「已转接人工」——
    # 坐席扫一眼列表就得判断这单值不值得优先接
    last = (db.query(CsMessage)
            .filter(CsMessage.session_id == session.id, CsMessage.role == "user")
            .order_by(CsMessage.id.desc()).first())
    user = db.get(User, session.user_id) if session.user_id else None
    now = utcnow()
    waited = int((now - session.created_at).total_seconds()) if session.status == STATUS_WAITING else 0
    return {
        "session_id": session.id,
        "status": session.status,
        "status_label": STATUS_LABEL.get(session.status, session.status),
        "user": {"id": user.id, "name": (user.nickname or user.username)} if user else
                {"id": None, "name": "游客"},
        "last_message": (last.content[:60] if last else ""),
        "unread": session.unread_admin,
        "waited_seconds": waited,
        "transfer_reason": session.transfer_reason,
        "last_msg_at": session.last_msg_at.isoformat() if session.last_msg_at else None,
        "created_at": session.created_at.isoformat(),
    }


def detail(session_id):
    db = SessionLocal()
    try:
        session = db.get(CsSession, session_id)
        if session is None:
            raise CsError("会话不存在。", "NOT_FOUND", 404)
        user = db.get(User, session.user_id) if session.user_id else None
        payload = _payload(db, session)
        payload["user"] = ({"id": user.id, "name": user.nickname or user.username,
                            "username": user.username, "phone": user.phone,
                            "balance": float(user.balance or 0)} if user else
                           {"id": None, "name": "游客"})
        payload["transfer_reason"] = session.transfer_reason
        payload["ticket"] = _ticket_dict(db, session)
        payload["session_status"] = session.status
        if session.unread_admin:
            session.unread_admin = 0
            db.commit()
        return payload
    finally:
        db.close()


def claim(session_id, admin):
    db = SessionLocal()
    try:
        session = db.get(CsSession, session_id)
        if session is None:
            raise CsError("会话不存在。", "NOT_FOUND", 404)
        if session.status == STATUS_CLOSED:
            raise CsError("会话已结束，不能接入。", "SESSION_CLOSED", 409)
        if session.status == STATUS_HUMAN and session.assignee_id not in (None, admin.id):
            raise CsError("该会话已被其他坐席接入。", "ALREADY_CLAIMED", 409)
        if session.status != STATUS_HUMAN:
            session.status = STATUS_HUMAN
            session.assignee_id = admin.id
            session.unread_admin = 0
            _add(db, session, "system", "客服已接入，您可以直接对话。", {"intent": "claimed"})
            db.commit()
        return _payload(db, session)
    finally:
        db.close()


def agent_send(session_id, admin, text):
    """坐席回复。待接入的会话直接回复 = 顺带接入（坐席不会先点接入再打字）。"""
    text = (text or "").strip()
    if not text:
        raise CsError("请输入回复内容。", "EMPTY_MESSAGE")
    db = SessionLocal()
    try:
        session = db.get(CsSession, session_id)
        if session is None:
            raise CsError("会话不存在。", "NOT_FOUND", 404)
        if session.status == STATUS_CLOSED:
            raise CsError("会话已结束，不能继续回复。", "SESSION_CLOSED", 409)
        if session.status != STATUS_HUMAN:
            session.status = STATUS_HUMAN
            session.assignee_id = admin.id
            _add(db, session, "system", "客服已接入，您可以直接对话。", {"intent": "claimed"})
        if session.assignee_id is None:
            session.assignee_id = admin.id

        _add(db, session, "agent", text[:2000])
        session.unread_user += 1
        session.unread_admin = 0
        db.commit()
        return _payload(db, session)
    finally:
        db.close()


def close_by_admin(session_id, admin, remark=None):
    db = SessionLocal()
    try:
        session = db.get(CsSession, session_id)
        if session is None:
            raise CsError("会话不存在。", "NOT_FOUND", 404)
        if session.status == STATUS_CLOSED:
            return _payload(db, session)
        session.assignee_id = session.assignee_id or admin.id
        _close(db, session, remark or "客服结束会话")
        db.commit()
        return _payload(db, session)
    finally:
        db.close()


def stats():
    """坐席台顶部的两个数字 + 今日结束量。"""
    db = SessionLocal()
    try:
        waiting = db.query(func.count(CsSession.id)).filter(CsSession.status == STATUS_WAITING).scalar()
        human = db.query(func.count(CsSession.id)).filter(CsSession.status == STATUS_HUMAN).scalar()
        today = utcnow() - timedelta(hours=24)
        closed = (db.query(func.count(CsSession.id))
                  .filter(CsSession.status == STATUS_CLOSED, CsSession.closed_at >= today).scalar())
        return {"waiting": waiting or 0, "human": human or 0, "closed_24h": closed or 0,
                "service": _service_info()}
    finally:
        db.close()


# ---------------------------------------------------------------- 内部

def _add(db, session, role, content, meta=None):
    """追加一条消息。

    未读数不在这里自动 +1：谁写的谁自己加，语义才清楚 ——
    用户发消息 → 坐席未读 +1；坐席回消息 → 用户未读 +1；
    AI 回的这句用户正盯着屏幕看，不该给他加一个红点。
    """
    msg = CsMessage(session_id=session.id, role=role, content=content,
                    meta=meta or {}, created_at=utcnow())
    db.add(msg)
    session.last_msg_at = msg.created_at
    db.flush()
    return msg


def _transfer(db, session, reason, summary=None, intent=None):
    """进 waiting，并建工单（摘要由模型给，兜底由代码拼）。

    非营业时间换成留言文案 —— 用户知道明天才会有人，比干等强。
    """
    session.status = STATUS_WAITING
    session.transfer_reason = reason[:200]
    _open_ticket(db, session, summary=summary, intent=intent)
    if in_service_hours():
        text = "已为您转接人工客服，请稍候。坐席接入后您可以继续对话，排队期间也可以先留言。"
    else:
        text = (f"已收到您的留言。人工客服服务时间 {hours_text()}，"
                f"我们会在下一个服务时段按顺序回复您，也可以拨打 {hotline()}。")
    _add(db, session, "system", text, {"intent": "handoff", "reason": reason[:200]})


def _open_ticket(db, session, summary=None, intent=None):
    """同一会话只保留一张未关闭工单：重复转人工不该堆出一串空工单。"""
    ticket = (db.query(CsTicket)
              .filter(CsTicket.session_id == session.id, CsTicket.status == "open")
              .order_by(CsTicket.created_at.desc()).first())
    if ticket is None:
        ticket = CsTicket(id=new_id(), session_id=session.id, summary="", intent=intent)
        db.add(ticket)
    if summary:
        ticket.summary = summary[:500]
    if not ticket.summary:
        # 模型没写出摘要（或用户是点按钮转的）时用规则拼一句，保证坐席点开就看到要点
        last = (db.query(CsMessage)
                .filter(CsMessage.session_id == session.id, CsMessage.role == "user")
                .order_by(CsMessage.id.desc()).first())
        text = (last.content if last else "").strip().replace("\n", " ")[:80]
        ticket.summary = (f"{session.transfer_reason or '转人工'}"
                          f"{'｜用户问题：' + text if text else ''}")[:500]
    db.flush()
    return ticket


def _ticket_dict(db, session):
    ticket = (db.query(CsTicket).filter(CsTicket.session_id == session.id)
              .order_by(CsTicket.created_at.desc()).first())
    if ticket is None:
        return None
    return {"id": ticket.id, "summary": ticket.summary, "status": ticket.status,
            "intent": ticket.intent,
            "created_at": ticket.created_at.isoformat()}


def _close(db, session, remark):
    session.status = STATUS_CLOSED
    session.closed_at = utcnow()
    # 会话结束，挂着的工单一起关掉，否则队列里永远有「待处理」
    for ticket in (db.query(CsTicket)
                   .filter(CsTicket.session_id == session.id, CsTicket.status == "open").all()):
        ticket.status = "closed"
        ticket.closed_at = utcnow()
    _add(db, session, "system", "本次会话已结束。需要继续咨询请点「新咨询」。",
         {"intent": "closed", "remark": remark})
