"""商品分类 · 管理端（/admin/categories/*）

增删改查，全部 require_admin。
前台只读的 `GET /categories/tree` 在 app/router/comment/categories.py。

后台页面：/admin/#/categories
"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.deps import require_admin
from app.models.users import User
from app.schemas.categories import (
    CategoryCreate,
    CategoryNode,
    CategoryOption,
    CategoryOut,
    CategoryPage,
    CategoryUpdate,
)
from app.service import category_service

router = APIRouter(prefix="/admin/categories", tags=["管理端·商品分类"])


@router.post("", response_model=CategoryOut, status_code=201, summary="新增分类")
def create_category(
    data: CategoryCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """不传 parent_id = 建一级分类；不传 sort = 追加到同父级末尾"""
    return category_service.create(db, data)


@router.get("", response_model=CategoryPage, summary="分类列表（平铺分页）")
def list_categories(
    page: int = Query(1, ge=1, description="页码，从 1 开始"),
    limit: int = Query(20, ge=1, le=200, description="每页条数"),
    keyword: str | None = Query(None, description="按分类名模糊搜索"),
    level: int | None = Query(None, ge=1, le=2, description="1=只看一级 / 2=只看二级"),
    parent_id: int | None = Query(None, description="只看某个一级分类下的子分类"),
    is_enabled: bool | None = Query(None, description="开关筛选：true 启用 / false 停用"),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    total, items = category_service.list_categories(
        db, page=page, limit=limit, keyword=keyword,
        level=level, parent_id=parent_id, is_enabled=is_enabled,
    )
    return CategoryPage(total=total, page=page, limit=limit, items=items)


# 注意：/tree 和 /options 必须声明在 /{category_id} 之前，
# 否则 "tree" 会被当成 category_id 去转 int，直接 422
@router.get("/tree", response_model=list[CategoryNode], summary="分类树（后台用，含停用）")
def category_tree(
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """一级带 children，组内按 sort 升序。停用的也返回，后台要能看到并重新启用"""
    return category_service.tree(db, only_enabled=False)


@router.get("/options", response_model=list[CategoryOption], summary="一级分类下拉选项")
def category_options(
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """新增/编辑分类时「上级分类」下拉用，只给一级分类"""
    return category_service.list_options(db)


@router.get("/{category_id}", response_model=CategoryOut, summary="分类详情")
def read_category(
    category_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    return category_service.get_category(db, category_id)


@router.post("/{category_id}/update", response_model=CategoryOut, summary="修改分类")
def update_category(
    category_id: int,
    data: CategoryUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """只改传上来的字段。parent_id 传 null = 提升为一级分类"""
    return category_service.update(db, category_id, data)


@router.post("/{category_id}/delete", summary="删除分类")
def delete_category(
    category_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """有子分类时返回 400，不做级联删除"""
    return category_service.remove(db, category_id)
