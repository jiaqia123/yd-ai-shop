"""用户模块的业务规则

这里回答的全是「按什么规则做成」，跟 URL 无关：
    · 用户名/手机号必须唯一
    · 昵称不填就用用户名兜底
    · 注册入口写死 role=user（防止被人塞 role=admin 注册出管理员）
    · 普通用户只能改自己的 密码/手机号/昵称/头像
    · 管理员不能冻结自己、不能降级自己、不能删自己
    · 系统至少保留一个可用管理员
    · 余额一律用 Decimal，不用 float

不 import fastapi，不抛 HTTPException。
"""
from decimal import Decimal

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.models.users import User
from app.schemas.users import UserAdminCreate, UserCreate, UserUpdate
from app.service.exceptions import BadRequestError, ForbiddenError, NotFoundError
from app.utils.security import hash_password

# 普通用户自己能改的字段（余额、角色、冻结状态只有管理员能动）
#
# password 故意**不在**这里：只要登录态就能改密码，等于拿到一台没锁屏的电脑
# 就能把账号锁死。改密码走 POST /users/me/password（member_service.change_password），
# 那一条要求验原密码。管理员给他人重置密码不受影响，走 /admin/users/{id}/update。
SELF_EDITABLE = {"phone", "nickname", "avatar_url"}
# 这几个文本字段允许传空字符串表示清空（落库为 NULL）
NULLABLE_TEXT = {"phone", "nickname", "avatar_url"}


# ==================== 内部工具 ====================

def _normalize_text(value: str | None) -> str | None:
    """去空格；空字符串视为清空 -> None"""
    return (value or "").strip() or None


def _ensure_username_free(db: Session, username: str) -> None:
    if db.query(User).filter(User.username == username).first():
        raise BadRequestError(f"用户名「{username}」已被占用")


def _ensure_phone_free(
    db: Session,
    phone: str | None,
    *,
    exclude_id: int | None = None,
    message: str = "该手机号已被注册",
) -> None:
    """手机号唯一性检查。空值直接放过（允许不填手机号）。

    exclude_id 用于「改自己资料」时排除自己那条记录。
    """
    if not phone:
        return
    query = db.query(User).filter(User.phone == phone)
    if exclude_id is not None:
        query = query.filter(User.id != exclude_id)
    if query.first():
        raise BadRequestError(message)


# ==================== 查 ====================

def get_user(db: Session, user_id: int) -> User:
    """按 id 取用户，取不到就 404"""
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise NotFoundError("用户不存在")
    return user


def get_detail(db: Session, user_id: int, viewer: User) -> User:
    """详情：管理员能看任何人，普通用户只能看自己"""
    user = get_user(db, user_id)
    if viewer.role != "admin" and viewer.id != user_id:
        raise ForbiddenError("只能查看自己的资料")
    return user


def list_users(
    db: Session,
    *,
    page: int = 1,
    limit: int = 10,
    keyword: str | None = None,
    role: str | None = None,
    is_enabled: bool | None = None,
) -> tuple[int, list[User]]:
    """分页查询，返回 (总数, 当前页数据)

    排序固定 id 倒序，新注册的排前面。
    """
    query = db.query(User)

    if keyword and keyword.strip():
        like = f"%{keyword.strip()}%"
        query = query.filter(
            or_(
                User.username.ilike(like),
                User.nickname.ilike(like),
                User.phone.ilike(like),
            )
        )
    if role:
        query = query.filter(User.role == role)
    if is_enabled is not None:
        query = query.filter(User.is_enabled == is_enabled)

    total = query.count()
    rows = (
        query.order_by(User.id.desc())
        .offset((page - 1) * limit)
        .limit(limit)
        .all()
    )
    return total, rows


# ==================== 增 ====================

