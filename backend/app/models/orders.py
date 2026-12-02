"""订单：主表 `orders` + 从表 `order_items`

为什么要拆成两张表：
    一个订单可以买多件商品，而且每件商品的规格、单价、数量都不一样。
    只建一张表的话，"商品、规格、单价、数量"只能揉成 JSON 塞进一个字段 ——
    查不了、统计不了、也没法给商品表建外键。拆开以后：
        主表回答「这笔交易是谁、多少钱、到哪一步了」
        从表回答「这笔交易里具体买了什么」

为什么从表要存商品名/规格/单价的**副本**（快照）：
    订单是历史事实，商品是会变的。今天把「跑步鞋」改名成「跑步鞋 2026 款」、
    把价格从 359 调到 299、甚至把商品删了，用户三个月前的订单都必须还是
    当时那个名字、那个价格。所以从表复制一份快照，商品表怎么改都不影响历史。
    这也是为什么 goods_id / sku_id 允许为空（ondelete=SET NULL）——
    商品被删掉时只断开指针，快照还在，订单仍然能正常展示。

状态流转（不是随便改字段，只能沿这几条边走）：
    pending_pay 待付款 ──支付──▶ pending_ship 待发货 ──发货──▶ pending_receive 待收货 ──确认收货──▶ completed 已完成
         │                          │                              │
         └──取消──▶ cancelled       ├──退款──▶ refunded 已退款 ◀───┘
                                    └──取消──▶ cancelled

    前台用户下单进「待付款」，后台补录的订单直接进「待发货」（运营录的是已收钱的单）。
    待付款也能取消 —— 这时库存要还回去，所以它也在 STOCK_OCCUPIED 里。
"""
from decimal import Decimal

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    func,
)
from sqlalchemy.orm import relationship

from app.db.postgres import Base


class Order(Base):
    """订单主表

    字段说明：
        order_no        订单号，唯一，业务上对外展示的编号（不是自增 id）
        user_id         下单用户，关联 users；用户被删时置空，订单本身保留
        amount          订单金额 = Σ(单价 × 数量)，**由后端算，不接受前端传**
        status          状态：pending_pay / pending_ship / pending_receive /
                        completed / refunded / cancelled
        payment_method  支付方式：balance=余额；NULL=未支付
        paid_at         付款时间；未付款为 NULL
        remark          买家备注（"放门口""工作日送"），纯展示，不参与任何逻辑
        receiver_name   收货人
        address         收货地址（下单那一刻的快照，之后改地址不影响历史订单）
        created_at      下单时间
        updated_at      更新时间（状态变化会刷新）

    为什么金额不落库成一个可被前端改的字段：
        金额是「明细 × 数量」的聚合结果。前端传金额就等于让客户端决定收多少钱 ——
        改一个数字就能 1 块钱买 359 的鞋。这里只在建单时由后端算一次并存下来，
        之后既不能改也不能重算（改价不影响历史订单）。

    为什么没有「订单状态流水表」：
        状态流转的每一步都刷 updated_at，配合 created_at 能覆盖"什么时候付的款"
        这个主要诉求（paid_at 单独存一份就是为了这个）。
        真要做「几点几分谁改的」那种审计，得建 order_logs，现在没有这个需求。
    """

    __tablename__ = "orders"

    id = Column(Integer, primary_key=True, index=True)
    order_no = Column(String(32), nullable=False, unique=True, index=True)
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    amount = Column(Numeric(10, 2), nullable=False, default=0, server_default="0")
    status = Column(
        String(20), nullable=False, default="pending_ship", server_default="pending_ship", index=True
    )
    payment_method = Column(String(20), nullable=True)
    paid_at = Column(DateTime, nullable=True)
    remark = Column(String(200), nullable=True)
    receiver_name = Column(String(50), nullable=False)
    address = Column(String(255), nullable=False)
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    updated_at = Column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # 列表默认「按下单时间倒序 + 按状态筛」，联合索引一次覆盖
    __table_args__ = (Index("ix_orders_status_created", "status", "created_at"),)

    # lazy="selectin"：查一页订单时用一条 IN 把明细全捞出来，避免每行再查一次（N+1）
    items = relationship(
        "OrderItem",
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="OrderItem.id",
        lazy="selectin",
    )

    @property
    def item_count(self) -> int:
        """明细行数（几款商品）"""
        return len(self.items)

    @property
    def total_quantity(self) -> int:
        """总件数（各明细数量之和）"""
        return sum(int(i.quantity or 0) for i in self.items)


class OrderItem(Base):
    """订单明细（从表）—— 下单那一刻的商品快照

    字段说明：
        order_id    所属订单
        goods_id    关联商品，商品被删时置空（只断指针，快照还在）
        sku_id      关联 SKU，用于退款/取消时把库存还回去；同理可空
        name        商品名称**快照**
        spec        规格**快照**，如「尺码:41 颜色:焰红」；无规格为空串
        unit_price  下单时的单价**快照**，之后商品调价不影响这里
        quantity    数量，默认 1

    注意这里没有 subtotal 列：
        小计 = unit_price × quantity，是纯派生值。落库就要在改数量、改单价时
        同步维护，漏一处就和主表金额对不上。现算最稳。
    """

    __tablename__ = "order_items"

    id = Column(Integer, primary_key=True, index=True)
    order_id = Column(
        Integer,
        ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    goods_id = Column(
        Integer,
        ForeignKey("goods.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    sku_id = Column(
        Integer,
        ForeignKey("goods_sku.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    name = Column(String(100), nullable=False)
    spec = Column(String(100), nullable=False, default="", server_default="")
    unit_price = Column(Numeric(10, 2), nullable=False, default=0, server_default="0")
    quantity = Column(Integer, nullable=False, default=1, server_default="1")
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    updated_at = Column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    order = relationship("Order", back_populates="items")

    @property
    def subtotal(self) -> Decimal:
        return (self.unit_price or Decimal("0")) * int(self.quantity or 0)
