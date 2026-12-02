from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

# 状态 / 支付方式都是有限集合，用 Literal 让非法值在入口就 422，不用等 service 再判
OrderStatus = Literal[
    "pending_pay", "pending_ship", "pending_receive", "completed", "refunded", "cancelled"
]
PaymentMethod = Literal["balance", "alipay"]


# ====== 入参 ======

class OrderItemIn(BaseModel):
    """下单明细：只传「买哪个 SKU、买几件」

    **不传名字、不传单价**：
        名字和单价由后端按 goods_id / sku_id 现查，写进快照。
        允许前端传价格 = 允许改价，1 块钱也能买 359 的鞋。
    """

    goods_id: int = Field(description="商品 id")
    sku_id: int | None = Field(
        default=None,
        description="SKU id；商品只有一个 SKU 时可省略，后端自动取那一个",
    )
    quantity: int = Field(default=1, ge=1, le=999, description="数量")


class OrderCreate(BaseModel):
    """后台补录一笔订单

    正常流程是用户在前台下单，这里给运营补录用（线下成交、客服代下单）。
    """

    receiver_name: str = Field(min_length=1, max_length=50, description="收货人")
    address: str = Field(min_length=1, max_length=255, description="收货地址")
    payment_method: PaymentMethod | None = Field(
        default="balance", description="balance=余额支付；null=未支付"
    )
    user_id: int | None = Field(
        default=None, description="下单用户；不传 = 记在当前操作人（管理员）名下"
    )
    items: list[OrderItemIn] = Field(min_length=1, max_length=50, description="至少一件商品")

    @field_validator("receiver_name", "address")
    @classmethod
    def _strip(cls, v: str) -> str:
        return (v or "").strip()


class OrderUpdate(BaseModel):
    """改订单：只允许改收货信息，且只在发货前

    商品、单价、数量、金额都不在可改范围里 —— 那是成交事实，
    改了就变成"同一张订单两种说法"。要改只能作废重开。
    """

    receiver_name: str | None = Field(default=None, min_length=1, max_length=50)
    address: str | None = Field(default=None, min_length=1, max_length=255)

    @field_validator("receiver_name", "address")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        return v.strip() if isinstance(v, str) else v


# ====== 输出 ======

class OrderItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    goods_id: int | None = None
    sku_id: int | None = None
    name: str
    spec: str = Field(default="", description="规格快照，如「尺码:41 颜色:焰红」")
    unit_price: float = 0
    quantity: int = 1
    subtotal: float = Field(default=0, description="小计 = 单价 × 数量，现算")


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    order_no: str
    user_id: int | None = None
    amount: float = 0
    status: OrderStatus
    status_label: str = ""
    payment_method: str | None = None
    payment_label: str = ""
    paid_at: datetime | None = Field(default=None, description="付款时间，未付款为 null")
    remark: str | None = Field(default=None, description="买家备注")
    receiver_name: str
    address: str
    item_count: int = 0
    total_quantity: int = 0
    item_names: list[str] = Field(
        default_factory=list, description="明细里的商品名（最多两个），列表页做标题"
    )
    created_at: datetime
    updated_at: datetime


class OrderDetail(OrderOut):
    """详情：额外带整张明细表（右侧抽屉要用）"""

    items: list[OrderItemOut] = Field(default_factory=list)


class PayResult(OrderDetail):
    """支付结果 = 订单详情 + 付完之后的余额

    为什么单独一个模型：FastAPI 会用 response_model 过滤响应字段，
    直接在 dict 里多塞一个 balance_after 会被静默丢掉（前端拿到 null）。
    多带上它是为了省掉「支付成功后重新拉一次 /users/me 刷余额」的往返。
    """

    balance_after: float = Field(default=0, description="支付后的账户余额")


class OrderPage(BaseModel):
    total: int
    page: int
    limit: int
    items: list[OrderOut]


class OrderOptions(BaseModel):
    """给前端下拉用的字典，避免中文标签在两边各写一份、改一处忘另一处"""

    statuses: list[dict]
    payments: list[dict]
    transitions: dict[str, list[str]] = Field(
        default_factory=dict, description="当前状态可以往哪些状态走"
    )


# ====== 前台（用户侧）入参 ======

class CheckoutIn(BaseModel):
    """从购物车结算

    **没有金额字段，也没有商品明细字段。**
    买什么由购物车决定，多少钱由后端按 SKU 现价算 ——
    前端能传的只有「送到哪个地址」和「结算哪几行」。
    """
    address_id: int = Field(description="收货地址 id，必须是自己的地址")
    cart_ids: list[int] | None = Field(
        default=None,
        description="要结算的购物车行 id；不传或传空 = 结算购物车里全部有效行",
    )
    remark: str | None = Field(
        default=None, max_length=200, description="订单备注（不参与任何逻辑，只展示）"
    )


class PayIn(BaseModel):
    """支付

    method 有两种：balance=余额（同步扣款）、alipay=支付宝（跳收银台，回跳确认）。
    留成对象而不是裸字符串，加新方式时前端调用方式不用改。
    """
    method: PaymentMethod = Field(default="balance", description="支付方式：balance=余额 / alipay=支付宝")


class AlipayPayResult(BaseModel):
    """支付宝支付「发起」的结果（不是「支付完成」）

    支付宝是异步的：这里返回给前端的只是「跳到哪去付」，付没付成功要等
    用户付完款、支付宝把浏览器跳回 return_url 后验签 + 查单来改订单状态，
    所以发起这一刻订单仍是「待付款」。
    """

    order_no: str = Field(description="订单号，即支付宝的 out_trade_no")
    amount: float = Field(description="应付金额")
    pay_url: str = Field(description="电脑网站支付（alipay.trade.page.pay）的收银台跳转链接")
    message: str = Field(default="", description="给前端的一句话提示")
