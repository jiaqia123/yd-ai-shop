"""购物车表 `cart`

一条记录 = 「某个用户的某个 SKU，要买几件」。

为什么是 SKU 而不是商品：
    购物车里存的必须是"具体能买的那一个"——同一件 T 恤的 M/白色 和 L/黑色
    是两条记录，价格库存都不同。存 goods_id 的话，结算时还得再问用户"到底要哪个规格"，
    那加购这一步就白做了。

为什么 goods_id 也存一份（它其实能从 sku 反查）：
    1. 用户明确要求「外键关联 user_id、goods_id」；
    2. 列表要展示商品名和封面，存一份省掉 sku -> goods 的一次跳转；
    3. 「商品是否下架」是最高频的失效判断，直接按 goods_id 查最省事。
    冗余的代价是写入时多一个字段，读的时候省一次 join。

唯一约束 (user_id, sku_id)：
    同一个人反复点「加入购物车」不应该出现两行一模一样的商品，
    而是把数量累加。用数据库约束兜底，service 里再做一次"有则加、无则插"，
    两个人同时点也不会插出两行（并发时第二条会撞唯一键，service 捕获后转成累加）。

级联策略全部 CASCADE：
    购物车是"临时意图"，不是历史事实（订单才是）。用户被删、商品被删、
    SKU 被删，对应的购物车行都没有保留价值 —— 留着只会让列表出现一堆
    "已失效"的空壳，所以直接跟着删。这一点和 orders 的 SET NULL 刚好相反。
"""
from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import relationship

from app.db.postgres import Base


class Cart(Base):
    """购物车行

    字段说明：
        user_id   谁的购物车
        goods_id  商品（冗余，见文件头）
        sku_id    具体规格，「颜色=白|尺码=M」那一行
        quantity  数量，1..999
    """

    __tablename__ = "cart"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    goods_id = Column(
        Integer,
        ForeignKey("goods.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sku_id = Column(
        Integer,
        ForeignKey("goods_sku.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    quantity = Column(Integer, nullable=False, default=1, server_default="1")
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    updated_at = Column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint("user_id", "sku_id", name="uq_cart_user_sku"),
        Index("ix_cart_user_created", "user_id", "created_at"),
    )

    # 列表要商品名/封面/规格/价格/库存，joined 一次取完，别每行再查（N+1）
    goods = relationship("Goods", lazy="joined")
    sku = relationship("GoodsSku", lazy="joined")
