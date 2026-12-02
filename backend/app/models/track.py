"""行为埋点事件表 `track_events`

用户在前台的关键行为（浏览 / 搜索 / 加购 / 下单 / 支付…）一行一条，**只追加，
不提供 UPDATE / DELETE 的业务接口** —— 埋点是历史事实，改了事件漏斗就变了，
而且无法追溯。数据修正只走 SQL 脚本。

三个设计决定（详见《云东AI购 · 埋点（行为分析）规划文档.md》第 4 节）：

1. `user_id` / `goods_id` 用 ON DELETE SET NULL，不是 CASCADE。
   用户注销、商品下架之后，"上个月有 300 人看过它"这条结论不能跟着消失。
   这和 `cart` 表（临时意图，跟着删）刚好相反。
2. `created_at` 用 TIMESTAMPTZ（DateTime(timezone=True)），不存 naive 本地时间。
   项目已知坑：旧表 DateTime 不带时区 + fmtTime 不换算，全站显示早 8 小时；
   这张表从第一天就存对，展示时前端统一换算。
3. `props` 用 JSONB 不开列。不同事件的附加字段差异大（搜索词 / sku / 金额 /
   支付方式），开列会变成一堆 nullable 的宽表；按 props 统计时再抽列。

事件白名单 EVENT_NAMES 是上报接口的唯一入口校验：前端只能上报列表里的值，
加新事件先改这里，再在前台接入点埋。
"""
from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

from app.db.postgres import Base

# 事件白名单。中文名映射在 schemas/track.py（前端展示用），这里只管"允许哪些值"。
EVENT_NAMES = (
    "page_view",       # 浏览页面（路由变化）
    "search",          # 搜索（props.keyword）
    "goods_view",      # 浏览商品（goods_id）
    "add_to_cart",     # 加购（goods_id + props.sku_id/qty）
    "favorite",        # 收藏/取消（goods_id + props.action）
    "banner_click",    # 点轮播图（props.banner_id 走 goods_id 不合适，放 props）
    "checkout_start",  # 进入结算（props.items/amount）
    "order_create",    # 下单（props.order_no/amount）
    "pay_success",     # 支付（props.order_no/method）
    "login",           # 登录（props.role）
)


class TrackEvent(Base):
    """一条行为事件。行数只增不减，容量估算与分区预案见规划文档第 4 节。"""

    __tablename__ = "track_events"

    # 自增大整数：按 88 万行/年的量级，int 也够，但 BIGSERIAL 不费什么，一次到位
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    event = Column(String(32), nullable=False)
    # 路由 pathname（不含 query 串，搜索词进 props，避免脏路径撑爆这一列）
    path = Column(String(200), nullable=True)
    # 游客也有：localStorage 里的 UUID。清缓存=新访客，可接受
    visitor_id = Column(String(40), nullable=False)
    # 后端从 Authorization 解出来落库；前端传的身份一律忽略（防伪造）
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    goods_id = Column(Integer, ForeignKey("goods.id", ondelete="SET NULL"), nullable=True)
    props = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    # 排障用，不进聚合。截到 200，现代 UA 串普遍 100~150 字符
    ua = Column(String(200), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"))

    __table_args__ = (
        # 明细页按时间倒序翻页 + "今日"边界扫描，都吃这条
        Index("ix_track_created", "created_at"),
        # 按事件类型统计（漏斗 / 热门商品全是 event='xxx' AND created_at 范围）
        Index("ix_track_event_created", "event", "created_at"),
        # goods_view 按 goods_id 分组；partial 索引：没带商品的行不进索引，体积小一半以上
        Index("ix_track_goods", "goods_id", postgresql_where=text("goods_id IS NOT NULL")),
        # 5 秒去重查询走这条：visitor_id + created_at
        Index("ix_track_visitor", "visitor_id", "created_at"),
    )
