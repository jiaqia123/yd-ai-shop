"""埋点上报（POST /track，免登录）

住在 comment/ 因为权限跟"是不是管理员"没关系 —— 游客也要能埋。

两条协议要点：

1. 永远 200：单条事件不合法就丢弃并计入 dropped，埋点不能因为参数问题
   把前台弄出红叉。唯一的例外是批量级错误（超过 20 条 / 空批量）返回 400 ——
   前端需要明确知道自己整批没交上去。
2. user_id 从 Authorization 头解（有 token 就带上身份，游客为 null）。
   请求体里前端传的任何身份字段一律忽略 —— 埋点的 user_id 必须服务端认证，
   否则"用户画像"就是"谁想冒充谁"。

sendBeacon 无法带 Authorization 头，所以页面离场补发的那几条 user_id 会是
null —— 它们有 visitor_id，UV/漏斗口径不受影响，这是接受的取舍。
"""
from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.deps import get_optional_user
from app.db.postgres import get_db
from app.models.users import User
from app.schemas.track import TrackBatchIn, TrackReportOut
from app.service import track_service

router = APIRouter(tags=["前台·埋点"])


@router.post(
    "/track",
    response_model=TrackReportOut,
    summary="上报行为事件（免登录，批量 1~20 条）",
)
def report(
    payload: TrackBatchIn,
    request: Request,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_optional_user),
):
    accepted, dropped = track_service.ingest(
        db,
        payload.events,
        user_id=user.id if user else None,
        ua=request.headers.get("user-agent", ""),
    )
    return {"accepted": accepted, "dropped": dropped}
