"""购物车的业务规则

用户给的四步，就是 `add()` 的四步：
    1. 判断商品在不在       —— 不存在 404；下架 / 分类停用 400（等于从货架撤了）
    2. 判断规格对不对       —— SKU 必须存在，且属于这件商品
    3. 判断库存够不够       —— 算上购物车里**已有**的数量，不是只看这一次
    4. 入购物车表           —— 已有同 (user, sku) 就累加，没有才插入

另外两条和用户描述略有出入，是有意的：

**「用户编号」不从请求参数里取。** 用户原话是「接收参数：规格、数量、用户编号、商品编号」，
但 user_id 一旦由前端传，就等于让客户端决定往谁的购物车里写东西 —— 传别人的 id 就能
把商品塞进别人购物车。所以这里和其他自助接口一样，从 token 解出 `current.id`，
协议层根本没有这个参数可传。前端调用时只需要 goods_id / sku_id / quantity。

**列表不隐藏失效商品。** 商品下架、SKU 被删、库存不够时，那一行仍然返回，
只是 `is_valid=False` 并带 `invalid_reason`，且不计入合计金额。
直接抹掉会让用户以为"我加过的东西丢了"。

不 import fastapi，只抛 ServiceError。
"""
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.cart import Cart
from app.models.goods import Goods, GoodsSku
from app.models.users import User
from app.schemas.cart import CartAdd
from app.service.exceptions import BadRequestError, NotFoundError
from app.service.goods_service import enabled_leaf_ids


# ==================== 内部工具 ====================

def _visible_leaf_ids(db: Session) -> set[int]:
    """前台能看到的所有二级分类 id（自己启用 + 父级启用）"""
    return set(enabled_leaf_ids(db))


def _check_goods(db: Session, goods_id: int, visible: set[int]) -> Goods:
    """规则 1：商品在不在

    「在」包含三层：记录存在、上架开关是开的、所属分类还挂在货架上。
    少判最后一层的话，运营停用一个分类后，用户还能把里面的商品加进购物车，
    但前台已经没有任何入口能看到它 —— 结算时才炸，体验更差。
    """
    goods = db.query(Goods).filter(Goods.id == goods_id).first()
    if goods is None:
        raise NotFoundError("商品不存在或已删除")
    if not goods.is_on_sale:
        raise BadRequestError(f"「{goods.name}」已下架，无法加入购物车")
    if goods.category_id not in visible:
        raise BadRequestError(f"「{goods.name}」所属分类已停用，无法加入购物车")
    return goods


def _check_sku(db: Session, goods: Goods, sku_id: int) -> GoodsSku:
    """规则 2：规格对不对

    两个条件都要：SKU 存在 + sku.goods_id 就是这件商品。
    只查 sku 存在是不够的 —— 商品详情页拿 A 商品的 id 配 B 商品的 SKU，
    库存和价格会按 B 算，写进购物车就成了一笔对不上的单子。
    """
    sku = db.query(GoodsSku).filter(GoodsSku.id == sku_id).first()
    if sku is None:
        raise BadRequestError("所选规格已不存在，请刷新页面重选")
    if sku.goods_id != goods.id:
        raise BadRequestError("所选规格不属于该商品，请刷新页面重选")
    return sku


def _check_stock(sku: GoodsSku, wanted: int, already: int = 0) -> None:
    """规则 3：库存够不够

    already 是购物车里这个 SKU 已有的数量。只看这一次的数量会漏掉
    「库存 5，先加 3 再加 3」这种累加超卖 —— 购物车本身不扣库存，
    所以这个校验是最后一道能拦住明显超量的地方（真正扣减在下单时）。
    """
    stock = int(sku.stock or 0)
    if stock <= 0:
        raise BadRequestError(f"「{sku.spec_text}」已售罄")
    if already + wanted > stock:
        if already:
            raise BadRequestError(
                f"库存不足：购物车里已有 {already} 件，最多还能加 {stock - already} 件"
            )
        raise BadRequestError(f"库存不足：当前最多可买 {stock} 件")


