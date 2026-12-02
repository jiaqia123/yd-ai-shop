"""省市区 · 管理端（/admin/regions/*）

增删改查，全部 require_admin。
前台只读的 `GET /regions/tree` 在 app/router/comment/regions.py。

后台页面：/admin/#/regions
"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.deps import require_admin
from app.models.users import User
from app.schemas.regions import (
    RegionCreate,
    RegionNode,
    RegionOut,
    RegionPage,
    RegionUpdate,
)
from app.service import region_service

router = APIRouter(prefix="/admin/regions", tags=["管理端·省市区"])


@router.post("", response_model=RegionOut, status_code=201, summary="新增区划")
def create_region(
    data: RegionCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """level=1 不传上级；level=2/3 必须传上级。不传 sort = 追加到同上级末尾"""
    return region_service.create(db, data)


@router.get("", response_model=RegionPage, summary="区划列表（平铺分页）")
def list_regions(
    page: int = Query(1, ge=1, description="页码，从 1 开始"),
    limit: int = Query(20, ge=1, le=200, description="每页条数"),
    keyword: str | None = Query(None, description="按名称或区划代码模糊搜索"),
    level: int | None = Query(None, ge=1, le=3, description="1=省 2=市 3=区"),
    parent_id: int | None = Query(None, description="只看某个上级下面的区划"),
    is_enabled: bool | None = Query(None, description="开关筛选：true 启用 / false 停用"),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    total, items = region_service.list_regions(
        db, page=page, limit=limit, keyword=keyword,
        level=level, parent_id=parent_id, is_enabled=is_enabled,
    )
    return RegionPage(total=total, page=page, limit=limit, items=items)


# 注意：/tree 必须声明在 /{region_id} 之前，
# 否则 "tree" 会被当成 region_id 去转 int，直接 422
@router.get("/tree", response_model=list[RegionNode], summary="区划树（后台用，含停用）")
def region_tree(
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """省级带 children，children 里再带 children。停用的也返回，后台要能看到并重新启用"""
    return region_service.tree(db, only_enabled=False)


@router.get("/{region_id}", response_model=RegionOut, summary="区划详情")
def read_region(
    region_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    return region_service.get_region(db, region_id)


@router.post("/{region_id}/update", response_model=RegionOut, summary="修改区划")
def update_region(
    region_id: int,
    data: RegionUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """只改传上来的字段。parent_id 传 null = 提升为省级"""
    return region_service.update(db, region_id, data)


@router.post("/{region_id}/delete", summary="删除区划")
def delete_region(
    region_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """有下级区划时返回 400，不做级联删除"""
    return region_service.remove(db, region_id)
