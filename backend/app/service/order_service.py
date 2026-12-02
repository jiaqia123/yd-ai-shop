"""订单模块的业务规则

这里回答的全是「按什么规则做成」，跟 URL 无关：
    · 金额只能由后端算：amount = Σ(明细单价 × 数量)，前端传什么都不认
    · 明细写**快照**：商品名、规格、单价在下单那一刻抄一份，之后改商品/改价/删商品都不影响历史
    · 同一订单里同一 SKU 只允许出现一行（重复提交要合并数量，而不是并排放两行）
    · 库存按 SKU 扣：下单扣、退款/取消/删单还；库存不足直接拒绝
    · 状态只能沿状态机走：待付款 →（支付）待发货 → 待收货 → 已完成，中途可退款，未发货可取消
    · 已发货的订单不能再改收货信息（货已经寄出去了）
    · 明细和金额建单后一律不可改 —— 那是成交事实，改了就变成一张订单两种说法

前台（用户自己的单）在文件后半段，规则相同、入口不同：
    后台按订单 id 取（看全库），前台一律先按 `user_id == current.id` 过滤，
    别人的订单号当不存在（404，不回 403）。

不 import fastapi，不抛 HTTPException。
"""
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from random import randint

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.models.cart import Cart
from app.models.goods import Goods, GoodsSku
from app.models.orders import Order, OrderItem
from app.models.users import User
from app.schemas.orders import CheckoutIn, OrderCreate, OrderUpdate
from app.service import address_service, cart_service, payment_service
from app.service.exceptions import BadRequestError, NotFoundError

# ==================== 状态机 ====================

# 中文标签只在这里定义一次，前端下拉和列表徽标都从 /options 取，
# 避免"后端写一个、前端写一个"改漏一边
STATUS_LABEL = {
    "pending_pay": "待付款",
    "pending_ship": "待发货",
    "pending_receive": "待收货",
    "completed": "已完成",
    "refunded": "已退款",
    "cancelled": "已取消",
}

PAYMENT_LABEL = {"balance": "余额", "alipay": "支付宝"}

# 允许的流转：当前状态 -> {目标状态: 动作名}
# 没列出来的组合一律拒绝（包括「已退款再退款」「已完成改回待发货」这种回退）
TRANSITIONS: dict[str, dict[str, str]] = {
    # 待付款只能往两个方向走：付了就是待发货，不想要了就取消。
    # 用户在前台的「取消订单」和后台的「取消」走的是同一条边。
    "pending_pay": {
        "pending_ship": "支付",
        "cancelled": "取消",
    },
    "pending_ship": {
        "pending_receive": "发货",
        "refunded": "退款",
        "cancelled": "取消",
    },
    "pending_receive": {
        "completed": "确认收货",
        "refunded": "退款",
    },
    "completed": {},
    "refunded": {},
    "cancelled": {},
}

# 这些状态的订单**还占着库存**：删除时要还回去。
# 已退款 / 已取消在流转时就已经还过了，删单不能再还一次，否则库存凭空变多。
#
# pending_pay 也在里面：用户下单那一刻库存就扣了（不扣的话，等他去付款的这几分钟里
# 商品会被别人买走，付完就超卖）。所以未付款的订单同样占着货。
STOCK_OCCUPIED = {"pending_pay", "pending_ship", "pending_receive", "completed"}

# 后台补录订单直接进「待发货」——运营录的是已经收过钱的单子，没有付款这一步。
DEFAULT_STATUS = "pending_ship"

# 用户在前台从购物车结算，进的是「待付款」，付款后才变待发货。
USER_CHECKOUT_STATUS = "pending_pay"


# ==================== 内部工具 ====================

def _check_status(status: str | None) -> str | None:
    if status is None:
        return None
    if status not in STATUS_LABEL:
        raise BadRequestError(
            f"未知的订单状态「{status}」，可选：{'、'.join(STATUS_LABEL)}"
        )
    return status


def _gen_order_no(db: Session) -> str:
    """订单号：YD + 年月日时分秒 + 4 位随机数

    为什么不用自增 id 对外：id 会暴露"这家店一共多少单"，而且猜得出下一单。
    为什么带时间：客服拿到订单号能直接看出下单时间，不用点开。
    随机 4 位撞车概率不高，但同一个账号批量下单时秒级并发有可能撞，
    所以查一下库，撞了重来 —— 唯一索引是最后一道保险。
    """
    for _ in range(8):
        no = "YD" + datetime.now().strftime("%Y%m%d%H%M%S") + f"{randint(0, 9999):04d}"
        if db.query(Order.id).filter(Order.order_no == no).first() is None:
            return no
    raise BadRequestError("订单号生成失败，请重试")


