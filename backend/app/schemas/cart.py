"""购物车的请求 / 响应模型

三个约定：
    1. **没有 user_id 字段**。用户编号从 token 解（current.id），
       前端根本没机会传别人的 id —— 越权参数在协议层就不存在。
    2. 金额一律后端算，响应里带的是算好的 line_amount / total_amount。
    3. 失效行不隐藏，原样返回并带 is_valid=False + invalid_reason。
       直接把商品从列表里抹掉会让用户以为"我加过的东西丢了"，
       展示出来并标灰、不给勾选才是电商的通行做法。
"""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

MAX_QTY = 999


# ====== 入参 ======

class CartAdd(BaseModel):
    """加入购物车

    goods_id 和 sku_id 都要传：sku 已经隐含了商品，但显式传 goods_id 让后端能
    先按商品做一次存在性/上架校验，报错时也能说清楚是"商品没了"还是"规格不对"。
    """

    goods_id: int = Field(description="商品编号")
    sku_id: int = Field(description="规格（SKU）编号")
    quantity: int = Field(default=1, ge=1, le=MAX_QTY, description="数量，1..999")


class CartUpdate(BaseModel):
    """改数量：只改数量，不能改规格（换规格 = 删掉重加，语义更清楚）"""

    quantity: int = Field(ge=1, le=MAX_QTY, description="新数量，1..999")


# ====== 出参 ======

class CartItemOut(BaseModel):
    """购物车一行

    goods_name / cover_url / spec_text / price / stock 都是**实时**从商品表读的，
    不存快照 —— 购物车是"打算买"，价格变了就该显示新价（结算时还会再校验一次），
    这和订单存快照是两种语义。
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    goods_id: int
    sku_id: int
    quantity: int

    goods_name: str
    cover_url: str | None = None
    spec_text: str = Field(default="默认", description="规格展示串，如「M / 白色」")
    price: float = Field(default=0, description="单价（现价）")
    stock: int = Field(default=0, description="当前库存，前端提示用")
    line_amount: float = Field(default=0, description="小计 = 单价 × 数量")

    is_valid: bool = Field(default=True, description="能否结算：上架 + 规格在 + 库存够")
    invalid_reason: str | None = Field(
        default=None, description="失效原因：已下架 / 已删除 / 库存不足 / 规格已变更"
    )
    created_at: datetime


class CartOut(BaseModel):
    """购物车整体

    total_quantity / total_amount **只统计有效行**。
    失效行参与合计的话，用户会看到一个买不了的总价，结算时又对不上。
    """

    items: list[CartItemOut] = Field(default_factory=list)
    total_quantity: int = Field(default=0, description="有效行的数量合计")
    total_amount: float = Field(default=0, description="有效行的小计合计")
    invalid_count: int = Field(default=0, description="失效行数，前端提示「有 n 件已失效」")


class CartCountOut(BaseModel):
    """顶栏购物车角标：只数**行数**，不数件数（和主流电商一致）"""

    count: int = 0


class CartAddOut(BaseModel):
    """加购结果：那一行 + 最新角标数

    顺带回角标，前端加完不用再发一次 /cart/count —— 首页加购按钮上的小红点
    要立刻变，多一次往返会明显迟一下。
    """

    item: CartItemOut
    count: int = 0