def register(db: Session, data: UserCreate) -> User:
    """注册：角色固定 user，余额固定 0，管理员不能从注册接口长出来"""
    username = data.username.strip()
    if not username:
        raise BadRequestError("用户名不能为空")
    _ensure_username_free(db, username)

    phone = _normalize_text(data.phone)
    _ensure_phone_free(db, phone)

    user = User(
        username=username,
        password_hash=hash_password(data.password),
        phone=phone,
        nickname=_normalize_text(data.nickname) or username,
        avatar_url=_normalize_text(data.avatar_url),
        balance=Decimal("0"),
        role="user",
        is_enabled=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def create_by_admin(db: Session, data: UserAdminCreate) -> User:
    """管理员新增用户：可以指定角色、余额、启用状态"""
    username = data.username.strip()
    if not username:
        raise BadRequestError("用户名不能为空")
    _ensure_username_free(db, username)

    phone = _normalize_text(data.phone)
    _ensure_phone_free(db, phone)

    user = User(
        username=username,
        password_hash=hash_password(data.password),
        phone=phone,
        nickname=_normalize_text(data.nickname) or username,
        avatar_url=_normalize_text(data.avatar_url),
        balance=Decimal(str(data.balance)),
        role=data.role,
        is_enabled=data.is_enabled,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def ensure_default_admin(db: Session, username: str, password: str) -> User | None:
    """库里一个管理员都没有时创建初始管理员；已有则跳过（返回 None）

    放在 service 而不是 main，是因为「要有初始管理员」也是业务规则。
    """
    if db.query(User).filter(User.role == "admin").first():
        return None

    admin = User(
        username=username,
        password_hash=hash_password(password),
        nickname="超级管理员",
        balance=Decimal("0"),
        role="admin",
        is_enabled=True,
    )
    db.add(admin)
    db.commit()
    db.refresh(admin)
    return admin


# ==================== 改 ====================

def update(db: Session, user_id: int, data: UserUpdate, operator: User) -> User:
    """修改用户

    权限矩阵：
        管理员 -> 可改任意人任意字段
        普通用户 -> 只能改自己，且限于 SELF_EDITABLE

    管理员自保：不能把自己冻结 / 降级，否则后台就没人管了。
    """
    user = get_user(db, user_id)
    is_admin = operator.role == "admin"

    if not is_admin and operator.id != user_id:
        raise ForbiddenError("只能修改自己的资料")

    # exclude_unset：只处理前端真正传上来的字段
    payload = data.model_dump(exclude_unset=True)
    # 显式传 null 视为「不修改」，避免把 NOT NULL 字段写成 NULL
    payload = {k: v for k, v in payload.items() if v is not None}

    if not is_admin:
        forbidden = set(payload) - SELF_EDITABLE
        if "password" in forbidden:
            # 给一条能直接照做的提示，而不是"无权修改字段：password"
            raise BadRequestError(
                "修改密码请使用「修改密码」接口（POST /users/me/password），需要验证原密码"
            )
        if forbidden:
            raise ForbiddenError(f"无权修改字段：{', '.join(sorted(forbidden))}")

    if is_admin and operator.id == user_id:
        if payload.get("is_enabled") is False:
            raise BadRequestError("不能冻结自己的账号")
        if payload.get("role") == "user":
            raise BadRequestError("不能取消自己的管理员权限")

    # 密码单独处理：只存哈希
    if "password" in payload:
        user.password_hash = hash_password(payload.pop("password"))

    # 余额用 Decimal 承接，避免浮点误差
    if "balance" in payload:
        user.balance = Decimal(str(payload.pop("balance")))

    # 文本字段：空字符串 == 清空
    for field in NULLABLE_TEXT & set(payload):
        payload[field] = _normalize_text(payload[field])

    _ensure_phone_free(
        db,
        payload.get("phone"),
        exclude_id=user_id,
        message="该手机号已被其他用户使用",
    )

    for key, value in payload.items():
        setattr(user, key, value)

    db.commit()
    db.refresh(user)
    return user


# ==================== 删 ====================

def remove(db: Session, user_id: int, operator: User) -> dict:
    """删除用户

    两条保护：
        1. 不能删自己（避免手滑把自己锁在外面）
        2. 删除的是管理员时，必须至少还剩一个可用管理员
    """
    if user_id == operator.id:
        raise BadRequestError("不能删除自己的账号")

    user = get_user(db, user_id)

    if user.role == "admin":
        admin_count = (
            db.query(User)
            .filter(User.role == "admin", User.is_enabled.is_(True))
            .count()
        )
        if admin_count <= 1:
            raise BadRequestError("系统至少要保留一个管理员")

    username = user.username
    db.delete(user)
    db.commit()
    return {"message": "删除成功", "id": user_id, "username": username}