def _require_text(value: str | None, label: str, max_length: int) -> str:
    """必填文本：去空格后不能为空

    只在 schema 里写 min_length 挡不住「三个空格」——
    长度校验看的是原始串，空格是有长度的。这类值存进去，
    列表里那一行看起来是空白，客服按收货人搜也搜不到。
    """
    text = (value or "").strip()
    if not text:
        raise BadRequestError(f"{label}不能为空")
    if len(text) > max_length:
        raise BadRequestError(f"{label}不能超过 {max_length} 个字符")
    return text


def _spec_snapshot(sku: GoodsSku | None) -> str:
    """规格快照文本：「颜色:黑 尺码:S」

    spec_key 是「颜色=黑|尺码=S」这种机器格式（按分类属性顺序拼好的），
    直接换成中文冒号更适合给人看；不遍历 specs，是因为 JSONB 不保证 key 顺序。
    """
    if sku is None or not sku.specs:
        return ""
    if not sku.spec_key:
        return " ".join(f"{k}:{v}" for k, v in sku.specs.items())
    return " ".join(
        part.replace("=", ":", 1) for part in sku.spec_key.split("|") if "=" in part
    )


def _resolve_user(db: Session, user_id: int | None, current: User | None) -> int | None:
    """下单用户：传了就用传的，没传记在当前操作人名下"""
    if user_id is None:
        return current.id if current else None
    if db.query(User.id).filter(User.id == user_id).first() is None:
        raise NotFoundError("下单用户不存在")
    return user_id


def _build_items(
    db: Session, items: list
) -> tuple[list[dict], Decimal, dict[int, tuple[GoodsSku, int]]]:
    """校验明细并生成快照

    返回 (入库行, 订单金额, {sku_id: (SKU 对象, 总数量)})，
    最后一个用来在建单时统一扣库存 —— 扣减集中在一处，好审也好回滚。

    库存用 with_for_update 加行锁（SELECT ... FOR UPDATE）：
        "读库存 -> 判断够不够 -> 扣减" 这三步之间如果被别人插进来扣一刀，
        两边都能读到"还剩 1 件"，结果卖出去 2 件（超卖）。
        加锁让这段时间里这一行只能被一个事务改。
    """
    goods_ids = {i.goods_id for i in items}
    goods_map = {
        g.id: g for g in db.query(Goods).filter(Goods.id.in_(goods_ids)).all()
    }

    # 第一遍：定 SKU、合并重复行
    # 同一 SKU 提交两次不能并排存两行 —— 库存要扣两次、小计却各算各的，
    # 对账时很难看出这是一件商品还是两件。这里按 sku 合并数量。
    merged: dict[tuple[int, int], int] = {}
    for item in items:
        goods = goods_map.get(item.goods_id)
        if goods is None:
            raise NotFoundError(f"商品（id={item.goods_id}）不存在")

        if item.sku_id is None:
            # 只有一个 SKU 的商品允许前端不传，省一次选择
            if len(goods.skus) != 1:
                raise BadRequestError(
                    f"「{goods.name}」有 {len(goods.skus)} 个规格，请指定具体规格（SKU）"
                )
            sku = goods.skus[0]
        else:
            sku = next((s for s in goods.skus if s.id == item.sku_id), None)
            if sku is None:
                raise BadRequestError(
                    f"规格（id={item.sku_id}）不属于「{goods.name}」，请重新选择"
                )

        key = (goods.id, sku.id)
        merged[key] = merged.get(key, 0) + item.quantity

    # 第二遍：锁 SKU 行、查库存、生成快照
    sku_ids = [key[1] for key in merged]
    locked = {
        s.id: s
        for s in db.query(GoodsSku)
        .filter(GoodsSku.id.in_(sku_ids))
        .order_by(GoodsSku.id)
        .populate_existing()
        .with_for_update()
        .all()
    }

    rows: list[dict] = []
    sku_qty: dict[int, tuple[GoodsSku, int]] = {}
    amount = Decimal("0.00")

    for (goods_id, sku_id), quantity in merged.items():
        goods = goods_map[goods_id]
        sku = locked.get(sku_id)
        if sku is None:
            raise BadRequestError(f"「{goods.name}」的规格已被删除，请重新选择")

        if quantity > int(sku.stock or 0):
            label = f"（{_spec_snapshot(sku)}）" if sku.specs else ""
            raise BadRequestError(
                f"「{goods.name}」{label}库存不足，只剩 {int(sku.stock or 0)} 件"
            )

        price = Decimal(sku.price or 0)
        amount += price * quantity
        rows.append(
            {
                "goods_id": goods.id,
                "sku_id": sku.id,
                "name": goods.name,            # 快照
                "spec": _spec_snapshot(sku),   # 快照
                "unit_price": price,           # 快照
                "quantity": quantity,
            }
        )
        sku_qty[sku.id] = (sku, quantity)

    return rows, amount.quantize(Decimal("0.01")), sku_qty


