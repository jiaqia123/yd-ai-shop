"""登录相关的业务规则

「校验凭证 -> 判断账号状态 -> 签发 token」这一串判断都在这里，
router 只负责把结果塞进 response_model。
"""
from sqlalchemy.orm import Session

from app.models.users import User
from app.schemas.users import LoginIn, TokenOut
from app.service.exceptions import ForbiddenError, UnauthorizedError
from app.utils.security import EXPIRE_MINUTES, create_access_token, verify_password


def authenticate(db: Session, username: str, password: str) -> User:
    """校验账号密码，通过则返回用户对象

    用户不存在和密码错误故意返回同一句话，
    否则别人可以拿报错信息逐个试探哪些用户名存在。
    """
    user = db.query(User).filter(User.username == (username or "").strip()).first()

    if user is None or not verify_password(password, user.password_hash):
        raise UnauthorizedError("用户名或密码错误")

    if not user.is_enabled:
        raise ForbiddenError("账号已被冻结，请联系管理员")

    return user


def login(db: Session, data: LoginIn) -> TokenOut:
    """登录：校验通过后签发 JWT"""
    user = authenticate(db, data.username, data.password)
    token = create_access_token(user.id, user.username, user.role)
    return TokenOut(
        access_token=token,
        expires_in=EXPIRE_MINUTES * 60,
        user=user,
    )
