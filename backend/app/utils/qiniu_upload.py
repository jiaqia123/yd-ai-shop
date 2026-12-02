"""七牛云对象存储（Kodo）上传工具

头像等图片统一存七牛，数据库里只存返回的 URL，不把图片二进制塞进 Postgres。
"""
import os
import uuid
from pathlib import Path

from dotenv import load_dotenv
from qiniu import Auth, put_data

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

ACCESS_KEY = os.getenv("QINIU_ACCESS_KEY")
SECRET_KEY = os.getenv("QINIU_SECRET_KEY")
BUCKET_NAME = os.getenv("QINIU_BUCKET")
DOMAIN = (os.getenv("QINIU_DOMAIN") or "").rstrip("/")
# 七牛测试域名只支持 http，https 会报证书不匹配
SCHEME = os.getenv("QINIU_SCHEME", "http").rstrip(":/")

# 允许的图片类型 -> 统一扩展名
ALLOWED_TYPES = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
}
MAX_SIZE = 5 * 1024 * 1024  # 5MB

_auth = Auth(ACCESS_KEY, SECRET_KEY)


class QiniuNotConfigured(Exception):
    """七牛参数缺失"""


def is_configured() -> bool:
    return all([ACCESS_KEY, SECRET_KEY, BUCKET_NAME, DOMAIN])


def build_url(key: str) -> str:
    """把 key 拼成可访问地址；DOMAIN 里若已自带协议头则原样用"""
    if DOMAIN.startswith(("http://", "https://")):
        return f"{DOMAIN}/{key}"
    return f"{SCHEME}://{DOMAIN}/{key}"


def upload_image(
    data: bytes,
    content_type: str,
    prefix: str = "yd_ai_shop/avatars",
    max_size: int = MAX_SIZE,
) -> dict:
    """上传一张图片，返回 {key, hash, url}

    校验放在这里，调用方不用重复写。
    prefix 决定七牛上的目录（avatars / banners），max_size 允许不同场景给不同上限。
    """
    if not is_configured():
        raise QiniuNotConfigured("七牛云配置不完整，请检查 backend/.env 里的 QINIU_* 项")

    ext = ALLOWED_TYPES.get((content_type or "").lower())
    if not ext:
        raise ValueError(f"不支持的图片类型: {content_type or '未知'}，仅支持 jpg/png/gif/webp")

    if not data:
        raise ValueError("上传的文件是空的")

    if len(data) > max_size:
        raise ValueError(f"图片超过 {max_size // 1024 // 1024}MB 上限")

    # uuid 命名，避免重名互相覆盖
    key = f"{prefix}/{uuid.uuid4().hex}{ext}"
    token = _auth.upload_token(BUCKET_NAME, key, 3600)
    ret, info = put_data(token, key, data)

    if info.status_code != 200 or not ret:
        raise RuntimeError(f"七牛上传失败: status={info.status_code} error={info.error}")

    return {
        "key": ret["key"],
        "hash": ret.get("hash"),
        "url": build_url(ret["key"]),
    }
