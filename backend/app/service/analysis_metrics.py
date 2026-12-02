"""经营分析的三个固定查询 —— 模型不碰这里

分工：
    analysis_metrics.py（本文件）  算出「是多少」     纯 SQL，无 LLM
    analysis_agent_service.py      说出「说明了什么」 单次 LLM 读这些数字

为什么把查询独立成一层、并且**不让分析师自己调工具**：
    经营分析最怕的不是话说得不好，是数字对不上。看板已经有一套口径
    （VALID_STATUS、补零、Decimal 聚合），分析报告如果自己再算一遍，
    同一个"近 7 日 GMV"会在两个页面差几十块，运营立刻不信这个功能。
    所以指标全部复用看板常量，且**先查完再进图** —— 模型只负责解读。

三条口径约定（照抄看板，不另立标准）：
    1. 成交只算 VALID_STATUS（待发货/待收货/已完成）。退款、取消不是业绩。
    2. 区间是半开区间 [start 00:00, end+1 00:00)，能吃索引，边界不重不漏。
    3. 金额一律在库里 SUM（Decimal），出参再 round 成 float。

一个必须说清的数据限制（会写进报告）：
    项目没有埋点表，没有 PV/UV。cart 是"临时意图"表 —— 下单时会删掉对应行，
    所以「加购人数」只会比下单人数少，**不能**当漏斗第一段用（会倒挂）。
    因此主漏斗走订单履约链路：下单 → 支付 → 成交 → 完成，四段同源同 cohort。
    加购/收藏作为"意向指标"单独给，不参与转化率计算。
"""
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.models.cart import Cart
from app.models.categories import Category
from app.models.favorite import Favorite
from app.models.goods import Goods, GoodsSku
from app.models.orders import Order, OrderItem
from app.service.dashboard_service import LOW_STOCK_THRESHOLD, VALID_STATUS

# 趋势最多画 31 天（接口 days 上限也是 30）。再多柱子挤成一片，没有阅读价值
MAX_TREND_DAYS = 31

# 热销/滞销各列几条。分析报告是给人读的，超过 10 条就变成表格搬运
TOP_N = 10

# 滞销候选最多取 50 个进内存再算库存，避免一次性 load 全部商品
STALE_SCAN_LIMIT = 50


# ==================== 区间与格式化 ====================

def _day_start(d: date) -> datetime:
    return datetime.combine(d, time.min)


def _bound(start: date, end: date) -> tuple[datetime, datetime]:
    """[start 00:00, end+1 00:00) —— 与看板同一套半开区间"""
    return _day_start(start), _day_start(end) + timedelta(days=1)


def _r2(value) -> float:
    return float(Decimal(str(value or 0)).quantize(Decimal("0.01")))


def _pct(part: int, whole: int) -> float:
    """转化率（百分比，1 位小数）。分母为 0 时给 0，不给 None —— 页面不用再判空"""
    if not whole:
        return 0.0
    return round(part * 100.0 / whole, 1)


def _ratio(now: float, before: float) -> float | None:
    """环比。基期为 0 时返回 None：从 0 涨到 100 是"无穷大"，不能编一个百分比"""
    if not before:
        return None
    return round((now - before) * 100.0 / before, 1)


def resolve_range(days: int | None, start: date | None,
                  end: date | None) -> tuple[date, date]:
    """定区间。三种传法只允许两种：只给 days，或 start/end 都给。

    不给 days 也不给 start/end 就默认近 7 天 —— 分析总得有个窗口，
    报错反而让调用方多写一行。
    """
    if start and end:
        if start > end:
            raise ValueError("开始日期不能晚于结束日期")
        span = (end - start).days + 1
        if span > 366:
            raise ValueError("一次最多分析 366 天")
        return start, end
    if start or end:
        raise ValueError("start 和 end 必须同时提供")
    days = int(days or 7)
    if days < 1 or days > 90:
        raise ValueError("days 必须在 1~90 之间")
    end = date.today()
    return end - timedelta(days=days - 1), end


# ==================== 销售 ====================

