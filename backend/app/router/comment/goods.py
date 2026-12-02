"""商品 · 前台只读（GET /goods、GET /goods/{id}）

不需要登录。只返回「已上架 + 所属分类（含父级）启用」的商品；
下架或分类不可见的商品一律 404，不暴露「有这个商品但不能看」。

管理端（发布、上下架、改、删）在 app/router/admin/goods.py。

用法：
    GET /goods?category_id=2&page=1                 按分类
    GET /goods?q=坚果  →  实际参数是 keyword=坚果    关键词
    GET /goods?sort=sales                            销量排序（default 综合 / new 最新）
    GET /goods?attr=颜色:黑色&attr=尺码:M             规格筛选，多个是 AND
    GET /goods/{id}                                  详情（含整张 SKU 表）
"""
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.schemas.goods import GoodsDetail, GoodsPage
from app.service import goods_service

router = APIRouter(prefix="/goods", tags=["商品（前台）"])

SortBy = Literal["default", "sales", "new"]


@router.get("", response_model=GoodsPage, summary="前台商品列表")
def public_goods(
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=50),
    keyword: str | None = Query(None, description="按商品名搜索"),
    category_id: int | None = Query(None, description="按分类筛；传一级 = 该大类下全部商品"),
    sort: SortBy = Query(
        "default", description="default=综合（权重+新到旧）/ sales=销量 / new=最新上架"
    ),
    attr: list[str] | None = Query(
        None,
        description="规格筛选，可重复传：attr=颜色:黑色&attr=尺码:M。多个条件需同一个 SKU 同时满足",
    ),
    db: Session = Depends(get_db),
):
    """不需要登录。只返回已上架、且所属分类（含父级）启用的商品"""
    total, items = goods_service.list_public(
        db,
        page=page,
        limit=limit,
        keyword=keyword,
        category_id=category_id,
        sort_by=sort,
        attrs=attr,
    )
    return GoodsPage(total=total, page=page, limit=limit, items=items)


@router.get("/{goods_id}", response_model=GoodsDetail, summary="前台商品详情")
def public_goods_detail(goods_id: int, db: Session = Depends(get_db)):
    return goods_service.get_public(db, goods_id)
