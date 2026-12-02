"""行为分析查询接口（/admin/track，管理员）

    GET /admin/track/overview   一个接口拿全：指标卡 + 趋势 + 漏斗 + 热门榜
    GET /admin/track/events     事件明细（筛选 + 分页）

为什么 overview 不拆成 5 个接口：同 /admin/dashboard 的理由 —— 页面一进来
就要全部数据，拆开等于 5 条连接 5 次鉴权，还可能出现"卡片有数、图表转圈"。
"""
from datetime import date as Date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.deps import require_admin
from app.models.users import User
from app.schemas.track import TrackEventsPage, TrackOverviewOut
from app.service import track_service

router = APIRouter(prefix="/admin/track", tags=["管理端·行为分析"])


@router.get("/overview", response_model=TrackOverviewOut, summary="行为分析总览")
def overview(
    days: int = Query(7, ge=1, le=90, description="趋势/漏斗/热门榜覆盖的天数"),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    return track_service.overview(db, days=days)


@router.get("/events", response_model=TrackEventsPage, summary="事件明细（分页）")
def events(
    event: str | None = Query(None, description="按事件名精确筛选，如 goods_view"),
    path: str | None = Query(None, description="按路径包含匹配，如 /goods"),
    start: Date | None = Query(None, description="开始日期（北京时间，含当天）"),
    end: Date | None = Query(None, description="结束日期（含当天）"),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    return track_service.list_events(
        db, event=event, path=path, start=start, end=end, page=page, limit=limit
    )