def _agg(db: Session, start: datetime, end: datetime) -> tuple[Decimal, int]:
    """区间内成交额与单量。一条 SQL 同时取 SUM 与 COUNT —— 分两条查，
    中间进来一单就会出现"6 单但只有 5 单的钱"。"""
    amount, count = (
        db.query(func.coalesce(func.sum(Order.amount), 0), func.count(Order.id))
        .filter(Order.status.in_(VALID_STATUS), Order.created_at >= start, Order.created_at < end)
        .one()
    )
    return Decimal(str(amount or 0)), int(count or 0)


def _daily_trend(db: Session, start: date, end: date) -> list[dict]:
    """逐日成交额，缺的那天补 0（不补零横轴会少几天，看着像天天都卖得好）"""
    begin, finish = _bound(start, end)
    rows = (
        db.query(func.date(Order.created_at).label("day"),
                 func.coalesce(func.sum(Order.amount), 0).label("amount"),
                 func.count(Order.id).label("orders"))
        .filter(Order.status.in_(VALID_STATUS), Order.created_at >= begin, Order.created_at < finish)
        .group_by(func.date(Order.created_at))
        .all()
    )
    bucket = {row.day: (Decimal(str(row.amount or 0)), int(row.orders or 0)) for row in rows}
    points = []
    day = start
    while day <= end and len(points) < MAX_TREND_DAYS:
        amount, orders = bucket.get(day, (Decimal("0.00"), 0))
        points.append({"date": day.isoformat(), "amount": _r2(amount), "orders": orders})
        day += timedelta(days=1)
    return points


def sales_metrics(db: Session, start: date, end: date) -> dict:
    """销售指标：成交额、单量、客单价、环比、退款/取消、待付款、逐日趋势"""
    begin, finish = _bound(start, end)
    gmv, orders = _agg(db, begin, finish)

    span = (end - start).days + 1
    prev_begin, prev_finish = _bound(start - timedelta(days=span), start - timedelta(days=1))
    prev_gmv, prev_orders = _agg(db, prev_begin, prev_finish)

    # 退款/取消：这段时间**下单**但最终没成交的，代表损失的机会与售后压力
    lost = (
        db.query(func.count(Order.id), func.coalesce(func.sum(Order.amount), 0))
        .filter(Order.status.in_(("refunded", "cancelled")),
                Order.created_at >= begin, Order.created_at < finish)
        .one()
    )
    pending_pay = int(
        db.query(func.count(Order.id))
        .filter(Order.status == "pending_pay", Order.created_at >= begin, Order.created_at < finish)
        .scalar() or 0
    )

    return {
        "period": {"start": start.isoformat(), "end": end.isoformat(), "days": span},
        "gmv": _r2(gmv),
        "orders": orders,
        "aov": _r2(gmv / orders) if orders else 0.0,
        "prev": {"gmv": _r2(prev_gmv), "orders": prev_orders},
        "gmv_delta": _ratio(_r2(gmv), _r2(prev_gmv)),
        "orders_delta": _ratio(orders, prev_orders),
        "refund_cancel": {"orders": int(lost[0] or 0), "amount": _r2(lost[1])},
        "pending_pay": pending_pay,
        "trend": _daily_trend(db, start, end),
    }


# ==================== 漏斗 ====================

# 主漏斗四段，口径写在每一段的注释里（写代码时想清楚，比写在报告里更管用）
FUNNEL_STEPS = (
    ("created", "下单"),
    ("paid", "支付成功"),
    ("valid", "成交（待发货及以后）"),
    ("completed", "完成"),
)


