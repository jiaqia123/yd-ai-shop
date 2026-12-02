from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import Column, DateTime, ForeignKey, Integer, JSON, String, UniqueConstraint

from app.db.postgres import Base
from app.utils.guide_config import AI_GUIDE_SCHEMA


def utcnow():
    return datetime.now(timezone.utc)


def new_id():
    return str(uuid4())


class GuideSession(Base):
    __tablename__ = "ai_guide_sessions"
    __table_args__ = {"schema": AI_GUIDE_SCHEMA}
    id = Column(String(36), primary_key=True, default=new_id)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    guest_hash = Column(String(64), nullable=True)
    revision = Column(Integer, default=0, nullable=False)
    view = Column(JSON, default=dict, nullable=False)
    messages = Column(JSON, default=list, nullable=False)
    lease_token = Column(String(36), nullable=True)
    lease_until = Column(DateTime(timezone=True), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)


class CheckoutPreview(Base):
    __tablename__ = "ai_checkout_previews"
    __table_args__ = {"schema": AI_GUIDE_SCHEMA}
    id = Column(String(36), primary_key=True, default=new_id)
    session_id = Column(String(36), ForeignKey(f"{AI_GUIDE_SCHEMA}.ai_guide_sessions.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    revision = Column(Integer, default=1, nullable=False)
    status = Column(String(20), default="prepared", nullable=False)
    payload = Column(JSON, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    order_no = Column(String(32), nullable=True, unique=True)


class GuideOperation(Base):
    __tablename__ = "ai_guide_operations"
    id = Column(String(36), primary_key=True, default=new_id)
    session_id = Column(String(36), ForeignKey(f"{AI_GUIDE_SCHEMA}.ai_guide_sessions.id"), nullable=False, index=True)
    request_id = Column(String(64), nullable=False)
    action = Column(String(120), nullable=False)
    result = Column(JSON, nullable=False)
    __table_args__ = (UniqueConstraint("session_id", "request_id", "action"), {"schema": AI_GUIDE_SCHEMA})
