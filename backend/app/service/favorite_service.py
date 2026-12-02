"""收藏的业务规则

三条：
    1. **加收藏是幂等的**。重复点返回 is_favorited=True，不报错 ——
       前端那颗心形按钮连点两下不该弹红字。并发下靠唯一索引兜底，
       撞了就当"已收藏"处理，不抛 500。
    2. **不能收藏一个前台看不到的商品**。下架的、分类停用的都不让收 ——
       否则收藏列表里会出现用户点进去 404 的卡片。
       但已经收藏的商品后来下架了，收藏行**保留**、标灰（is_valid=False），
       这和购物车的处理一致：用户得知道自己收藏过什么。
    3. **列表带最低价**。多规格商品的收藏卡片上只能显示一个价格，
       取所有 SKU 的最低价，和首页卡片一致。

不 import fastapi，只抛 ServiceError。
"""
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.favorite import Favorite
from app.models.goods import Goods, GoodsSku
from app.models.users import User
from app.service.exceptions import BadRequestError, NotFoundError
from app.service.goods_service import enabled_leaf_ids


def _visible_leaf_ids(db: Session) -> set[int]:
    """前台能看到的所有二级分类 id（自己启用 + 父级启用）"""
    return set(enabled_leaf_ids(db))


def _to_item(row: Favorite, visible: set[int]) -> dict:
    goods = row.goods
    is_valid, reason = True, None
    if goods is None:
        is_valid, reason = False, "商品已删除"
    elif not goods.is_on_sale:
        is_valid, reason = False, "已下架"
    elif goods.category_id not in visible:
        is_valid, reason = False, "分类已停用"

    return {
        "id": row.id,
        "goods_id": row.goods_id,
        "name": goods.name if goods else "（商品已删除）",
        "cover_url": goods.cover_url if goods else None,
        # total_sales / min_price 是 Goods 上的派生属性，口径和首页商品卡一致
        "price": float(goods.min_price or 0) if goods else 0.0,
        "sales": int(goods.total_sales or 0) if goods else 0,
        "is_on_sale": bool(goods.is_on_sale) if goods else False,
        "is_valid": is_valid,
        "invalid_reason": reason,
        "created_at": row.created_at,
    }


# ==================== 查 ====================

def list_favorites(
    db: Session, current: User, *, page: int = 1, limit: int = 12
) -> tuple[int, list[dict]]:
    """我的收藏：最近收藏的在最前"""
    visible = _visible_leaf_ids(db)
    query = db.query(Favorite).filter(Favorite.user_id == current.id)
    total = query.count()
    rows = (
        query.order_by(Favorite.created_at.desc(), Favorite.id.desc())
        .offset((page - 1) * limit)
        .limit(limit)
        .all()
    )
    return total, [_to_item(r, visible) for r in rows]


def count(db: Session, user_id: int) -> int:
    return db.query(Favorite).filter(Favorite.user_id == user_id).count()


def is_favorited(db: Session, current: User, goods_id: int) -> bool:
    return (
        db.query(Favorite.id)
        .filter(Favorite.user_id == current.id, Favorite.goods_id == goods_id)
        .first()
        is not None
    )


# ==================== 增 ====================

def add(db: Session, current: User, goods_id: int) -> dict:
    """收藏一件商品（幂等）

    先判商品是不是"前台能看到的"—— 收藏一个已经下架的商品，
    等于给自己埋一个点进去 404 的卡片。
    """
    goods = db.query(Goods).filter(Goods.id == goods_id).first()
    if goods is None:
        raise NotFoundError("商品不存在或已删除")
    if not goods.is_on_sale:
        raise BadRequestError(f"「{goods.name}」已下架，无法收藏")
    if goods.category_id not in _visible_leaf_ids(db):
        raise BadRequestError(f"「{goods.name}」所属分类已停用，无法收藏")

    existing = (
        db.query(Favorite)
        .filter(Favorite.user_id == current.id, Favorite.goods_id == goods.id)
        .first()
    )
    if existing is not None:
        return {"is_favorited": True, "total": count(db, current.id)}

    db.add(Favorite(user_id=current.id, goods_id=goods.id))
    try:
        db.commit()
    except IntegrityError:
        # 并发：两个请求同时判断"没收藏过"，第二条撞唯一索引。
        # 结果是一样的（收藏成功），回滚即可，不用报错。
        db.rollback()
    return {"is_favorited": True, "total": count(db, current.id)}


# ==================== 删 ====================

def remove(db: Session, current: User, goods_id: int) -> dict:
    """取消收藏（幂等：没收藏过也返回成功）

    用 goods_id 而不是收藏行 id：前端手上只有商品 id（详情页、收藏卡片都是），
    为删一条收藏先去查一次 favorite.id 是多余的一次往返。
    """
    deleted = (
        db.query(Favorite)
        .filter(Favorite.user_id == current.id, Favorite.goods_id == goods_id)
        .delete()
    )
    db.commit()
    return {"is_favorited": False, "total": count(db, current.id), "deleted": deleted}


def clear(db: Session, current: User) -> dict:
    deleted = db.query(Favorite).filter(Favorite.user_id == current.id).delete()
    db.commit()
    return {"message": "收藏已清空", "deleted": deleted, "is_favorited": False, "total": 0}
