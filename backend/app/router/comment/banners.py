"""轮播图 · 前台只读（GET /banners）

不需要登录、不需要 token，任何页面都能直接取。
只返回「开关打开 + 当前时间在 [start_at, end_at) 内」的图，按 sort 升序；
停用的、还没到时间的、已过期的都不会出现。

管理端（增删改查、上下移）在 app/router/admin/banners.py。

用法：GET /banners?position=home&limit=10
"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.schemas.banners import BannerOut
from app.service import banner_service
from app.service.banner_service import POSITIONS

router = APIRouter(prefix="/banners", tags=["轮播图（前台）"])


@router.get("", response_model=list[BannerOut], summary="前台轮播图")
def public_banners(
    position: str = Query("home", description=f"展示位，默认 home；可选 {' / '.join(POSITIONS)}"),
    limit: int = Query(10, ge=1, le=20, description="最多返回几张"),
    db: Session = Depends(get_db),
):
    return banner_service.list_public(db, position=position, limit=limit)