def _get_own(db: Session, current: User, cart_id: int) -> Cart:
    """取自己的购物车行；别人的一律 404

    不回 403 是有意的：403 等于告诉对方"这一行确实存在，只是不是你的"。
    404 让"不存在"和"不是你的"看起来一模一样。
    """
    row = db.query(Cart).filter(Cart.id == cart_id).first()
    if row is None or row.user_id != current.id:
        raise NotFoundError("购物车里没有这一项")
    return row


def _to_item(row: Cart, visible: set[int]) -> dict:
    """把一行拼成前端要的结构，顺手判失效"""
    goods, sku = row.goods, row.sku

    is_valid, reason = True, None

    # CASCADE 保证 goods/sku 被删时这一行也没了，这里是防御性兜底
    if goods is None or sku is None:
        is_valid, reason = False, "商品已删除"
    elif not goods.is_on_sale:
        is_valid, reason = False, "已下架"
    elif goods.category_id not in visible:
        is_valid, reason = False, "分类已停用"
    elif int(sku.stock or 0) <= 0:
        is_valid, reason = False, "已售罄"
    elif int(sku.stock or 0) < row.quantity:
        is_valid, reason = False, f"库存不足（仅剩 {sku.stock} 件）"

    price = float(sku.price) if sku else 0.0
    return {
        "id": row.id,
        "goods_id": row.goods_id,
        "sku_id": row.sku_id,
        "quantity": row.quantity,
        "goods_name": goods.name if goods else "（商品已删除）",
        "cover_url": (sku.image_url or goods.cover_url) if (goods and sku) else None,
        "spec_text": sku.spec_text if sku else "—",
        "price": price,
        "stock": int(sku.stock or 0) if sku else 0,
        "line_amount": round(price * row.quantity, 2),
        "is_valid": is_valid,
        "invalid_reason": reason,
        "created_at": row.created_at,
    }


def _summary(items: list[dict]) -> dict:
    """合计只算有效行 —— 含失效行的话，用户看到一个买不了的总价，结算时又对不上"""
    valid = [i for i in items if i["is_valid"]]
    return {
        "items": items,
        "total_quantity": sum(i["quantity"] for i in valid),
        "total_amount": round(sum(i["line_amount"] for i in valid), 2),
        "invalid_count": len(items) - len(valid),
    }


# ==================== 增 ====================

def add_in_transaction(db: Session, current: User, data: CartAdd) -> dict:
    """调用方负责提交；锁本人行以序列化同一用户的所有加购。"""
    db.query(User).filter(User.id == current.id).with_for_update().one()
    visible = _visible_leaf_ids(db)
    goods = _check_goods(db, data.goods_id, visible)
    sku = _check_sku(db, goods, data.sku_id)
    row = db.query(Cart).filter(Cart.user_id == current.id, Cart.sku_id == sku.id).with_for_update(of=Cart).first()
    already = int(row.quantity) if row else 0
    _check_stock(sku, data.quantity, already)
    if row is None:
        row = Cart(user_id=current.id, goods_id=goods.id, sku_id=sku.id, quantity=data.quantity)
        db.add(row)
    else:
        row.quantity = already + data.quantity
    db.flush()
    return {"item": _to_item(row, visible), "count": count(db, current.id)}


def add(db: Session, current: User, data: CartAdd) -> dict:
    try:
        result = add_in_transaction(db, current, data)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


# ==================== 查 ====================

def list_cart(db: Session, current: User) -> dict:
    """购物车列表：后加的在最前（最近想买的先看到）"""
    visible = _visible_leaf_ids(db)
    rows = (
        db.query(Cart)
        .filter(Cart.user_id == current.id)
        .order_by(Cart.created_at.desc(), Cart.id.desc())
        .all()
    )
    return _summary([_to_item(r, visible) for r in rows])


