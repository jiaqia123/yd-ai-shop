from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship

from app.db.postgres import Base


class Goods(Base):
    """商品（SPU）—— 一件"商品"本身，价格和库存不在这里

    为什么要拆成 SPU + SKU 两张表：
        同一款「轻量缓震跑步鞋」有 40 码白、41 码白、40 码黑……它们共用一个名字、
        一张主图、一个详情，但价格、库存、销量各不相同。如果只建一张表，
        要么把「颜色/尺码」揉成名字（"跑步鞋 40码白"占 6 行），要么一个字段塞多个值。
        拆开以后：SPU 管「这是什么」，SKU 管「具体哪一个能买、卖多少钱、还剩几件」。

    字段说明：
        name         商品名
        category_id  所属分类，**必须是二级分类**（一级只是导航，不在它上面挂商品）
        cover_url    封面图（七牛地址），列表和前台卡片都用它
        description  商品详情，纯文本，可空
        is_on_sale   上架开关；关掉 = 前台看不到，但 SKU 和历史销量都还在
        sort         同分类下的排序，越小越靠前；不传时追加到末尾

    为什么 min_price / total_stock / total_sales 都不落库：
        它们全是 SKU 的聚合结果。落库就要在「改价、改库存、下单扣减」的每个入口
        手动同步一遍，漏一处就长期售罄或者显示错价。这里每次按需现算 ——
        商品数量在几千这个量级，聚合开销远小于维护冗余字段的出错风险。
    """

    __tablename__ = "goods"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    category_id = Column(
        Integer,
        ForeignKey("categories.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    cover_url = Column(String(500), nullable=True)
    description = Column(Text, nullable=True)
    is_on_sale = Column(Boolean, nullable=False, default=True, server_default="true")
    sort = Column(Integer, nullable=False, default=0, server_default="0")
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    updated_at = Column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # 列表按「分类 + 排序」取，联合索引一次覆盖
    __table_args__ = (Index("ix_goods_category_sort", "category_id", "sort"),)

    # lazy="selectin"：查一页商品时顺带用一条 IN 查出所有 SKU，
    # 而不是每行再查一次（N+1）。聚合属性直接读内存里的列表就行。
    skus = relationship(
        "GoodsSku",
        back_populates="goods",
        cascade="all, delete-orphan",
        order_by="GoodsSku.id",
        lazy="selectin",
    )

    # ===== 派生值：全部现算，不落库 =====

    @property
    def min_price(self) -> Decimal:
        """最低价（列表只展示"¥xx 起"）。没有 SKU 时给 0，前端显示成 -"""
        prices = [s.price for s in self.skus if s.price is not None]
        return min(prices) if prices else Decimal("0")

    @property
    def max_price(self) -> Decimal:
        prices = [s.price for s in self.skus if s.price is not None]
        return max(prices) if prices else Decimal("0")

    @property
    def total_stock(self) -> int:
        return sum(int(s.stock or 0) for s in self.skus)

    @property
    def total_sales(self) -> int:
        return sum(int(s.sales or 0) for s in self.skus)

    @property
    def sku_count(self) -> int:
        return len(self.skus)

    @property
    def is_sold_out(self) -> bool:
        """所有 SKU 都没货 = 售罄（前台可以打「无货」水印）"""
        return all((s.stock or 0) <= 0 for s in self.skus)


class GoodsSku(Base):
    """最小库存单元（SKU）—— 「一件衣服的某个特定颜色和尺码组合」

    Stock Keeping Unit，中文常译为「库存量单位 / 最小存货单位」：
    库存是按它记的、价格是按它定的、下单扣的也是它。所以它必须是
    **不可再分**的那一层 —— 还能再拆出差异（比如换个颜色）就不算一个 SKU。

    字段说明：
        goods_id  所属商品
        specs     规格组合，JSONB 存 {"颜色":"黑","规格":"128G"}；无规格商品为 NULL
        spec_key  规格组合的规范化字符串（"颜色=黑|规格=128G"），
                  **同一商品内唯一**，用来判重和做更新时的比对键
        price     售价，两位小数
        stock     可售库存
        sales     已售数量（历史数据，编辑商品时不覆盖）
        image_url 该 SKU 自己的图，可空（空则用商品封面）

    为什么要有 spec_key 而不是只存 JSONB：
        1. 唯一约束没法直接建在 JSONB 上（内容是任意的，且 key 顺序不稳定）
        2. 「颜色=黑|规格=128G」和「规格=128G|颜色=黑」是同一个 SKU，
           规范化成按分类属性顺序拼接后才能比较 —— 否则判重会漏
        3. 编辑商品时用它跟现有行对账：同一个 key 保留原 id 和销量，只更新价格库存
    """

    __tablename__ = "goods_sku"

    id = Column(Integer, primary_key=True, index=True)
    goods_id = Column(
        Integer,
        ForeignKey("goods.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    specs = Column(JSONB, nullable=True)
    spec_key = Column(String(300), nullable=False, default="", server_default="")
    price = Column(Numeric(10, 2), nullable=False, default=0, server_default="0")
    stock = Column(Integer, nullable=False, default=0, server_default="0")
    sales = Column(Integer, nullable=False, default=0, server_default="0")
    image_url = Column(String(500), nullable=True)
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    updated_at = Column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # 同一个商品下不允许出现两组完全相同的规格组合
    __table_args__ = (
        UniqueConstraint("goods_id", "spec_key", name="uq_goods_sku_goods_spec"),
    )

    goods = relationship("Goods", back_populates="skus")

    @property
    def spec_text(self) -> str:
        """展示用：「黑 / S」；无规格商品显示「默认」

        顺序从 spec_key 里取，不能直接遍历 specs —— JSONB 不保证 key 顺序
        （PostgreSQL 按 key 长度和字典序存），直接 Object.values 会出现
        同一个商品两个 SKU 显示成「黑 / S」和「S / 黑」两种顺序。
        spec_key 是按分类属性顺序拼好的，解它最稳。
        """
        if not self.specs:
            return "默认"
        if self.spec_key:
            values = [part.split("=", 1)[1] for part in self.spec_key.split("|") if "=" in part]
            if values:
                return " / ".join(values)
        return " / ".join(str(v) for v in self.specs.values())
