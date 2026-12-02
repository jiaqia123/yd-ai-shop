"""客服会话与消息。

为什么独立占一个 `cs` schema：
    导购的 ai_guide_sessions 是「选品上下文 + 预览单 + 并发租约」，字段语义完全不同；
    客服要的是「谁在排队、谁在接、消息流」，硬塞进同一张表会让两边都变难读。

为什么要两张表而不是把消息塞进会话的 JSON 字段：
    消息是**追加流**，坐席工位靠 id 增量拉取（?after=123）。
    JSON 数组做增量只能整体重发，会话一长每次轮询都要传全文。
"""
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, Index, Integer, JSON, String, Text

from app.db.postgres import Base
from app.utils.cs_config import CS_SCHEMA


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return str(uuid4())


class CsSession(Base):
    """会话。status 只有四种：ai / waiting / human / closed。

    状态机：
        ai       ──用户要求人工、连续未命中──▶ waiting
        waiting  ──管理员点「接入」──────────▶ human
        human    ──任一方点「结束」──────────▶ closed
        closed   ──用户点「新咨询」──────────▶ 新建一个 ai 会话（本行不再复用）

    为什么 closed 不复用：截图里「新咨询」就是开新会话，历史留在旧会话里可查。
    复用会让新问题和三个月前的旧问题混在一个上下文里。
    """

    __tablename__ = "cs_sessions"
    __table_args__ = (
        Index("ix_cs_sessions_status", "status", "last_msg_at"),
        {"schema": CS_SCHEMA},
    )

    id = Column(String(36), primary_key=True, default=new_id)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    guest_hash = Column(String(64), nullable=True, index=True)
    status = Column(String(16), nullable=False, default="ai", server_default="ai")
    assignee_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    # AI 连续答不上来的次数：到 2 次就主动建议转人工（放库而不是内存，重启不丢）
    miss_streak = Column(Integer, nullable=False, default=0, server_default="0")
    transfer_reason = Column(String(200), nullable=True)
    # 未读数用计数而不是「已读游标」：两边的已读时机不一样（用户看气泡 vs 坐席拉列表），
    # 计数在写入时 +1、读时清零，语义最直白。
    unread_user = Column(Integer, nullable=False, default=0, server_default="0")
    unread_admin = Column(Integer, nullable=False, default=0, server_default="0")
    last_msg_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    closed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class CsTicket(Base):
    """工单。转人工时由**代码**创建，模型只负责写 summary。

    为什么不把摘要塞进 cs_sessions：
        一个会话可能转两次人工（第一次处理完又出了新问题），索引在会话上就只剩最后一次；
        而工单要能按「什么时候提的、当时是什么问题」留痕，所以单独一张表。
    status：open=待处理 / closed=随会话结束关闭。
    """

    __tablename__ = "cs_tickets"
    __table_args__ = (
        Index("ix_cs_tickets_session", "session_id", "created_at"),
        {"schema": CS_SCHEMA},
    )

    id = Column(String(36), primary_key=True, default=new_id)
    session_id = Column(
        String(36), ForeignKey(f"{CS_SCHEMA}.cs_sessions.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    summary = Column(String(500), nullable=False, default="")
    intent = Column(String(32), nullable=True)
    status = Column(String(16), nullable=False, default="open", server_default="open")
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    closed_at = Column(DateTime(timezone=True), nullable=True)


class CsMessage(Base):
    """消息。id 是全局自增，前端的增量拉取直接用 `after=<id>`。

    role：user=用户 / assistant=AI / agent=人工坐席 / system=系统提示
    meta：AI 消息带 {intent, agent, citations[], tools_used[], suggest_handoff}，
          转人工的系统消息带 {reason}，其余为空对象。
    """

    __tablename__ = "cs_messages"
    __table_args__ = (
        Index("ix_cs_messages_session", "session_id", "id"),
        {"schema": CS_SCHEMA},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    session_id = Column(
        String(36), ForeignKey(f"{CS_SCHEMA}.cs_sessions.id", ondelete="CASCADE"), nullable=False
    )
    role = Column(String(16), nullable=False)
    content = Column(Text, nullable=False)
    meta = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