def _apply_stock(sku_qty: dict[int, tuple[GoodsSku, int]], sign: int) -> None:
    """按 sign 调整库存与销量

        sign = -1：下单。库存 -N、销量 +N
        sign = +1：退款/取消/删单。库存 +N、销量 -N

    库存和销量永远是反向的：卖出去一件，库存少一件、已售多一件。
    两者都兜一个 0 下限，历史脏数据不会把库存/销量写成负数。
    """
    for sku, quantity in sku_qty.values():
        sku.stock = max(0, int(sku.stock or 0) + sign * quantity)
        sku.sales = max(0, int(sku.sales or 0) - sign * quantity)


def _restore_from_order(db: Session, order: Order) -> None:
    """把一张订单占用的库存还回去（退款 / 取消 / 删单共用）"""
    sku_ids = [i.sku_id for i in order.items if i.sku_id]
    if not sku_ids:
        return
    skus = {s.id: s for s in db.query(GoodsSku).filter(GoodsSku.id.in_(sku_ids)).all()}
    for item in order.items:
        sku = skus.get(item.sku_id)
        if sku is None:          # 商品已被删，库存无处可还，跳过
            continue
        _apply_stock({sku.id: (sku, int(item.quantity or 0))}, sign=+1)


def _to_dict(order: Order) -> dict:
    return {
        "id": order.id,
        "order_no": order.order_no,
        "user_id": order.user_id,
        "amount": float(order.amount or 0),
        "status": order.status,
        "status_label": STATUS_LABEL.get(order.status, order.status),
        "payment_method": order.payment_method,
        "payment_label": PAYMENT_LABEL.get(order.payment_method or "", ""),
        "paid_at": order.paid_at,
        "remark": order.remark,
        "receiver_name": order.receiver_name,
        "address": order.address,
        "item_count": order.item_count,
        "total_quantity": order.total_quantity,
        # 列表页要显示"买了什么"，但订单列表只带主表。明细本来就因为
        # lazy="selectin" 一次 IN 全捞出来了，这里顺手取前两个名字，
        # 不用为了一个标题再去 JOIN 商品表。
        "item_names": [i.name for i in order.items[:2]],
        "created_at": order.created_at,
        "updated_at": order.updated_at,
    }


def _to_detail(order: Order) -> dict:
    data = _to_dict(order)
    data["items"] = [
        {
            "id": i.id,
            "goods_id": i.goods_id,
            "sku_id": i.sku_id,
            "name": i.name,
            "spec": i.spec or "",
            "unit_price": float(i.unit_price or 0),
            "quantity": i.quantity,
            "subtotal": float(i.subtotal),
        }
        for i in order.items
    ]
    return data


def _get(db: Session, order_id: int) -> Order:
    order = db.query(Order).filter(Order.id == order_id).first()
    if order is None:
        raise NotFoundError("订单不存在")
    return order


def options() -> dict:
    """状态 / 支付方式 / 流转表，给前端下拉用"""
    return {
        "statuses": [
            {"value": value, "label": label} for value, label in STATUS_LABEL.items()
        ],
        "payments": [
            {"value": "balance", "label": PAYMENT_LABEL["balance"]},
            {"value": None, "label": "未支付"},
        ],
        "transitions": {k: list(v.keys()) for k, v in TRANSITIONS.items()},
    }
# ==================== 查 ====================

def get_order(db: Session, order_id: int) -> dict:
    return _to_detail(_get(db, order_id))


