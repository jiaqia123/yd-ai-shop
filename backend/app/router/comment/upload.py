"""文件上传 · 公开入口（POST /upload/avatar）

只有这一个：注册页还没登录就要能传头像，所以不能挂鉴权。
管理员的三个上传入口（banner / category / goods）在 app/router/admin/upload.py。
"""
from fastapi import APIRouter, File, UploadFile

from app.schemas.users import UploadOut
from app.service import upload_service

router = APIRouter(prefix="/upload", tags=["上传（公开）"])


@router.post("/avatar", response_model=UploadOut, summary="上传头像到七牛云")
async def upload_avatar(file: UploadFile = File(...)):
    """接收一张图片，传七牛，返回可访问 URL（公开接口）"""
    data = await file.read()
    return upload_service.upload_avatar(data, file.content_type)
