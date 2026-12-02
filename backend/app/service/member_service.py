"""会员中心：资料汇总 / 余额充值 / 改密码

为什么单独一个 service 而不是塞进 user_service：
    user_service 管的是**用户这张表**（增删改查、唯一性、权限矩阵），
    会员中心的数字（订单几单、收藏几件、地址几个）是跨模块的聚合。
    把它们混进 user_service，user_service 就得 import order/cart/favorite/address
    —— 一个表服务依赖另外四个表服务，以后谁都不敢动它。

这里只做三件事，且都只操作 current（自己）：
    summary()          一次请求给齐会员首页要的全部数字
    recharge()         余额充值（模拟，不接支付渠道）
    change_password()  改密码，必须验原密码
"""
from datetime import datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models.address import Address
from app.models.cart import Cart
from app.models.favorite import Favorite
from app.models.users import User
from app.service import order_service
from app.service.exceptions import BadRequestError
from app.utils.security import hash_password, verify_password

# 单笔充值的上限（元）。防手滑，不是业务规则
MAX_RECHARGE = Decimal("50000")


def summary(db: Session, current: User) -> dict:
    """会员中心首页：余额 + 订单角标 + 收藏/购物车/地址数量

    五个 count 各一条 SQL。听着多，但都是走索引的 COUNT，
    比"前端分别请求五个接口"好得多 —— 那样要五个 HTTP 往返 + 五次鉴权。
    """
    return {
        "id": current.id,
        "username": current.username,
        "nickname": current.nickname,
        "avatar_url": current.avatar_url,
        "phone": current.phone,
        "balance": float(current.balance or 0),
        "role": current.role,
        "created_at": current.created_at,
        "order_counts": order_service.count_by_status(db, current),
        "favorite_count": db.query(Favorite).filter(Favorite.user_id == current.id).count(),
        "cart_count": db.query(Cart).filter(Cart.user_id == current.id).count(),
        "address_count": db.query(Address).filter(Address.user_id == current.id).count(),
    }


def recharge(db: Session, current: User, amount: float) -> dict:
    """余额充值（演示实现）

    锁用户行再加钱：和支付的扣款用同一把锁，避免
    "正在付款"和"正在充值"两个请求同时读余额、后写的覆盖先写的。
    """
    value = Decimal(str(amount)).quantize(Decimal("0.01"))
    if value <= 0:
        raise BadRequestError("充值金额必须大于 0")
    if value > MAX_RECHARGE:
        raise BadRequestError(f"单笔充值不能超过 {MAX_RECHARGE:.0f} 元")

    user = db.query(User).filter(User.id == current.id).with_for_update().first()
    before = Decimal(user.balance or 0)
    user.balance = before + value
    db.commit()
    db.refresh(user)

    return {
        "message": "充值成功",
        "amount": float(value),
        "balance_before": float(before),
        "balance": float(user.balance),
        "paid_at": datetime.now(),
    }


def change_password(
    db: Session, current: User, old_password: str, new_password: str
) -> dict:
    """改密码：验原密码 + 新旧不能相同

    改完**不作废现有 token**（没做 token 黑名单）。真实项目里改密码应该
    让其他设备的登录全部失效，那需要一张 revoked_tokens 表或者把
    "密码最后修改时间"编进 JWT 一起校验。现在没这个需求，写在这里备查。
    """
    if not verify_password(old_password, current.password_hash):
        raise BadRequestError("原密码不正确")
    if old_password == new_password:
        raise BadRequestError("新密码不能和原密码相同")

    user = db.query(User).filter(User.id == current.id).first()
    user.password_hash = hash_password(new_password)
    db.commit()
    return {"message": "密码已修改，请用新密码重新登录"}
