from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# 手机号：11 位，1 开头，第二位 3-9
PHONE_PATTERN = r"^1[3-9]\d{9}$"


# ====== 创建 ======

class UserCreate(BaseModel):
    """注册用：角色固定 user、余额固定 0，前端传不了"""

    username: str = Field(min_length=3, max_length=50, description="用户名，全局唯一")
    password: str = Field(min_length=6, max_length=64, description="密码，6-64 位")
    phone: str | None = Field(default=None, pattern=PHONE_PATTERN, description="手机号")
    nickname: str | None = Field(default=None, max_length=50, description="昵称")
    avatar_url: str | None = Field(default=None, max_length=500, description="头像地址")


class UserAdminCreate(UserCreate):
    """管理员新增用户：可以额外指定角色、余额、启用状态"""

    role: Literal["admin", "user"] = "user"
    balance: float = Field(default=0, ge=0, description="账户余额，不能为负")
    is_enabled: bool = True


# ====== 更新 ======

class UserUpdate(BaseModel):
    """更新：所有字段可不传，不传即不修改（None 表示不动）

    想清空手机号/昵称/头像，传空字符串 ""，路由里会转成 NULL。
    """

    password: str | None = Field(default=None, min_length=6, max_length=64)
    phone: str | None = Field(default=None, max_length=20)
    nickname: str | None = Field(default=None, max_length=50)
    avatar_url: str | None = Field(default=None, max_length=500)
    balance: float | None = Field(default=None, ge=0)
    role: Literal["admin", "user"] | None = None
    is_enabled: bool | None = None


# ====== 输出 ======

class UserOut(BaseModel):
    """对外返回：绝对不含 password_hash"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    phone: str | None = None
    nickname: str | None = None
    avatar_url: str | None = None
    balance: float = 0
    role: str = "user"
    is_enabled: bool = True
    created_at: datetime
    updated_at: datetime


class UserPage(BaseModel):
    """分页结果"""

    total: int
    page: int
    limit: int
    items: list[UserOut]


# ====== 登录 ======

class LoginIn(BaseModel):
    username: str = Field(min_length=1)
    password: str = Field(min_length=1)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int = Field(description="有效期（秒）")
    user: UserOut


class UploadOut(BaseModel):
    """图片上传返回"""

    key: str
    hash: str | None = None
    url: str


# ====== 会员中心 ======

class RechargeIn(BaseModel):
    """余额充值（演示用：不接支付渠道，直接加余额）

    上限 5 万是防手滑 —— 输入框里多打几个 0 不至于让人一次充进一千万。
    真实项目这里应该是一个"创建充值单 -> 跳支付 -> 回调入账"的流程，
    金额同样不该由前端决定；现在的实现是模拟，所以只做了范围校验。
    """

    amount: float = Field(gt=0, le=50000, description="充值金额，0 < amount ≤ 50000")


class PasswordChangeIn(BaseModel):
    """修改密码：必须验原密码

    和 /users/me/update 里带 password 的旧做法不同 ——
    只要登录态就能改密码，等于拿到一个没锁屏的浏览器就能把号锁死。
    """

    old_password: str = Field(min_length=1, description="原密码")
    new_password: str = Field(min_length=6, max_length=64, description="新密码，6-64 位")


class MemberSummaryOut(BaseModel):
    """会员中心首页的一组数字

    一次请求全给齐：余额 + 各状态订单数 + 收藏数 + 购物车数 + 地址数。
    让前端按卡片逐个请求的话，一进个人中心就是六条并发。
    """

    id: int
    username: str
    nickname: str | None = None
    avatar_url: str | None = None
    phone: str | None = None
    balance: float = 0
    role: str = "user"
    created_at: datetime
    order_counts: dict[str, int] = Field(default_factory=dict, description="各状态订单数 + total")
    favorite_count: int = 0
    cart_count: int = 0
    address_count: int = 0
