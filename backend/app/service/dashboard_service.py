"""看板（运营工作台）的统计口径

看板最容易出错的不是画图，是「这个数从哪来、算不算」。同一个问题有十几种答法，
页面每次自己加加减减，就会出现"顶部累计 248.80、底部图表加起来 168.90"这种事。
所以口径全部定在这里，页面只负责显示：

    1. 退款 / 取消的订单不算成交
       它们钱没进账（甚至已经退回去），算进 GMV 就是虚报业绩。
       而且必须"今日"和"累计"用同一套状态，否则两个数不可比。

    2. 一天的边界是 [今天 00:00, 明天 00:00) 半开区间
       用 >= start AND < end，不用 date(created_at) = 今天：
       前者能吃到 created_at 上的索引，后者要把每行日期算出来再比，用不上索引。
       半开区间还有个好处：23:59:59.999 这种临界值不会漏也不会重复算进两天。

    3. 近 7 日趋势要**补零**
       SQL 分组只会返回"有订单的那几天"。直接把结果丢给图表，横轴就会
       少了 3 天、柱子挤在一起，看起来像"天天都卖得很好"。
       所以先按日期建 7 个桶，没成交的那天就是 0。

    4. 用户数只算普通用户
       管理员是店员不是客户。把 admin 算进去，指标会随"我们又招了个人"跳动。

    5. 金额一律 Decimal 在库里算，出接口时再转 float
       浮点数做 SUM 会攒出 0.01 的误差，财务对账能被这点误差磨一天。

不 import fastapi，不抛 HTTPException —— 和别的 service 一样只写规则。
"""
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.goods import GoodsSku
from app.models.orders import Order, OrderItem
from app.models.users import User
from app.service import order_service

# 算作"成交"的状态。
# 刻意不写死成"排除 refunded/cancelled"，而是正向列出有效状态 ——
# 以后加一个"待付款"之类的新状态，它会自动被排除（不会被误算成收入），
# 反过来写排除法就会悄悄把它算进去。
VALID_STATUS = ("pending_ship", "pending_receive", "completed")

# 库存 <= 这个数就算告急。5 是拍出来的：一件商品一个 SKU 卖到只剩个位数，
# 运营就该打电话催货了。
LOW_STOCK_THRESHOLD = 5

# 待办一次最多列几条。写死在这里是防止以后往里塞十几项，
# 把右边那栏撑得比图表还高。
MAX_TODO = 3


# ==================== 内部工具 ====================

def _day_start(d: date) -> datetime:
    """某天的 00:00:00"""
    return datetime.combine(d, time.min)


def _round2(value) -> float:
    return float(Decimal(str(value or 0)).quantize(Decimal("0.01")))


def _agg(
    db: Session, start: datetime | None = None, end: datetime | None = None
) -> tuple[Decimal, int]:
    """区间内的成交额与订单数，返回 (金额, 单数)

    start / end 都为 None 就是全时段（累计口径）。
    一次查询同时取 SUM 和 COUNT：两条 SQL 之间如果有新订单进来，
    金额和单数就会来自两个时刻，出现"6 单但只有 5 单的钱"。
    """
    query = db.query(
        func.coalesce(func.sum(Order.amount), 0),
        func.count(Order.id),
    ).filter(Order.status.in_(VALID_STATUS))

    if start is not None:
        query = query.filter(Order.created_at >= start)
    if end is not None:
        query = query.filter(Order.created_at < end)

    amount, count = query.one()
    return Decimal(str(amount or 0)), int(count or 0)


def _trend(db: Session, today: date, days: int) -> list[dict]:
    """近 N 日逐日成交额，缺的那几天补 0"""
    start = _day_start(today - timedelta(days=days - 1))
    end = _day_start(today) + timedelta(days=1)

    rows = (
        db.query(
            func.date(Order.created_at).label("day"),
            func.coalesce(func.sum(Order.amount), 0).label("amount"),
            func.count(Order.id).label("orders"),
        )
        .filter(
            Order.status.in_(VALID_STATUS),
            Order.created_at >= start,
            Order.created_at < end,
        )
        # 按函数分组：Postgres 里等价于 GROUP BY date(created_at)，
        # 每天一行，不用把明细全捞到 Python 里再聚合。
        .group_by(func.date(Order.created_at))
        .all()
    )

    bucket = {
        row.day: (Decimal(str(row.amount or 0)), int(row.orders or 0))
        for row in rows
    }

    points = []
    for i in range(days):
        day = today - timedelta(days=days - 1 - i)
        amount, orders = bucket.get(day, (Decimal("0.00"), 0))
        points.append({"date": day, "amount": _round2(amount), "orders": orders})
    return points


