"""文件上传 · 管理端（/upload/banner、/upload/category、/upload/goods）

⚠️ 这是 admin/ 目录里唯一 URL 不带 /admin 前缀的文件。
    两个前端（frontend_admin / frontend_web）和 358 项回归都写死了 /upload/banner 这组路径，
    为了"URL 好看"去改前缀要同步动两个工程 + 测试，收益为零，所以保持原样。
    权限不靠前缀、靠每个端点的 Depends(require_admin) —— 这一点没有妥协。

公开的那个 /upload/avatar（注册页还没登录就要能传头像）在 app/router/comment/upload.py。

生产环境建议改成七牛直传：前端拿一个作用域受限的上传凭证直接传，
后端只负责发凭证，图片二进制不经过业务服务器。
"""
from fastapi import APIRouter, Depends, File, UploadFile

from app.deps import require_admin
from app.models.users import User
from app.schemas.users import UploadOut
from app.service import upload_service

router = APIRouter(prefix="/upload", tags=["上传·管理端"])


@router.post("/banner", response_model=UploadOut, summary="上传轮播图到七牛云")
async def upload_banner(
    file: UploadFile = File(...),
    _: User = Depends(require_admin),
):
    """轮播图单独一个目录（yd_ai_shop/banners），上限 8MB"""
    data = await file.read()
    return upload_service.upload_banner(data, file.content_type)


@router.post("/category", response_model=UploadOut, summary="上传分类图标到七牛云")
async def upload_category(
    file: UploadFile = File(...),
    _: User = Depends(require_admin),
):
    """分类图标单独一个目录（yd_ai_shop/categories），上限 3MB"""
    data = await file.read()
    return upload_service.upload_category(data, file.content_type)


@router.post("/goods", response_model=UploadOut, summary="上传商品图到七牛云")
async def upload_goods(
    file: UploadFile = File(...),
    _: User = Depends(require_admin),
):
    """商品封面和 SKU 图共用一个入口（yd_ai_shop/goods），上限 8MB"""
    data = await file.read()
    return upload_service.upload_goods(data, file.content_type)
