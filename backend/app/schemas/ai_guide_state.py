from dataclasses import dataclass, field

from langchain.agents import AgentState


class GuideState(AgentState):
    """选品事实保存在业务会话中；checkpoint 只保存模型对话。"""


@dataclass
class GuideContext:
    session_id: str
    user_id: int | None
    request_id: str
    text: str = ""
    action: dict | None = None
    events: list = field(default_factory=list)
    calls: int = 0
    deadline: float = 0
    lease_token: str = ""
