"""轮播图 · 管理端（/admin/banners/*）

增删改查 + 上下移，全部 require_admin。
前台只读的 `GET /banners` 在 app/router/comment/banners.py。

后台页面：/admin/#/banners
"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.deps import require_admin
from app.models.users import User
from app.schemas.banners import (
    BannerCreate,
    BannerMoveIn,
    BannerOut,
    BannerPage,
    BannerUpdate,
)
from app.service import banner_service
from app.service.banner_service import POSITION_LABEL

router = APIRouter(prefix="/admin/banners", tags=["管理端·轮播图"])

POSITION_QUERY_DESC = " / ".join(f"{k}={v}" for k, v in POSITION_LABEL.items())


@router.post("", response_model=BannerOut, status_code=201, summary="新增轮播图")
def create_banner(
    data: BannerCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """不传 sort 时自动追加到该展示位末尾"""
    return banner_service.create(db, data)


@router.get("", response_model=BannerPage, summary="轮播图列表")
def list_banners(
    page: int = Query(1, ge=1, description="页码，从 1 开始"),
    limit: int = Query(10, ge=1, le=100, description="每页条数"),
    keyword: str | None = Query(None, description="按标题模糊搜索"),
    position: str | None = Query(None, description=POSITION_QUERY_DESC),
    is_enabled: bool | None = Query(None, description="开关筛选：true 启用 / false 停用"),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """按 sort 升序返回，后台看到的顺序就是前台展示顺序"""
    total, rows = banner_service.list_banners(
        db, page=page, limit=limit, keyword=keyword,
        position=position, is_enabled=is_enabled,
    )
    return BannerPage(
        total=total,
        page=page,
        limit=limit,
        items=[BannerOut.model_validate(b) for b in rows],
    )


# /positions 必须声明在 /{banner_id} 之前，否则 "positions" 会被当成 id 去转 int 直接 422
@router.get("/positions", summary="可用的展示位（前端下拉用）")
def list_positions(_: User = Depends(require_admin)):
    """把白名单从后端吐出来，前端不用硬编码一份、容易和后端漏同步"""
    return [{"value": k, "label": v} for k, v in POSITION_LABEL.items()]


@router.get("/{banner_id}", response_model=BannerOut, summary="轮播图详情")
def read_banner(
    banner_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    return banner_service.get_banner(db, banner_id)


@router.post("/{banner_id}/update", response_model=BannerOut, summary="修改轮播图")
def update_banner(
    banner_id: int,
    data: BannerUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """只改传上来的字段；link_url / start_at / end_at 传 null 表示清空"""
    return banner_service.update(db, banner_id, data)


@router.post("/{banner_id}/move", response_model=BannerOut, summary="上移 / 下移")
def move_banner(
    banner_id: int,
    data: BannerMoveIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """同展示位内与相邻行交换排序，已在边界时返回 400"""
    return banner_service.move(db, banner_id, data.direction)


@router.post("/{banner_id}/delete", summary="删除轮播图")
def delete_banner(
    banner_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """只删数据库记录，七牛上的图片保留（可能被其他记录复用）"""
    return banner_service.remove(db, banner_id)
