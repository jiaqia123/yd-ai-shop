"""订单 · 普通用户（/orders/me* 与 /orders/checkout）

和 admin/orders.py 的分工：
    admin/  看全库、发货、退款、删单 —— 运营的活
    orders  下单、付款、取消、确认收货 —— 用户自己的活

三条硬约束：

1. **路径里没有 user_id，也没有别人的订单号可猜。**
   全部用自己的 token，服务端一律 `Order.user_id == current.id`。
   拿别人的订单号来查，返回的是 404 而不是 403 ——
   403 等于承认"这一单确实存在，只是不是你的"。

2. **金额、明细、状态都不接受前端传。**
   前端能决定的只有「送到哪个地址」「结算哪几行」「用哪种方式付」。

3. **URL 里用订单号（order_no）不用自增 id。**
   自增 id 会暴露"这家店一共多少单"，也能被逐个试出来；
   订单号本身就是对外编号，客服和用户沟通时用的也是它。
"""
from typing import Literal, Union

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.deps import get_current_user
from app.models.users import User
from app.schemas.orders import (
    AlipayPayResult,
    CheckoutIn,
    OrderDetail,
    OrderPage,
    PayIn,
    PayResult,
)
from app.service import order_service

router = APIRouter(prefix="/orders", tags=["我的订单"])

# 前台的状态页签多一个 "all"（全部），后端认它等于"不筛"
StatusQuery = Literal[
    "all",
    "pending_pay",
    "pending_ship",
    "pending_receive",
    "completed",
    "refunded",
    "cancelled",
]


@router.post("/checkout", response_model=OrderDetail, status_code=201, summary="购物车结算下单")
def checkout(
    data: CheckoutIn,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """下单进「待付款」，同时扣库存、清掉已下单的购物车行。

    库存现在就扣（不等付款）：不占库存的话，用户去付款的这几分钟里
    最后一件会被别人买走，付完款却没货 —— 超卖。
    所以待付款的订单支持取消，取消即还库存。
    """
    return order_service.create_from_cart(db, current, data)


@router.get("/me", response_model=OrderPage, summary="我的订单列表")
def list_my_orders(
    page: int = Query(1, ge=1, description="页码，从 1 开始"),
    limit: int = Query(10, ge=1, le=100, description="每页条数"),
    status: StatusQuery = Query("all", description="按状态筛，all = 全部"),
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    total, items = order_service.list_mine(
        db, current, page=page, limit=limit, status=status
    )
    return OrderPage(total=total, page=page, limit=limit, items=items)


# /me/counts 必须排在 /me/{order_no} 之前，否则 "counts" 会被当成订单号
@router.get("/me/counts", summary="我的订单各状态数量")
def count_my_orders(
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """会员中心的角标：一次 GROUP BY 拿完，省得前端发五个请求"""
    return order_service.count_by_status(db, current)


@router.get("/me/{order_no}", response_model=OrderDetail, summary="我的订单详情")
def read_my_order(
    order_no: str,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    return order_service.get_mine(db, current, order_no)


@router.post(
    "/me/{order_no}/pay",
    response_model=Union[PayResult, AlipayPayResult],
    summary="支付订单",
)
def pay_my_order(
    order_no: str,
    data: PayIn,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """支付订单。按支付方式返回两种形状：

    · balance（余额）→ PayResult：扣余额、状态转待发货，返回完整订单 + balance_after；
    · alipay（支付宝）→ AlipayPayResult：只返回带签名的 pay_url，付没付成功等
      return 回跳回来验签 + 查单确认，所以发起这一刻订单仍是待付款。
    """
    return order_service.pay(db, current, order_no, data.method)


@router.post("/me/{order_no}/cancel", response_model=OrderDetail, summary="取消订单")
def cancel_my_order(
    order_no: str,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """只有「待付款」能取消，取消后库存自动还回去。

    已付款的要退款（走客服 / 后台），不能自己点取消 —— 钱已经收了。
    """
    return order_service.cancel_mine(db, current, order_no)


@router.post("/me/{order_no}/receive", response_model=OrderDetail, summary="确认收货")
def receive_my_order(
    order_no: str,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """待收货 -> 已完成"""
    return order_service.receive_mine(db, current, order_no)