def list_orders(
    db: Session,
    *,
    page: int = 1,
    limit: int = 10,
    keyword: str | None = None,
    status: str | None = None,
) -> tuple[int, list[dict]]:
    """后台分页查询，返回 (总数, 当前页)

    keyword 同时匹配订单号和收货人：
        客服接电话只会拿到"我的订单号是 YD2026..."或者"我叫张三"，
        至于是哪一单，两个都能搜到最省事。
    """
    query = db.query(Order)

    if keyword and keyword.strip():
        kw = f"%{keyword.strip()}%"
        query = query.filter(
            or_(Order.order_no.ilike(kw), Order.receiver_name.ilike(kw))
        )
    status = _check_status(status)
    if status:
        query = query.filter(Order.status == status)

    total = query.count()
    rows = (
        query.order_by(Order.created_at.desc(), Order.id.desc())
        .offset((page - 1) * limit)
        .limit(limit)
        .all()
    )
    return total, [_to_dict(o) for o in rows]


# ==================== 增 ====================

def create(db: Session, data: OrderCreate, current: User | None = None) -> dict:
    """补录一笔订单：算金额、抄快照、扣库存，一个事务里做完"""
    receiver = _require_text(data.receiver_name, "收货人", 50)
    address = _require_text(data.address, "收货地址", 255)

    rows, amount, sku_qty = _build_items(db, data.items)

    order = Order(
        order_no=_gen_order_no(db),
        user_id=_resolve_user(db, data.user_id, current),
        amount=amount,
        # 新建的订单一律从「待发货」开始，状态不能由调用方指定 ——
        # 否则可以一建单就写「已完成」，绕过发货和收货两个环节
        status=DEFAULT_STATUS,
        payment_method=data.payment_method,
        receiver_name=receiver,
        address=address,
    )
    for row in rows:
        order.items.append(OrderItem(**row))

    _apply_stock(sku_qty, sign=-1)

    try:
        db.add(order)
        db.commit()
    except Exception:
        db.rollback()      # 扣了库存但订单没落库 = 平白少货，必须整笔回滚
        raise
    db.refresh(order)
    return _to_detail(order)


# ==================== 改 ====================

def update_receiver(db: Session, order_id: int, data: OrderUpdate) -> dict:
    """改收货信息：只有发货前能改"""
    order = _get(db, order_id)

    payload = data.model_dump(exclude_unset=True)
    if not payload:
        raise BadRequestError("没有要修改的内容")

    for field, label, max_len in (
        ("receiver_name", "收货人", 50),
        ("address", "收货地址", 255),
    ):
        if field in payload:
            payload[field] = _require_text(payload[field], label, max_len)

    if order.status != "pending_ship":
        raise BadRequestError(
            f"订单当前是「{STATUS_LABEL[order.status]}」，已经发货了，"
            f"不能再改收货信息；要改请让用户联系快递改派"
        )

    for field, value in payload.items():
        setattr(order, field, value.strip())
    db.commit()
    db.refresh(order)
    return _to_detail(order)


def _transition(db: Session, order_id: int, target: str, action: str) -> dict:
    """状态流转的唯一入口：查表判断能不能走，能走才动库存"""
    order = _get(db, order_id)
    allowed = TRANSITIONS.get(order.status, {})

    if target not in allowed:
        # 这句报错要能回答客服的"为什么点不动"：当前是什么状态、这单能不能这么操作
        raise BadRequestError(
            f"「{STATUS_LABEL.get(order.status, order.status)}」的订单不能{action}"
        )

    # 退款/取消 = 交易撤销，货退回来了，库存和销量都要还原
    if target in ("refunded", "cancelled"):
        _restore_from_order(db, order)

    order.status = target
    db.commit()
    db.refresh(order)
    return _to_detail(order)


def ship(db: Session, order_id: int) -> dict:
    """发货：待发货 -> 待收货"""
    return _transition(db, order_id, "pending_receive", "发货")


def receive(db: Session, order_id: int) -> dict:
    """确认收货：待收货 -> 已完成（后台代客确认）"""
    return _transition(db, order_id, "completed", "确认收货")


def refund(db: Session, order_id: int) -> dict:
    """退款：待发货 / 待收货 -> 已退款，库存还回去

    已完成的订单不在这里退 —— 货已经签收了，属于售后流程，
    要退货入库、可能还要扣折旧，不是点一下就完事。
    """
    return _transition(db, order_id, "refunded", "退款")


