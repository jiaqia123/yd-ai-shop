"""看板接口（/admin/dashboard）

只开一个读接口，全部 require_admin：
    看板是经营数据（GMV、订单量、用户数），前台任何人都不该看到。

只有一个路由，所以这里没什么路由顺序的坑；
真正要注意的是统计口径别散到页面里去 —— 口径全在 dashboard_service 里。
"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.deps import require_admin
from app.models.users import User
from app.schemas.dashboard import DashboardOut
from app.service import dashboard_service

router = APIRouter(prefix="/admin/dashboard", tags=["管理端·看板"])


@router.get("", response_model=DashboardOut, summary="看板汇总（一次拿全）")
def get_dashboard(
    days: int = Query(7, ge=1, le=30, description="趋势图覆盖的天数，影响趋势与热销榜"),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """今日 / 累计 / 用户数 / 近 N 日趋势 / 待办 / 最近订单 / 热销商品

    退款和取消的订单不计入成交（口径见 dashboard_service）。
    """
    return dashboard_service.overview(db, days=days)
