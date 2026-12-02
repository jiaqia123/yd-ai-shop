"""埋点的请求/响应结构

上报（POST /track）与查询（GET /admin/track/*）各一小块。

为什么 `ts`（客户端时间）收下但不用：字段留着是为了协议前向兼容 ——
以后要补"离线事件补传"时不用改结构；入库时间永远以服务端 now() 为准，
客户端时钟不可信（手动改时间、时区漂移都会污染漏斗）。
"""
from datetime import date as Date
from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.ai_guide import StrictModel

# 中文名映射：后台漏斗/明细要显示中文，放这里让 service 和页面都从这里取
EVENT_LABELS = {
    "page_view": "浏览页面",
    "search": "搜索",
    "goods_view": "浏览商品",
    "add_to_cart": "加购",
    "favorite": "收藏",
    "banner_click": "点击轮播",
    "checkout_start": "进入结算",
    "order_create": "下单",
    "pay_success": "支付",
    "login": "登录",
}


class TrackEventIn(StrictModel):
    """单条事件。字段语义见 models/track.py 的表注释。"""

    event: str = Field(description="事件名，必须是白名单内的值")
    path: str | None = Field(default=None, max_length=200, description="路由 pathname，不含 query")
    visitor_id: str = Field(default="", max_length=40, description="访客 id（localStorage UUID）")
    goods_id: int | None = Field(default=None, description="关联商品，正整数才收")
    props: dict = Field(default_factory=dict, description="附加信息 JSONB，超过 2KB 整条丢弃")
    ts: str | None = Field(default=None, description="客户端时间，仅留协议位，不采用")
    user_id: int | None = Field(
        default=None,
        description="前端传的身份一律收下但不用 —— user_id 只从 Authorization 头解出，"
        "不做 422 拒绝（拒绝会让整批上报失败），服务端直接无视",
    )


class TrackBatchIn(StrictModel):
    """批量上报体。条数限制（1..20）在 service 里校验，超了返回 400 而不是 422，
    为的是错误文案走统一的 {"detail": "..."} 格式。"""

    events: list[TrackEventIn] = Field(default_factory=list)


class TrackReportOut(BaseModel):
    """上报结果。dropped 让前端（和控制台）能看到多少条被去重/白名单丢掉"""

    accepted: int = 0
    dropped: int = 0


# ==================== 后台查询 ====================


class TrackCards(BaseModel):
    """四张指标卡。UV 按设备（visitor_id，含游客）口径 —— 决策见规划文档第 12 节；
    uv_user_today 是「登录用户 UV」，用来对照"游客来了多少、登录了多少"。"""

    pv_today: int = Field(default=0, description="今日浏览页面次数")
    uv_today: int = Field(default=0, description="今日访客数（按设备去重，含游客）")
    uv_user_today: int = Field(default=0, description="今日登录用户访客数（按 user_id 去重）")
    events_today: int = Field(default=0, description="今日全部事件条数（含浏览页面）")
    pv_total: int = Field(default=0, description="累计浏览页面次数")


class TrackTrendPoint(BaseModel):
    date: Date
    pv: int = 0
    uv: int = 0


class FunnelStep(BaseModel):
    key: str
    label: str
    count: int = Field(description="时间窗内做过该动作的去重访客数")
    rate: float = Field(description="相对第一级的比例，第一级为 0 时是 0.0")


class TopPageItem(BaseModel):
    path: str
    pv: int = 0


class TopGoodItem(BaseModel):
    goods_id: int
    name: str | None = Field(default=None, description="商品已删除时为 None，前端显示 #id")
    pv: int = 0


class TrackOverviewOut(BaseModel):
    """一个接口拿全（对齐 /admin/dashboard 的做法，理由同它的 schema 注释）"""

    days: int
    cards: TrackCards
    trend: list[TrackTrendPoint] = Field(default_factory=list)
    funnel: list[FunnelStep] = Field(default_factory=list)
    top_pages: list[TopPageItem] = Field(default_factory=list)
    top_goods: list[TopGoodItem] = Field(default_factory=list)


class TrackEventOut(BaseModel):
    id: int
    event: str
    path: str | None = None
    visitor_id: str
    user_id: int | None = None
    goods_id: int | None = None
    goods_name: str | None = None
    props: dict = Field(default_factory=dict)
    created_at: datetime


class TrackEventsPage(BaseModel):
    total: int = 0
    items: list[TrackEventOut] = Field(default_factory=list)