def cancel(db: Session, order_id: int) -> dict:
    """取消：只有未发货的订单能取消"""
    return _transition(db, order_id, "cancelled", "取消")


# ==================== 删 ====================

def remove(db: Session, order_id: int) -> dict:
    """删单：连带删掉明细

    只有还占着库存的订单才还库存 —— 已退款/已取消的在流转时已经还过，
    这里再还一次就会凭空多出库存。这就是为什么用 STOCK_OCCUPIED 判断而不是无脑还原。
    """
    order = _get(db, order_id)
    order_no, status = order.order_no, order.status
    returned = status in STOCK_OCCUPIED

    if returned:
        _restore_from_order(db, order)

    db.delete(order)
    db.commit()
    return {
        "message": "删除成功",
        "id": order_id,
        "order_no": order_no,
        "status": status,
        "stock_returned": returned,
    }


# ==================== 前台：用户自己的订单 ====================
#
# 和上面那一半的区别只有一个：**所有入口都先按 user_id 过滤**。
# 后台是按 id 直接取（管理员看全库），前台只能碰自己的单 ——
# 别人的订单号一律 404，不回 403（403 等于承认"这单存在，只是不是你的"）。


@dataclass
class CheckoutLine:
    """结算明细的最小结构

    只给 `_build_items()` 用，它只读 goods_id / sku_id / quantity 三个属性。
    购物车行（Cart）能满足，但把它们直接传进去会让 `_build_items` 依赖购物车模型，
    结算想接"立即购买"（没有购物车行）时就卡住了。用一个中立的小结构隔开。
    """

    goods_id: int
    sku_id: int | None
    quantity: int


def _get_mine(db: Session, current: User, order_no: str) -> Order:
    """按订单号取自己的订单；不是自己的当不存在"""
    order = db.query(Order).filter(Order.order_no == order_no).first()
    if order is None or order.user_id != current.id:
        raise NotFoundError("订单不存在")
    return order


def list_mine(
    db: Session,
    current: User,
    *,
    page: int = 1,
    limit: int = 10,
    status: str | None = None,
) -> tuple[int, list[dict]]:
    """我的订单：按状态筛 + 按下单时间倒序

    status 传 "all" 或空 = 全部。这里多认一个 all，是因为前台的状态页签里
    「全部」是一个显式选项，让前端把它翻译成"不传参数"容易漏。
    """
    query = db.query(Order).filter(Order.user_id == current.id)
    if status and status != "all":
        status = _check_status(status)
        if status:
            query = query.filter(Order.status == status)

    total = query.count()
    rows = (
        query.order_by(Order.created_at.desc(), Order.id.desc())
        .offset((page - 1) * limit)
        .limit(limit)
        .all()
    )
    return total, [_to_dict(o) for o in rows]


def get_mine(db: Session, current: User, order_no: str) -> dict:
    return _to_detail(_get_mine(db, current, order_no))


def count_by_status(db: Session, current: User) -> dict:
    """会员中心首页的角标：每种状态各有几单

    一次 GROUP BY 拿完，不要在前端循环发请求 ——
    五个角标就是五个请求，用户一进个人中心首页能看到五条并发。
    """
    rows = (
        db.query(Order.status, func.count(Order.id))
        .filter(Order.user_id == current.id)
        .group_by(Order.status)
        .all()
    )
    counts = {status: int(n) for status, n in rows}
    return {
        "total": sum(counts.values()),
        **{key: counts.get(key, 0) for key in STATUS_LABEL},
    }


def create_from_cart(
    db: Session, current: User, data: CheckoutIn
) -> dict:
    """从购物车结算下单 —— 前台唯一的下单入口

    一整个事务里做完五件事：
        1. 地址必须是自己的（顺带把省市区拼成快照文本）
        2. 挑出要结算的购物车行，再校验一遍（价格/库存/上下架都可能已经变了）
        3. 算金额、抄快照、扣库存（复用后台那套 `_build_items`）
        4. 生成订单，状态 = 待付款
        5. 删掉已下单的那几行购物车

    为什么下单就扣库存、而不是付款后才扣：
        用户从下单到付款可能隔几分钟到几十分钟。这段时间里如果不占库存，
        别人就能把这件最后一件买走，他付完款发现没货 —— 超卖。
        代价是「下了单不付款」会占着库存，所以待付款的订单支持取消（取消即还库存）。

    为什么结算的是购物车行而不是前端传的商品列表：
        购物车行有 id，能精确对应"我要买这一行"；前端传商品列表就等于
        让客户端自由组合 SKU 和数量，价格、库存、上下架的校验全得重做一遍，
        而且没法把已下单的行从购物车里删掉（不知道删哪几行）。
    """
    address = address_service.get_own(db, current, data.address_id)

    rows = cart_service.collect_for_checkout(db, current, data.cart_ids)
    lines = [
        CheckoutLine(goods_id=r["goods_id"], sku_id=r["sku_id"], quantity=r["quantity"])
        for r in rows
    ]

    item_rows, amount, sku_qty = _build_items(db, lines)

    try:
        order = create_pending_in_transaction(db, current, address, item_rows, amount, sku_qty, rows, data.remark)
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(order)
    return _to_detail(order)


