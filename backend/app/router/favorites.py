"""收藏接口（/favorites*）

普通用户接口，放 router 根目录。

为什么删收藏用 goods_id 而不是收藏行 id：
    前端手上只有商品 id —— 详情页的心形按钮、收藏卡片上的「取消收藏」都是。
    要是用收藏行 id，前端得先查一次 /favorites 拿到行 id 才能删，多一次往返。
    加和删用同一个 key（goods_id），接口才好记。

加/删都是**幂等**的：重复调不报错，返回操作之后的状态。
"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.deps import get_current_user
from app.models.users import User
from app.schemas.favorite import (
    FavoriteCheckOut,
    FavoriteIn,
    FavoritePage,
    FavoriteToggleOut,
)
from app.service import favorite_service

router = APIRouter(prefix="/favorites", tags=["我的收藏"])


@router.get("", response_model=FavoritePage, summary="我的收藏列表")
def list_my_favorites(
    page: int = Query(1, ge=1),
    limit: int = Query(12, ge=1, le=100),
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """商品下架 / 分类停用后收藏行仍在，只是 is_valid=False 并带原因"""
    total, items = favorite_service.list_favorites(db, current, page=page, limit=limit)
    return FavoritePage(total=total, page=page, limit=limit, items=items)


# /check 必须排在 /{goods_id} 一类路由之前
@router.get("/check", response_model=FavoriteCheckOut, summary="是否已收藏")
def check_favorite(
    goods_id: int = Query(..., description="商品编号"),
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """商品详情页进来要知道那颗心是不是红的"""
    return FavoriteCheckOut(is_favorited=favorite_service.is_favorited(db, current, goods_id))


@router.post("", response_model=FavoriteToggleOut, summary="收藏商品")
def add_favorite(
    data: FavoriteIn,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """幂等：已经收藏过也返回 is_favorited=true，不报错"""
    return favorite_service.add(db, current, data.goods_id)


@router.post("/{goods_id}/delete", response_model=FavoriteToggleOut, summary="取消收藏")
def remove_favorite(
    goods_id: int,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """幂等：本来就没收藏也返回成功"""
    return favorite_service.remove(db, current, goods_id)


@router.post("/clear", summary="清空收藏")
def clear_favorites(
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    return favorite_service.clear(db, current)