def funnel_metrics(db: Session, start: date, end: date) -> dict:
    """订单履约漏斗。四段用同一个 cohort（这段时间下的单），不会出现分子分母不对齐"""
    begin, finish = _bound(start, end)
    base = db.query(func.count(Order.id)).filter(
        Order.created_at >= begin, Order.created_at < finish)

    created = int(base.scalar() or 0)
    # 支付段取「有付款时间 **或** 状态已过付款关」的并集。
    # 只按 paid_at 数会在历史/演示数据上倒挂 —— 那些单是直接置成"待发货"的，
    # paid_at 是空的。而 status 进到待发货及以后，业务上一定已付过款。
    paid = int(base.filter(or_(Order.paid_at.isnot(None),
                               Order.status.in_(VALID_STATUS))).scalar() or 0)
    valid = int(base.filter(Order.status.in_(VALID_STATUS)).scalar() or 0)
    completed = int(base.filter(Order.status == "completed").scalar() or 0)
    refunded = int(base.filter(Order.status.in_(("refunded", "cancelled"))).scalar() or 0)

    counts = {"created": created, "paid": paid, "valid": valid, "completed": completed}
    steps = []
    max_drop_key, max_drop_value = None, -1.0
    for idx, (key, label) in enumerate(FUNNEL_STEPS):
        prev = FUNNEL_STEPS[idx - 1][0] if idx else None
        step_rate = 100.0 if prev is None else _pct(counts[key], counts[prev])
        dropped = 0 if prev is None else counts[prev] - counts[key]
        drop_rate = 0.0 if prev is None else round(100.0 - step_rate, 1)
        steps.append({
            "key": key, "label": label, "count": counts[key],
            "step_rate": step_rate,          # 相对上一段
            "overall_rate": _pct(counts[key], created),   # 相对下单
            "dropped": dropped, "drop_rate": drop_rate,
        })
        if prev is not None and drop_rate > max_drop_value:
            max_drop_key, max_drop_value = key, drop_rate

    # 意向指标：只做参考，不参与转化率（见文件头关于 cart 的说明）
    intent_cart = int(
        db.query(func.count(Cart.id)).filter(Cart.created_at >= begin, Cart.created_at < finish)
        .scalar() or 0
    )
    intent_fav = int(
        db.query(func.count(Favorite.id))
        .filter(Favorite.created_at >= begin, Favorite.created_at < finish).scalar() or 0
    )

    return {
        "period": {"start": start.isoformat(), "end": end.isoformat()},
        "steps": steps,
        "refund_cancel": refunded,
        # 退款率由代码算好：让模型自己拿 refunded/created 做除法，它会把分母换成"成交单量"
        "refund_cancel_rate": _pct(refunded, created),
        "max_drop": max_drop_key,
        "max_drop_rate": round(max_drop_value, 1) if max_drop_key else 0.0,
        "intent": {"cart_users": intent_cart, "favorite_users": intent_fav},
        "limitation": "无埋点数据，不含浏览/曝光；加购会随下单删除，仅作意向参考",
    }


# ==================== 商品 ====================

def _top_goods(db: Session, begin: datetime, finish: datetime) -> list[dict]:
    """热销 Top N。按 OrderItem.name 快照分组（理由同看板：goods_id 会变 NULL）"""
    rows = (
        db.query(OrderItem.name.label("name"),
                 func.sum(OrderItem.quantity).label("quantity"),
                 func.sum(OrderItem.unit_price * OrderItem.quantity).label("amount"))
        .join(Order, Order.id == OrderItem.order_id)
        .filter(Order.status.in_(VALID_STATUS), Order.created_at >= begin, Order.created_at < finish)
        .group_by(OrderItem.name)
        .order_by(func.sum(OrderItem.quantity).desc())
        .limit(TOP_N)
        .all()
    )
    return [{"name": r.name, "quantity": int(r.quantity or 0), "amount": _r2(r.amount)} for r in rows]


def _category_split(db: Session, begin: datetime, finish: datetime) -> list[dict]:
    """分类销售占比。按商品当前所属分类归集，商品已删的归到「已删除商品」"""
    rows = (
        db.query(func.coalesce(Category.name, "已删除商品").label("category"),
                 func.sum(OrderItem.unit_price * OrderItem.quantity).label("amount"),
                 func.sum(OrderItem.quantity).label("quantity"))
        .join(Order, Order.id == OrderItem.order_id)
        .outerjoin(Goods, Goods.id == OrderItem.goods_id)
        .outerjoin(Category, Category.id == Goods.category_id)
        .filter(Order.status.in_(VALID_STATUS), Order.created_at >= begin, Order.created_at < finish)
        .group_by(func.coalesce(Category.name, "已删除商品"))
        .order_by(func.sum(OrderItem.unit_price * OrderItem.quantity).desc())
        .limit(8)
        .all()
    )
    total = sum(Decimal(str(r.amount or 0)) for r in rows)
    return [{
        "category": r.category,
        "amount": _r2(r.amount),
        "quantity": int(r.quantity or 0),
        "share": round(_r2(r.amount) * 100.0 / _r2(total), 1) if _r2(total) else 0.0,
    } for r in rows]


