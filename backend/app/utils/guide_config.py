import os

from app.service.exceptions import ServiceError

AI_GUIDE_SCHEMA = "ai_guide"


class GuideError(ServiceError):
    def __init__(self, message, code="GUIDE_ERROR", status=400):
        super().__init__(message)
        self.code = code
        self.status_code = status


def enabled():
    return os.getenv("AI_GUIDE_ENABLED", "0") == "1"


def require_enabled():
    if not enabled():
        raise GuideError("智能导购暂未开启，请先在商城选购。", "DISABLED", 503)


def seconds(name, default):
    return max(1, int(os.getenv(name, str(default))))
