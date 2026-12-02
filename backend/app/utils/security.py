"""密码哈希与 JWT 工具

密码存储：bcrypt（不可逆哈希，数据库里只存 hash，不存明文）
登录凭证：JWT，登录成功签发，前端后续请求放在 Authorization: Bearer <token> 里
"""
import base64
import hashlib
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import bcrypt
import jwt
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

SECRET_KEY = os.getenv("JWT_SECRET", "dev-secret-change-me")
ALGORITHM = "HS256"
EXPIRE_MINUTES = int(os.getenv("JWT_EXPIRE_MINUTES", "1440"))  # 默认 24 小时


def _prepare(password: str) -> bytes:
    """先 SHA-256 再 base64，把任意长度密码压成固定 44 字节。

    bcrypt 只处理 72 字节以内的输入，超过会直接抛 ValueError；
    中文密码一个字符占 3 字节，24 个汉字就超了，所以必须先预哈希。
    """
    return base64.b64encode(hashlib.sha256(password.encode("utf-8")).digest())


def hash_password(password: str) -> str:
    """明文密码 -> 可直接入库的哈希串"""
    return bcrypt.hashpw(_prepare(password), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """校验密码，哈希格式异常时返回 False 而不是抛错"""
    try:
        return bcrypt.checkpw(_prepare(password), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def create_access_token(user_id: int, username: str, role: str) -> str:
    """签发 JWT"""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),  # sub 必须是字符串，PyJWT 2.x 会校验
        "username": username,
        "role": role,
        "iat": now,
        "exp": now + timedelta(minutes=EXPIRE_MINUTES),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def decode_access_token(token: str) -> dict | None:
    """解析 JWT，失败（过期/签名不对/格式错）统一返回 None"""
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.InvalidTokenError:
        return None