def _low_stock(db: Session) -> dict:
    """库存告急。两个口径必须分开给，否则模型会把它们混成一句话说错：

        sku_count   单个 SKU 的库存 ≤ 阈值（可能是某款商品的某个冷门尺码）
        goods       整款商品所有 SKU 合计 ≤ 阈值（这才是"这款快没了"）
    """
    sku_count = int(
        db.query(func.count(GoodsSku.id))
        .filter(GoodsSku.stock <= LOW_STOCK_THRESHOLD).scalar() or 0
    )
    rows = (
        db.query(Goods.id, Goods.name, func.sum(GoodsSku.stock).label("stock"))
        .join(GoodsSku, GoodsSku.goods_id == Goods.id)
        .filter(Goods.is_on_sale.is_(True))
        .group_by(Goods.id, Goods.name)
        .having(func.sum(GoodsSku.stock) <= LOW_STOCK_THRESHOLD)
        .order_by(func.sum(GoodsSku.stock).asc())
        .limit(5)
        .all()
    )
    return {
        "threshold": LOW_STOCK_THRESHOLD,
        "sku_count": sku_count,
        "goods_count": len(rows),
        "goods": [{"id": r.id, "name": r.name, "stock": int(r.stock or 0)} for r in rows],
        "note": "sku_count 指单个 SKU 库存不足；goods 指整款商品合计库存不足",
    }


def _stale_goods(db: Session, begin: datetime, finish: datetime) -> list[dict]:
    """滞销：在售、有库存、但这段区间一件没卖出去

    先按"区间内无销量"筛出候选（子查询），再算库存和上架时间。
    注意是"区间内无销量"，不是"从来没卖过" —— 分析要回答的是这段时间卖不动，
    不代表这货一直是滞销品。
    """
    sold = (
        db.query(OrderItem.goods_id)
        .join(Order, Order.id == OrderItem.order_id)
        .filter(Order.status.in_(VALID_STATUS), Order.created_at >= begin,
                Order.created_at < finish, OrderItem.goods_id.isnot(None))
        .subquery()
    )
    stock = (
        db.query(GoodsSku.goods_id.label("gid"), func.sum(GoodsSku.stock).label("stock"))
        .group_by(GoodsSku.goods_id)
        .subquery()
    )
    rows = (
        db.query(Goods.id, Goods.name, func.coalesce(stock.c.stock, 0).label("stock"))
        .outerjoin(stock, stock.c.gid == Goods.id)
        .filter(Goods.is_on_sale.is_(True), Goods.id.notin_(db.query(sold.c.goods_id)))
        .filter(func.coalesce(stock.c.stock, 0) > 0)
        .order_by(func.coalesce(stock.c.stock, 0).desc())
        .limit(STALE_SCAN_LIMIT)
        .all()
    )
    return [{"id": r.id, "name": r.name, "stock": int(r.stock or 0)} for r in rows[:TOP_N]]


def goods_metrics(db: Session, start: date, end: date) -> dict:
    """商品指标：热销、分类占比、库存告急、滞销、在售/售罄概况"""
    begin, finish = _bound(start, end)
    on_sale = int(db.query(func.count(Goods.id)).filter(Goods.is_on_sale.is_(True)).scalar() or 0)

    # 售罄商品数：所有 SKU 库存都为 0（按商品聚合后判断，不能按 SKU 数）
    stock_rows = (
        db.query(GoodsSku.goods_id, func.sum(GoodsSku.stock).label("stock"))
        .group_by(GoodsSku.goods_id).all()
    )
    sold_out = sum(1 for r in stock_rows if int(r.stock or 0) <= 0)

    return {
        "period": {"start": start.isoformat(), "end": end.isoformat()},
        "on_sale": on_sale,
        "sold_out": sold_out,
        "top": _top_goods(db, begin, finish),
        "category_split": _category_split(db, begin, finish),
        "low_stock": _low_stock(db),
        "stale": _stale_goods(db, begin, finish),
    }


# ==================== 一次查完（进图用） ====================

def collect(db: Session, start: date, end: date) -> dict:
    """三个角色要的指标一次性查好，进图前完成 —— 图里不再碰数据库"""
    return {
        "sales": sales_metrics(db, start, end),
        "funnel": funnel_metrics(db, start, end),
        "goods": goods_metrics(db, start, end),
        "range": {"start": start.isoformat(), "end": end.isoformat(),
                  "days": (end - start).days + 1},
    }
