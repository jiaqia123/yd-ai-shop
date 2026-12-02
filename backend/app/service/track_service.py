"""埋点的上报清洗与统计口径

和 dashboard_service 同一条纪律：口径全部定在这里，页面只负责显示。

本文件的四个口径决定（写代码前先读，别凭感觉改）：

1. 「一天」按北京时间切，不是 UTC。
   库里 created_at 是 TIMESTAMPTZ（UTC 存储），直接 date(created_at) 会按
   数据库会话时区（UTC）分组，早上 8 点前的行为会被记到"昨天"。
   所以趋势分组用 timezone('Asia/Shanghai', created_at)，"今日"边界用
   带时区的 00:00（TZ_CN）。半开区间 [start, end) 的约定与看板一致。

2. 漏斗按 visitor_id 去重，且与订单表不是一回事。
   漏斗统计"做过这个动作的访客数"；orders 表是"当前状态快照"。
   两个数字有差异是正常的，不要为了对齐硬改。事件流只增不改，
   天然不会出现旧 cart 漏斗那种"加购 < 下单"的倒挂。

3. 上报是"尽力而为"：单条不合格丢弃并计数（永远 200），
   只有批量级错误（超过 20 条）才 400 —— 前端需要明确知道自己漏传了。

4. 去重窗口 5 秒：同一 visitor + 同一 event + 同一 path 只记一条。
   防的是路由重复渲染、按钮连点产生的重复事件；不上 Redis（量太小）。
   批量内的去重靠 autoflush：上一条 add 后同会话查询能看到它。

不 import fastapi，业务异常只抛 ServiceError。
"""
import json
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.goods import Goods
from app.models.track import EVENT_NAMES, TrackEvent
from app.schemas.track import EVENT_LABELS
from app.service.exceptions import BadRequestError

# 项目只服务国内，北京时间的 +8 直接写死；要国际化时再换 zoneinfo
TZ_CN = timezone(timedelta(hours=8))

# 趋势按本地天分组：timezone('Asia/Shanghai', timestamptz) -> 本地 naive 时间，
# 再 date() 取天。这是能吃到 created_at 索引的写法（对表达式分组仍需过滤范围，
# 范围条件走 ix_track_event_created，分组只在结果集上做）。
DAY_EXPR = func.date(func.timezone("Asia/Shanghai", TrackEvent.created_at))

MAX_BATCH = 20          # 单次批量上限，超过 400 而不是截断
MAX_PROPS_BYTES = 2048  # 单条 props 上限，防止把整个商品详情塞进来
DEDUP_WINDOW = timedelta(seconds=5)

# 漏斗四级（决策：第一级用「浏览商品」，不用首页 PV 当分母 —— 刷首页的人会把转化率稀释到没法看）
FUNNEL_STEPS = (
    ("goods_view", "浏览商品"),
    ("add_to_cart", "加购"),
    ("order_create", "下单"),
    ("pay_success", "支付"),
)


# ==================== 上报 ====================