def create_pending_in_transaction(db, current, address, item_rows, amount, sku_qty, cart_rows=(), remark=None):
    """订单及库存变更由调用方与幂等记录在同一事务中提交。"""
    order = Order(
        order_no=_gen_order_no(db), user_id=current.id, amount=amount,
        status=USER_CHECKOUT_STATUS, payment_method=None,
        receiver_name=address.receiver, address=address.full_address[:255],
        remark=(remark or "").strip() or None,
    )
    for row in item_rows:
        order.items.append(OrderItem(**row))
    _apply_stock(sku_qty, sign=-1)
    for row in cart_rows:
        item = db.query(Cart).filter(Cart.id == row["cart_id"], Cart.user_id == current.id).first()
        if item is not None:
            db.delete(item)
    db.add(order)
    db.flush()
    return order


def pay(db: Session, current: User, order_no: str, method: str = "balance") -> dict:
    """支付：按 method 分流到余额 / 支付宝两条路

    两条路都先做同一件事：取自己的订单 + 校验状态必须是「待付款」。

    · balance（余额）：锁用户行、查余额、够就扣、状态转待发货 —— 同步完成。
    · alipay（支付宝）：只生成跳转参数（带签名的 pay_url），**不改状态、不扣款**。
      付没付成功要等用户付完款、支付宝把浏览器跳回 return_url，
      再验签 + 查单 + 改状态（见 payment_service.handle_return）。
    """
    order = _get_mine(db, current, order_no)
    if order.status != USER_CHECKOUT_STATUS:
        raise BadRequestError(
            f"订单当前是「{STATUS_LABEL.get(order.status, order.status)}」，不能支付"
        )

    if method == "alipay":
        # 支付宝分支：只发跳转参数，付没付成功等 return 回跳回来验签 + 查单确认
        return payment_service.create_alipay_payment(order)

    if method != "balance":
        raise BadRequestError("未知的支付方式")

    # 余额扣款：with_for_update 锁用户行再读写。
    # 不锁的话，"查余额 → 判断够不够 → 扣款" 这三步之间插进来第二个请求，
    # 两边都读到「余额够」，结果扣成负数（花 100 块买了 200 块的东西）。
    user = db.query(User).filter(User.id == current.id).with_for_update().first()
    amount = Decimal(order.amount or 0)
    balance = Decimal(user.balance or 0)
    if balance < amount:
        raise BadRequestError(
            f"余额不足：还差 {amount - balance:.2f} 元，请先充值"
        )

    user.balance = balance - amount
    order.payment_method = "balance"
    order.status = "pending_ship"     # 支付即离开待付款，进入待发货
    order.paid_at = datetime.now()

    db.commit()
    db.refresh(order)
    return {
        **_to_detail(order),
        "balance_after": float(user.balance),
    }


def cancel_mine(db: Session, current: User, order_no: str) -> dict:
    """取消我的订单：只有「待付款」能取消

    已付款的要走退款（后台操作），不能自己点取消 —— 钱已经收了，
    直接改状态等于把钱吞了。这条边在 TRANSITIONS 里写死了。
    """
    order = _get_mine(db, current, order_no)
    if order.status != USER_CHECKOUT_STATUS:
        raise BadRequestError(
            f"「{STATUS_LABEL.get(order.status, order.status)}」的订单不能取消，"
            f"已付款的订单请联系客服退款"
        )
    return _transition(db, order.id, "cancelled", "取消")


def receive_mine(db: Session, current: User, order_no: str) -> dict:
    """确认收货：待收货 -> 已完成"""
    order = _get_mine(db, current, order_no)
    return _transition(db, order.id, "completed", "确认收货")
