from pydantic import Field

from app.schemas.ai_guide import StrictModel


class CsMessageIn(StrictModel):
    """用户发消息。client_msg_id 只是前端去重用的，服务端不落库。"""

    text: str = Field(min_length=1, max_length=500)
    client_msg_id: str | None = Field(default=None, max_length=64)


class CsHandoffIn(StrictModel):
    """转人工。reason 是可选的一句话，给坐席看「为什么找我」。"""

    reason: str | None = Field(default=None, max_length=100)


class CsAgentMessageIn(StrictModel):
    """坐席回复。比用户消息放宽，客服要贴地址、贴条款。"""

    text: str = Field(min_length=1, max_length=2000)


class CsCloseIn(StrictModel):
    """结束会话。remark 只进系统消息，方便事后看是谁为什么要关。"""

    remark: str | None = Field(default=None, max_length=100)
