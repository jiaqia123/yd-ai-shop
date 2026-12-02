"""收藏表 `favorite`

一条记录 = 「某个人收藏了某件商品」。

为什么收藏的是 goods 而不是 sku：
    收藏是「先记下来，以后再看」的意图，用户想的是「那件外套」，
    不是「那件外套的 M 码白色」。真要买的时候回详情页再选规格。
    收藏到 SKU 级别还有个麻烦：SKU 一改规格（换颜色），收藏就失效了。

唯一约束 (user_id, goods_id)：
    同一件商品收藏两次没有意义。加收藏接口做成**幂等**的 ——
    重复点返回"已收藏"而不是报错，前端那个心形按钮可以放心连点。

级联 CASCADE：
    收藏和购物车一样是"临时意图"，不是历史事实。用户被删、商品被删，
    对应收藏行直接跟着走 —— 留着只会在"我的收藏"里出现一堆空白卡片。
    （订单不是这样，订单存快照、SET NULL，那是另一套语义。）
"""
from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, UniqueConstraint, func
from sqlalchemy.orm import relationship

from app.db.postgres import Base


class Favorite(Base):
    """收藏

    字段说明：
        user_id   谁收藏的
        goods_id  收藏的商品
        created_at 收藏时间（我的收藏按它倒序）
    """

    __tablename__ = "favorite"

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
    created_at = Column(DateTime, nullable=False, server_default=func.now())

    # lazy="joined"：列表一次 JOIN 取完商品，否则 20 条收藏就是 20 次查询
    goods = relationship("Goods", lazy="joined")

    __table_args__ = (
        UniqueConstraint("user_id", "goods_id", name="uq_favorite_user_goods"),
        Index("ix_favorite_user_created", "user_id", "created_at"),
    )