def count(db: Session, user_id: int) -> int:
    """顶栏角标：数行数不数件数"""
    return db.query(Cart).filter(Cart.user_id == user_id).count()


# ==================== 改 ====================

def update_quantity(db: Session, current: User, cart_id: int, quantity: int) -> dict:
    """改数量：这里 quantity 是**目标值**，不是增量"""
    row = _get_own(db, current, cart_id)
    if row.sku is None:
        raise BadRequestError("该规格已删除，请把它移出购物车")
    _check_stock(row.sku, quantity)

    row.quantity = quantity
    db.commit()
    db.refresh(row)
    return {"item": _to_item(row, _visible_leaf_ids(db)), "count": count(db, current.id)}


# ==================== 删 ====================

def remove(db: Session, current: User, cart_id: int) -> dict:
    """删一行（物理删；购物车没有"回收站"的必要）"""
    row = _get_own(db, current, cart_id)
    goods_name, spec_text = (
        (row.goods.name if row.goods else ""),
        (row.sku.spec_text if row.sku else ""),
    )
    db.delete(row)
    db.commit()
    return {
        "message": "已移出购物车",
        "id": cart_id,
        "goods_name": goods_name,
        "spec_text": spec_text,
        "count": count(db, current.id),
    }


def clear(db: Session, current: User) -> dict:
    """清空自己的购物车"""
    deleted = db.query(Cart).filter(Cart.user_id == current.id).delete()
    db.commit()
    return {"message": "购物车已清空", "deleted": deleted, "count": 0}


# ==================== 结算（给 order_service 用） ====================

def collect_for_checkout(
    db: Session, current: User, cart_ids: list[int] | None = None
) -> list[dict]:
    """挑出要下单的购物车行，并做最后一次校验

    为什么结算要重新校验一遍：
        加购时校验过，但那可能是三天前。价格改了、库存被买光了、
        商品下架了、分类停用了 —— 任何一种都让这一行不能再买。
        结算页展示的信息也是此刻重读的，用户看到的就是要付的钱。

    cart_ids 为空 = 结算全部有效行（购物车「全选」的默认行为）。
    指定了 cart_ids 时，**其中任何一行失效就整体拒绝**，不做"跳过坏的、下好的"：
    用户在结算页明确勾了这几行，悄悄少下几件比直接报错更糟糕。

    返回 [{cart_id, goods_id, sku_id, quantity}]，交给 order_service 组订单。
    """
    visible = _visible_leaf_ids(db)
    query = db.query(Cart).filter(Cart.user_id == current.id)
    if cart_ids:
        # 用 in_ 过滤，顺带保证别人的行、不存在的行都不会被带进来
        query = query.filter(Cart.id.in_(cart_ids))
    rows = query.order_by(Cart.created_at.desc(), Cart.id.desc()).all()

    if not rows:
        raise BadRequestError("购物车是空的，没有可结算的商品")

    if cart_ids:
        found = {r.id for r in rows}
        missing = [str(i) for i in cart_ids if i not in found]
        if missing:
            raise BadRequestError(
                f"购物车行（id={','.join(missing)}）不存在，可能已被删除，请刷新后重试"
            )

    picked: list[dict] = []
    problems: list[str] = []
    for row in rows:
        item = _to_item(row, visible)
        if item["is_valid"]:
            picked.append(
                {
                    "cart_id": row.id,
                    "goods_id": row.goods_id,
                    "sku_id": row.sku_id,
                    "quantity": int(row.quantity),
                }
            )
        elif cart_ids:
            # 用户明确勾了的行失效：整体拒绝，并说清楚是哪件
            problems.append(f"「{item['goods_name']}」{item['invalid_reason']}")

    if problems:
        raise BadRequestError("以下商品已无法购买，请先在购物车里处理：" + "；".join(problems))
    if not picked:
        raise BadRequestError("购物车里没有可结算的商品（都已失效）")

    return picked
