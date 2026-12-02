"""在线客服 · 前台（/api/cs/*）

住 comment/ 而不是 admin/：游客也能问政策，登录只是让「我的订单」能查得到。
身份归属靠两条：登录用户按 user_id，游客按 cookie `yd_cs_guest` 的哈希。

为什么轮询而不是 WebSocket：
    单坐席量级下 2s 一次增量拉取（?after=<最后一条 id>）足够，
    而且断网恢复、切标签页回来都能自然接上。要升级时只换传输层，
    cs_service 的状态机一行都不用动。
"""
import os

from fastapi import APIRouter, Depends, Query, Request, Response

from app.deps import get_optional_user
from app.router.comment.ai_guide import verify_origin
from app.schemas.customer_service import CsCloseIn, CsHandoffIn, CsMessageIn
from app.service import cs_service
from app.utils.cs_config import enabled, hours_text, hotline, in_service_hours

router = APIRouter(prefix="/api/cs", tags=["在线客服"])
COOKIE = "yd_cs_guest"
COOKIE_MAX_AGE = 7 * 86400


def _remember(response: Response, request: Request, token: str | None):
    if not token:
        return
    response.set_cookie(COOKIE, token, httponly=True, max_age=COOKIE_MAX_AGE,
                        secure=request.url.scheme == "https", samesite="strict", path="/api/cs")


@router.get("/status", summary="客服开关与在岗状态")
def status():
    """浮层在打开之前就要知道：能不能用、有人在不在岗、热线多少。"""
    return {"enabled": enabled(), "online": in_service_hours(),
            "hours": hours_text(), "hotline": hotline()}


@router.post("/sessions", dependencies=[Depends(verify_origin)], summary="打开客服（建或复用会话）")
def open_session(request: Request, response: Response, current=Depends(get_optional_user)):
    data, token = cs_service.open_session(current.id if current else None,
                                          request.cookies.get(COOKIE))
    _remember(response, request, token)
    return data


@router.get("/sessions/{session_id}", summary="会话全量")
def read_session(session_id: str, request: Request, current=Depends(get_optional_user)):
    return cs_service.read(session_id, current.id if current else None, request.cookies.get(COOKIE))


@router.get("/sessions/{session_id}/poll", summary="增量轮询")
def poll(session_id: str, request: Request, after: int = Query(default=0, ge=0),
         current=Depends(get_optional_user)):
    return cs_service.poll(session_id, current.id if current else None,
                           request.cookies.get(COOKIE), after=after)


@router.post("/sessions/{session_id}/messages", dependencies=[Depends(verify_origin)],
             summary="用户发消息")
def send(session_id: str, data: CsMessageIn, request: Request, current=Depends(get_optional_user)):
    return cs_service.send(session_id, current.id if current else None,
                           request.cookies.get(COOKIE), data.text)


@router.post("/sessions/{session_id}/handoff", dependencies=[Depends(verify_origin)],
             summary="转人工")
def handoff(session_id: str, data: CsHandoffIn, request: Request, current=Depends(get_optional_user)):
    return cs_service.handoff(session_id, current.id if current else None,
                              request.cookies.get(COOKIE), data.reason)


@router.post("/sessions/{session_id}/close", dependencies=[Depends(verify_origin)],
             summary="结束会话")
def close(session_id: str, data: CsCloseIn, request: Request, current=Depends(get_optional_user)):
    return cs_service.close(session_id, current.id if current else None,
                            request.cookies.get(COOKIE), data.remark)
