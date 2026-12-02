"""上传业务规则

图片类型/大小校验本身在 utils/qiniu_upload.py（那是「怎么传」的技术细节），
这里多做两件事：
    1. 把七牛的三种失败翻译成业务异常，router 不用认识 QiniuNotConfigured 这种底层类型
    2. 按用途分目录、分大小上限（头像 5MB / 轮播图 8MB）
"""
from app.service.exceptions import BadRequestError, ServerError, UpstreamError
from app.utils.qiniu_upload import QiniuNotConfigured, upload_image

AVATAR_MAX_SIZE = 5 * 1024 * 1024   # 5MB
BANNER_MAX_SIZE = 8 * 1024 * 1024   # 8MB，轮播图分辨率高、体积大一些
CATEGORY_MAX_SIZE = 3 * 1024 * 1024 # 3MB，分类图标在列表里只有几十像素，用不着大图
GOODS_MAX_SIZE = 8 * 1024 * 1024    # 8MB，商品封面要撑起卡片和大图详情


def _upload(data: bytes, content_type: str | None, *, prefix: str, max_size: int) -> dict:
    """统一的"传图 + 翻译异常"流程"""
    try:
        return upload_image(data, content_type, prefix=prefix, max_size=max_size)
    except QiniuNotConfigured as exc:      # 配置缺失 -> 500，是运维问题
        raise ServerError(str(exc)) from exc
    except ValueError as exc:              # 类型不对/空文件/超过上限 -> 400，是用户问题
        raise BadRequestError(str(exc)) from exc
    except RuntimeError as exc:            # 七牛返回非 200 -> 502，是上游问题
        raise UpstreamError(str(exc)) from exc


def upload_avatar(data: bytes, content_type: str | None) -> dict:
    """上传头像，返回 {key, hash, url}"""
    return _upload(data, content_type, prefix="yd_ai_shop/avatars", max_size=AVATAR_MAX_SIZE)


def upload_banner(data: bytes, content_type: str | None) -> dict:
    """上传轮播图，返回 {key, hash, url}"""
    return _upload(data, content_type, prefix="yd_ai_shop/banners", max_size=BANNER_MAX_SIZE)


def upload_category(data: bytes, content_type: str | None) -> dict:
    """上传分类图标，返回 {key, hash, url}"""
    return _upload(data, content_type, prefix="yd_ai_shop/categories", max_size=CATEGORY_MAX_SIZE)


def upload_goods(data: bytes, content_type: str | None) -> dict:
    """上传商品图（封面 / SKU 图共用这一个入口），返回 {key, hash, url}"""
    return _upload(data, content_type, prefix="yd_ai_shop/goods", max_size=GOODS_MAX_SIZE)
