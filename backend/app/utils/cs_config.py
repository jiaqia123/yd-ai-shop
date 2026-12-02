"""智能客服的常量与开关（与导购的 guide_config 并列，互不引用）。"""
import os
from datetime import datetime

from app.service.exceptions import ServiceError

CS_SCHEMA = "cs"


class CsError(ServiceError):
    def __init__(self, message, code="CS_ERROR", status=400):
        super().__init__(message)
        self.code = code
        self.status_code = status


def enabled() -> bool:
    return os.getenv("CS_ENABLED", "1") == "1"


def require_enabled() -> None:
    if not enabled():
        raise CsError(f"在线客服暂未开启，请拨打 {hotline()} 联系商城客服。", "DISABLED", 503)


def hotline() -> str:
    return os.getenv("CS_HOTLINE", "400-000-8888")


def service_window() -> tuple[int, int]:
    """人工坐席时间，默认 9 点到 21 点（左闭右开）。"""
    raw = os.getenv("CS_SERVICE_HOURS", "9-21")
    try:
        start, end = (int(part) for part in raw.split("-"))
    except ValueError:
        return 9, 21
    return start, end


def in_service_hours(now: datetime | None = None) -> bool:
    """当前是否有人在岗。

    不在岗也能转人工，只是转成「留言排队」—— 前端据此换文案，
    服务端不据此拒绝，否则 21:00 之后用户连话都说不了。
    """
    moment = now or datetime.now()
    start, end = service_window()
    return start <= moment.hour < end


def hours_text() -> str:
    start, end = service_window()
    return f"{start}:00–{end}:00"
