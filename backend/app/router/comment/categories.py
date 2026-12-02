"""商品分类 · 前台只读（GET /categories/tree）

不需要登录。只返回启用中的两级分类；父级停用则整枝都不出现，
不会留一个"孤儿二级分类"在页面上。

管理端（增删改查）在 app/router/admin/categories.py。

用法：GET /categories/tree
"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.schemas.categories import CategoryNode
from app.service import category_service

router = APIRouter(prefix="/categories", tags=["商品分类（前台）"])


@router.get("/tree", response_model=list[CategoryNode], summary="前台分类树")
def public_category_tree(db: Session = Depends(get_db)):
    return category_service.tree(db, only_enabled=True)