def ingest(db: Session, events, user_id: int | None, ua: str) -> tuple[int, int]:
    """清洗一批事件并落库，返回 (accepted, dropped)

    逐条判断而不是整批拒绝：一条脏数据不该连累同一批里的 19 条好数据。
    """
    if not events:
        raise BadRequestError("events 不能为空")
    if len(events) > MAX_BATCH:
        raise BadRequestError(f"单次最多上报 {MAX_BATCH} 条事件")

    accepted = dropped = 0
    now = datetime.now(timezone.utc)
    dedup_floor = now - DEDUP_WINDOW

    for item in events:
        # -- 白名单：不在名单里的一律丢（前端只能上报认识的值）--
        if item.event not in EVENT_NAMES:
            dropped += 1
            continue

        visitor_id = (item.visitor_id or "").strip()
        if not visitor_id:
            dropped += 1
            continue

        # -- props：合法 JSON dict 且 ≤ 2KB，否则整条丢 --
        props = item.props if isinstance(item.props, dict) else {}
        try:
            props_bytes = len(json.dumps(props, ensure_ascii=False).encode("utf-8"))
        except (TypeError, ValueError):
            dropped += 1
            continue
        if props_bytes > MAX_PROPS_BYTES:
            dropped += 1
            continue

        path = (item.path or "").strip()[:200] or None
        goods_id = item.goods_id if (item.goods_id and item.goods_id > 0) else None

        # -- 去重：同 visitor + event + path 在窗口内只记一条 --
        # SessionLocal 是 autoflush=False：同批前几条还挂在工作区没进事务，
        # 查重前必须手动 flush，否则批量内相邻的重复事件查不到、全部放行。
        db.flush()
        dup_q = db.query(TrackEvent.id).filter(
            TrackEvent.visitor_id == visitor_id,
            TrackEvent.event == item.event,
            TrackEvent.created_at > dedup_floor,
        )
        dup_q = dup_q.filter(TrackEvent.path == path) if path else dup_q.filter(
            TrackEvent.path.is_(None)
        )
        if dup_q.first() is not None:
            dropped += 1
            continue

        db.add(
            TrackEvent(
                event=item.event,
                path=path,
                visitor_id=visitor_id,
                user_id=user_id,
                goods_id=goods_id,
                props=props,
                ua=(ua or "")[:200],
                created_at=now,
            )
        )
        accepted += 1

    db.commit()
    return accepted, dropped


# ==================== 统计 ====================

def _day_start(d: date) -> datetime:
    """北京时间某天的 00:00（带时区，和 TIMESTAMPTZ 列比较不会被会话时区挪动）"""
    return datetime.combine(d, time.min, tzinfo=TZ_CN)


def _range(q, start: datetime | None, end: datetime | None):
    if start is not None:
        q = q.filter(TrackEvent.created_at >= start)
    if end is not None:
        q = q.filter(TrackEvent.created_at < end)
    return q


def overview(db: Session, days: int = 7) -> dict:
    """后台「行为分析」页的一次性汇总

    指标卡永远是"今日/累计"（与 days 无关，同看板约定）；
    趋势/漏斗/热门榜用近 days 天。
    """
    days = max(1, min(90, days))
    today = datetime.now(TZ_CN).date()
    today_start = _day_start(today)
    tomorrow_start = today_start + timedelta(days=1)
    win_start = today_start - timedelta(days=days - 1)

    # ---- 指标卡 ----
    pv_q = db.query(func.count(TrackEvent.id)).filter(TrackEvent.event == "page_view")
    pv_today = int(_range(pv_q, today_start, tomorrow_start).scalar() or 0)
    pv_total = int(pv_q.scalar() or 0)

    def _uv(column):
        q = db.query(func.count(func.distinct(column))).filter(
            TrackEvent.event == "page_view"
        )
        return int(_range(q, today_start, tomorrow_start).scalar() or 0)

    cards = {
        "pv_today": pv_today,
        "uv_today": _uv(TrackEvent.visitor_id),
        "uv_user_today": _uv(TrackEvent.user_id),
        "events_today": int(
            _range(
                db.query(func.count(TrackEvent.id)), today_start, tomorrow_start
            ).scalar()
            or 0
        ),
        "pv_total": pv_total,
    }

    # ---- 趋势（补零：SQL 只返回有数据的天，缺的桶补 0，否则柱子挤在一起）----
    rows = (
        db.query(
            DAY_EXPR.label("day"),
            func.count(TrackEvent.id).label("pv"),
            func.count(func.distinct(TrackEvent.visitor_id)).label("uv"),
        )
        .filter(
            TrackEvent.event == "page_view",
            TrackEvent.created_at >= win_start,
            TrackEvent.created_at < tomorrow_start,
        )
        .group_by(DAY_EXPR)
        .all()
    )
    bucket = {r.day: (int(r.pv or 0), int(r.uv or 0)) for r in rows}
    trend = [
        {
            "date": (today - timedelta(days=days - 1 - i)).isoformat(),
            "pv": bucket.get(today - timedelta(days=days - 1 - i), (0, 0))[0],
            "uv": bucket.get(today - timedelta(days=days - 1 - i), (0, 0))[1],
        }
        for i in range(days)
    ]

    # ---- 漏斗：时间窗内每级"做过该动作的去重访客数" ----
    funnel_counts = {}
    for key, _label in FUNNEL_STEPS:
        n = int(
            _range(
                db.query(func.count(func.distinct(TrackEvent.visitor_id))).filter(
                    TrackEvent.event == key
                ),
                win_start,
                tomorrow_start,
            ).scalar()
            or 0
        )
        funnel_counts[key] = n
    base = funnel_counts[FUNNEL_STEPS[0][0]]
    funnel = [
        {
            "key": key,
            "label": label,
            "count": funnel_counts[key],
            # 第一级为 0 时全是 0.0，别算出除零；前端对 0 显示 "—"
            "rate": round(funnel_counts[key] / base, 4) if base else 0.0,
        }
        for key, label in FUNNEL_STEPS
    ]

    # ---- 热门页面 / 热门商品（近 days 天）----
    page_rows = (
        _range(
            db.query(TrackEvent.path, func.count(TrackEvent.id).label("pv")).filter(
                TrackEvent.event == "page_view"
            ),
            win_start,
            tomorrow_start,
        )
        .group_by(TrackEvent.path)
        .order_by(func.count(TrackEvent.id).desc())
        .limit(10)
        .all()
    )
    top_pages = [{"path": r.path or "(空)", "pv": int(r.pv or 0)} for r in page_rows]

    # outerjoin goods：商品删了（SET NULL）历史事件还在，名字拿不到就给 None，
    # 前端显示 "#id"，漏斗口径不被商品删除破坏
    good_rows = (
        _range(
            db.query(
                TrackEvent.goods_id,
                Goods.name.label("name"),
                func.count(TrackEvent.id).label("pv"),
            )
            .outerjoin(Goods, Goods.id == TrackEvent.goods_id)
            .filter(
                TrackEvent.event == "goods_view",
                TrackEvent.goods_id.isnot(None),
            ),
            win_start,
            tomorrow_start,
        )
        .group_by(TrackEvent.goods_id, Goods.name)
        .order_by(func.count(TrackEvent.id).desc())
        .limit(10)
        .all()
    )
    top_goods = [
        {"goods_id": r.goods_id, "name": r.name, "pv": int(r.pv or 0)} for r in good_rows
    ]

    return {
        "days": days,
        "cards": cards,
        "trend": trend,
        "funnel": funnel,
        "top_pages": top_pages,
        "top_goods": top_goods,
    }


