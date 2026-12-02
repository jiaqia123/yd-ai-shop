"""订单 · 管理端（/admin/orders/*）

全部 require_admin：订单是交易记录，普通用户看不到别人的单，
也没有"改自己订单状态"的入口（用户能自己点"已发货"就乱套了）。
前台的"我的订单"在 app/router/orders.py（不进 admin/），前缀 /orders/me*。

后台页面：/admin/#/orders

为什么状态不用一个 POST /{id}/status 打通：
    发货、确认收货、退款、取消是**四个不同的事**，各自有不同的副作用
    （退款/取消要还库存）和权限含义。用一个通用接口 + status 字段，
    等于把"能不能这么改"的判断全推给调用方。动词化接口让路由自己说清楚
    "这个 URL 干什么"，也和 service 里的四个函数一一对应。
"""
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.deps import require_admin
from app.models.users import User
from app.schemas.orders import (
    OrderCreate,
    OrderDetail,
    OrderOptions,
    OrderPage,
    OrderUpdate,
)
from app.service import order_service

router = APIRouter(prefix="/admin/orders", tags=["管理端·订单"])

StatusQuery = Literal[
    "pending_pay", "pending_ship", "pending_receive", "completed", "refunded", "cancelled"
]


@router.post("", response_model=OrderDetail, status_code=201, summary="创建订单（后台补录）")
def create_order(
    data: OrderCreate,
    db: Session = Depends(get_db),
    current: User = Depends(require_admin),
):
    """金额由后端按 SKU 现价算；明细写快照；下单同时扣库存"""
    return order_service.create(db, data, current)


@router.get("", response_model=OrderPage, summary="订单列表")
def list_orders(
    page: int = Query(1, ge=1, description="页码，从 1 开始"),
    limit: int = Query(10, ge=1, le=100, description="每页条数"),
    keyword: str | None = Query(None, description="订单号 / 收货人，模糊匹配"),
    status: StatusQuery | None = Query(None, description="按状态筛"),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    total, items = order_service.list_orders(
        db, page=page, limit=limit, keyword=keyword, status=status
    )
    return OrderPage(total=total, page=page, limit=limit, items=items)


# /options 必须声明在 /{order_id} 之前，否则 "options" 会被当成 id 去转 int 直接 422
@router.get("/options", response_model=OrderOptions, summary="状态 / 支付方式字典")
def order_options(_: User = Depends(require_admin)):
    """前端下拉和徽标文案都从这儿取，中文标签只在 service 里写一份"""
    return order_service.options()


@router.get("/{order_id}", response_model=OrderDetail, summary="订单详情（含明细）")
def read_order(
    order_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    return order_service.get_order(db, order_id)


@router.post("/{order_id}/update", response_model=OrderDetail, summary="修改收货信息")
def update_order(
    order_id: int,
    data: OrderUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """只能改收货人和地址，且只在发货前。商品、单价、金额一律不可改"""
    return order_service.update_receiver(db, order_id, data)


@router.post("/{order_id}/ship", response_model=OrderDetail, summary="发货")
def ship_order(
    order_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """待发货 -> 待收货。其它状态调用一律 400"""
    return order_service.ship(db, order_id)


@router.post("/{order_id}/receive", response_model=OrderDetail, summary="确认收货")
def receive_order(
    order_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """待收货 -> 已完成（后台代客确认）"""
    return order_service.receive(db, order_id)


@router.post("/{order_id}/refund", response_model=OrderDetail, summary="退款")
def refund_order(
    order_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """待发货 / 待收货 -> 已退款，并把库存还回去

    已完成的订单不能在这里退 —— 货已签收，走售后流程。
    """
    return order_service.refund(db, order_id)


@router.post("/{order_id}/cancel", response_model=OrderDetail, summary="取消订单")
def cancel_order(
    order_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """只有未发货的订单能取消，库存还回去"""
    return order_service.cancel(db, order_id)


@router.post("/{order_id}/delete", summary="删除订单")
def delete_order(
    order_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """连带删掉明细；还占着库存的订单会先把库存还回去"""
    return order_service.remove(db, order_id)
