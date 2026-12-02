"""收藏的请求 / 响应模型

和购物车一样：**没有 user_id**（从 token 解），收藏动作只认 goods_id。
列表里带 is_valid —— 商品下架 / 删除后收藏行还在（CASCADE 只管商品真被删），
但前端要能把它标灰，不能让用户点进去看到 404。
"""
from datetime import datetime

from pydantic import BaseModel, Field


# ====== 入参 ======

class FavoriteIn(BaseModel):
    goods_id: int = Field(description="要收藏的商品编号")


# ====== 出参 ======

class FavoriteItemOut(BaseModel):
    """收藏列表的一行

    价格取该商品所有 SKU 的**最低价**，和商品卡片上那个"起"价一致 ——
    收藏页和首页卡片显示同一个数字，用户才不会怀疑自己看错了。
    """

    id: int
    goods_id: int
    name: str
    cover_url: str | None = None
    price: float = Field(default=0, description="最低价（多规格时的展示价）")
    sales: int = 0
    is_on_sale: bool = Field(default=True, description="商品是否仍在售")
    is_valid: bool = Field(default=True, description="能否点进详情页下单")
    invalid_reason: str | None = None
    created_at: datetime


class FavoritePage(BaseModel):
    total: int
    page: int
    limit: int
    items: list[FavoriteItemOut]


class FavoriteToggleOut(BaseModel):
    """加 / 取消收藏的结果

    is_favorited 是**操作之后**的状态，前端直接拿它改那颗心形的样式，
    不用自己再推一遍"我点的是加还是删"。
    """

    is_favorited: bool
    total: int = 0


class FavoriteCheckOut(BaseModel):
    is_favorited: bool = False
