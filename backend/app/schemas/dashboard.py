"""看板（运营工作台）的数据结构

看板只有一个读接口：`GET /admin/dashboard`，一次把首页要的东西全返回。
为什么不做成 5 个接口（GMV / 订单数 / 用户数 / 趋势 / 待办）：
    页面一进来就要这些数，拆成 5 个请求等于同时开 5 条连接、5 次鉴权，
    而且任意一个失败页面就是"半个看板"——有的卡片有数、有的转圈。
    一次返回还有个附带好处：所有数字来自同一时刻的同一个数据库会话，
    不会出现"卡片写 6 单、图表加起来 5 单"这种对不上的情况。

字段分四块：
    today / total     两个指标的汇总（GMV 与订单数，口径在 service 里定）
    trend             近 N 日逐日销售额，**没有成交的那天也会出现**（补 0）
    todo              待办（待发货 / 待收货 / 库存告急），带跳转链接
    recent_orders / top_goods  最近订单、近 N 日热销商品
"""
from datetime import date as Date

from pydantic import BaseModel, Field

from app.schemas.orders import OrderOut


class TodayMetric(BaseModel):
    """今日指标 + 昨日同指标

    昨日那份不是拿来显示的，是算环比用的：
        较昨日 +12.5% / 昨日无成交
    环比必须有基期，只给今日一个数，页面上写不出"涨了还是跌了"。
    """

    gmv: float = Field(default=0, description="今日成交额（不含退款/取消）")
    orders: int = Field(default=0, description="今日订单数（不含退款/取消）")
    yesterday_gmv: float = Field(default=0, description="昨日成交额，算环比用")
    yesterday_orders: int = Field(default=0, description="昨日订单数，算环比用")


class TotalMetric(BaseModel):
    """累计指标（同样排除退款/取消）"""

    gmv: float = 0
    orders: int = 0


class TrendPoint(BaseModel):
    """趋势图上的一个点（一天）

    字段名就叫 date，跟类型同名的写法在这里行不通：
        date: date = ...
    Pydantic 解析注解时会把右边当成类属性本身去找，直接报
    "field name clashing with a type annotation"。所以类型那边起个别名 Date。
    """

    date: Date = Field(description="哪一天，如 2026-10-20")
    amount: float = Field(default=0, description="当天成交额")
    orders: int = Field(default=0, description="当天订单数")


class TodoItem(BaseModel):
    """待办条目

    带 href 是为了让"待发货 3"能点进去直接看到那 3 单，
    而不是让运营自己再摸到订单页去筛一遍。
    """

    key: str
    label: str
    count: int = 0
    hint: str = ""
    href: str = ""


class TopGoodsItem(BaseModel):
    """热销商品（按近 N 日销量排）"""

    name: str = Field(description="商品名快照，可能与当前商品名不同（改过名的话）")
    quantity: int = 0
    amount: float = 0


class DashboardOut(BaseModel):
    today: TodayMetric
    total: TotalMetric
    user_count: int = Field(default=0, description="普通用户数，不含管理员账号")
    new_users_today: int = 0
    days: int = Field(default=7, description="趋势图覆盖的天数")
    trend: list[TrendPoint] = Field(default_factory=list)
    todo: list[TodoItem] = Field(default_factory=list)
    recent_orders: list[OrderOut] = Field(default_factory=list)
    top_goods: list[TopGoodsItem] = Field(default_factory=list)
