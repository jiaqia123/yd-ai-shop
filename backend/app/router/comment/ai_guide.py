"""文字导购会话接口：游客可选品，个人操作在 service 再校验。"""
import os

from fastapi import APIRouter, Depends, Request, Response

from app.deps import get_current_user, get_optional_user
from app.schemas.ai_guide import ClaimSession, GuideMessage
from app.service import guide_service
from app.utils.guide_config import GuideError, enabled

router = APIRouter(prefix="/api/ai", tags=["AI导购"])
COOKIE = "yd_guide_guest"


def verify_origin(request: Request):
    origin = request.headers.get("origin")
    allowed = {str(request.base_url).rstrip("/"), *filter(None, os.getenv("AI_GUIDE_ALLOWED_ORIGINS", "http://127.0.0.1:5174,http://localhost:5174").split(","))}
    if origin and origin.rstrip("/") not in allowed:
        raise GuideError("请求来源不受支持。", "INVALID_ORIGIN", 403)


@router.get("/status")
def status():
    return {"enabled": enabled(), "configured": bool(os.getenv("DASHSCOPE_API_KEY")), "model": "qwen-plus"}


@router.post("/sessions", dependencies=[Depends(verify_origin)])
def create_session(request: Request, response: Response, current=Depends(get_optional_user)):
    result, token = guide_service.create(current.id if current else None, request.cookies.get(COOKIE))
    response.set_cookie(COOKIE, token, httponly=True, secure=request.url.scheme == "https", samesite="strict", max_age=86400, path="/api/ai")
    return result


@router.post("/sessions/claim", dependencies=[Depends(verify_origin)])
def claim_session(data: ClaimSession, request: Request, current=Depends(get_current_user)):
    return guide_service.claim(data.session_id, current.id, request.cookies.get(COOKIE))


@router.get("/sessions/{session_id}")
def read_session(session_id: str, request: Request, current=Depends(get_optional_user)):
    return guide_service.read(session_id, current.id if current else None, request.cookies.get(COOKIE))


@router.post("/sessions/{session_id}/messages", dependencies=[Depends(verify_origin)])
def send_message(session_id: str, data: GuideMessage, request: Request, current=Depends(get_optional_user)):
    return guide_service.send(session_id, current.id if current else None, request.cookies.get(COOKIE), data)