def list_events(
    db: Session,
    event: str | None = None,
    path: str | None = None,
    start: date | None = None,
    end: date | None = None,
    page: int = 1,
    limit: int = 20,
) -> dict:
    """事件明细（后台翻页用）。start/end 按北京时间 [start 00:00, end+1 00:00) 闭开区间。"""
    page = max(1, page)
    limit = max(1, min(100, limit))

    q = db.query(TrackEvent, Goods.name.label("goods_name")).outerjoin(
        Goods, Goods.id == TrackEvent.goods_id
    )
    if event:
        q = q.filter(TrackEvent.event == event)
    if path:
        # 明细页的路径筛选是"包含匹配"：运营通常复制半截路径来查
        q = q.filter(TrackEvent.path.ilike(f"%{path}%"))
    if start:
        q = q.filter(TrackEvent.created_at >= _day_start(start))
    if end:
        q = q.filter(TrackEvent.created_at < _day_start(end) + timedelta(days=1))

    total = int(q.count())
    rows = (
        q.order_by(TrackEvent.created_at.desc(), TrackEvent.id.desc())
        .offset((page - 1) * limit)
        .limit(limit)
        .all()
    )
    items = [
        {
            "id": ev.id,
            "event": ev.event,
            "path": ev.path,
            "visitor_id": ev.visitor_id,
            "user_id": ev.user_id,
            "goods_id": ev.goods_id,
            "goods_name": goods_name,
            "props": ev.props or {},
            "created_at": ev.created_at,
        }
        for ev, goods_name in rows
    ]
    return {"total": total, "items": items}


def event_label(event: str) -> str:
    """白名单事件的中文名；未知值原样返回（明细表里不该出现，兜底别报错）"""
    return EVENT_LABELS.get(event, event)