def _count_status(db: Session, status: str) -> int:
    return int(
        db.query(func.count(Order.id)).filter(Order.status == status).scalar() or 0
    )


def _todo(db: Session) -> list[dict]:
    """待办：只列"运营今天必须处理"的事

    不放"今日新增用户"这种纯信息量指标 —— 待办的价值是"不做会有后果"，
    混进信息类指标，真正要处理的那几条反而被淹没。
    """
    low_stock = int(
        db.query(func.count(GoodsSku.id))
        .filter(GoodsSku.stock <= LOW_STOCK_THRESHOLD)
        .scalar()
        or 0
    )

    items = [
        {
            "key": "pending_ship",
            "label": "待发货订单",
            "count": _count_status(db, "pending_ship"),
            "hint": "客户已付款，等待出库",
            "href": "/admin/orders.html?status=pending_ship",
        },
        {
            "key": "pending_receive",
            "label": "待收货订单",
            "count": _count_status(db, "pending_receive"),
            "hint": "已出库，等待客户签收",
            "href": "/admin/orders.html?status=pending_receive",
        },
        {
            "key": "low_stock",
            "label": f"库存告急 SKU（≤{LOW_STOCK_THRESHOLD} 件）",
            "count": low_stock,
            "hint": "建议尽快补货",
            "href": "/admin/goods.html",
        },
    ]
    return items[:MAX_TODO]


def _top_goods(db: Session, start: datetime, limit: int = 5) -> list[dict]:
    """近 N 日热销商品

    按 OrderItem.name（**下单时的名字快照**）分组，不按 goods_id：
        · goods_id 在商品被删后会变 NULL，那些历史销量就全挤进"未知商品"一行
        · 商品改名后，用新名字统计等于把改名前的销量并进来，但当时卖的其实是旧款
    代价是同名不同款会被合并，对"卖得最好的是哪类货"这个用途来说可以接受。
    """
    rows = (
        db.query(
            OrderItem.name.label("name"),
            func.sum(OrderItem.quantity).label("quantity"),
            func.sum(OrderItem.unit_price * OrderItem.quantity).label("amount"),
        )
        .join(Order, Order.id == OrderItem.order_id)
        .filter(Order.status.in_(VALID_STATUS), Order.created_at >= start)
        .group_by(OrderItem.name)
        .order_by(func.sum(OrderItem.quantity).desc())
        .limit(limit)
        .all()
    )

    return [
        {
            "name": row.name,
            "quantity": int(row.quantity or 0),
            "amount": _round2(row.amount),
        }
        for row in rows
    ]


# ==================== 对外的唯一入口 ====================

def overview(db: Session, days: int = 7) -> dict:
    """看板首页一次性汇总

    days 只影响趋势图、热销榜；今日/累计/用户数与它无关，
    所以传 days=30 也还是"今日 GMV"。
    """
    today = date.today()
    today_start = _day_start(today)
    tomorrow_start = today_start + timedelta(days=1)
    yesterday_start = today_start - timedelta(days=1)

    today_amount, today_orders = _agg(db, today_start, tomorrow_start)
    yest_amount, yest_orders = _agg(db, yesterday_start, today_start)
    total_amount, total_orders = _agg(db)

    # 用户数：role='user' 才算客户，管理员是店员
    user_query = db.query(func.count(User.id)).filter(User.role == "user")
    user_count = int(user_query.scalar() or 0)
    new_users_today = int(
        user_query.filter(
            User.created_at >= today_start, User.created_at < tomorrow_start
        ).scalar()
        or 0
    )

    trend = _trend(db, today, days)

    return {
        "today": {
            "gmv": _round2(today_amount),
            "orders": today_orders,
            "yesterday_gmv": _round2(yest_amount),
            "yesterday_orders": yest_orders,
        },
        "total": {"gmv": _round2(total_amount), "orders": total_orders},
        "user_count": user_count,
        "new_users_today": new_users_today,
        "days": days,
        "trend": trend,
        "todo": _todo(db),
        # 最近 5 笔：直接复用订单列表的分页查询，排序/快照/状态标签都不另写一份
        "recent_orders": order_service.list_orders(db, page=1, limit=5)[1],
        "top_goods": _top_goods(db, _day_start(today - timedelta(days=days - 1))),
    }
