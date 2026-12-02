"""普通用户路由（/users/me*）：只能操作「我」

这是 router 根目录里唯一的正式业务文件 —— 根目录 = 普通用户接口，
既不需要管理员权限、也不是"谁都能看"的公开数据，而是**登录后操作自己**。

路径里没有 id —— 服务端一律用 token 解出来的 current.id。
前端根本没有机会传别人的 id，越权参数在协议层面就不存在。

对照关系：
    读自己走 comment/auth.py 的 GET /auth/me（会话接口，所有角色通用）
    改自己走这里          的 POST /users/me/update
    管别人走 admin/users.py 的 /admin/users/{id}/*（全部 require_admin）
"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.deps import get_current_user
from app.models.users import User
from app.schemas.users import (
    MemberSummaryOut,
    PasswordChangeIn,
    RechargeIn,
    UserOut,
    UserUpdate,
)
from app.service import member_service, user_service

router = APIRouter(prefix="/users", tags=["我的"])


@router.get("/me", response_model=UserOut, summary="我的资料")
def read_me(current: User = Depends(get_current_user)):
    """和 /auth/me 返回同一份数据：
    /auth/me 用于前端启动时验证 token 还有效（登录态引导），
    /users/me 用于个人中心读「我的资源」。两者都只是直出 current，不含任何规则。
    """
    return current


@router.post("/me/update", response_model=UserOut, summary="修改我的资料")
def update_me(
    data: UserUpdate,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """普通用户只能改 手机号/昵称/头像；密码走 /users/me/password，余额和角色一律 403"""
    return user_service.update(db, current.id, data, current)


@router.get("/me/summary", response_model=MemberSummaryOut, summary="会员中心汇总")
def read_my_summary(
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """余额 + 各状态订单数 + 收藏/购物车/地址数量，一次给齐

    会员中心首页有六张卡片，逐个请求就是六条并发 + 六次鉴权。
    """
    return member_service.summary(db, current)


@router.post("/me/recharge", summary="余额充值（演示）")
def recharge_my_balance(
    data: RechargeIn,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """不接支付渠道，直接加余额，用于把「余额支付」这条链路跑通

    返回充前 / 充后余额，前端不用再请求一次资料刷数字。
    """
    return member_service.recharge(db, current, data.amount)


@router.post("/me/password", summary="修改密码（需验证原密码）")
def change_my_password(
    data: PasswordChangeIn,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """改密码必须验原密码

    注意 /users/me/update 已经不再接受 password 字段 ——
    「只要登录态就能改密码」等于拿到一台没锁屏的电脑就能把号锁死。
    """
    return member_service.change_password(
        db, current, data.old_password, data.new_password
    )
