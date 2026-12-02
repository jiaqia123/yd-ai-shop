"""管理端用户接口（/admin/users）

进这个目录的条件只有一个：**每个接口都过 require_admin**。
没有"本人或管理员"这种混合权限 —— 那种接口属于 /users/me，在 app/router/users.py。

普通用户只能操作自己的接口：app/router/users.py（/users/me、/users/me/update）。
"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.deps import require_admin
from app.models.users import User
from app.schemas.users import UserAdminCreate, UserOut, UserPage, UserUpdate
from app.service import user_service

router = APIRouter(prefix="/admin/users", tags=["管理端·用户"])


# ====== 增 ======

@router.post("", response_model=UserOut, status_code=201, summary="新增用户")
def create_user(
    data: UserAdminCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    return user_service.create_by_admin(db, data)


# ====== 查（列表）=====

@router.get("", response_model=UserPage, summary="用户列表")
def list_users(
    page: int = Query(1, ge=1, description="页码，从 1 开始"),
    limit: int = Query(10, ge=1, le=100, description="每页条数"),
    keyword: str | None = Query(None, description="按用户名/昵称/手机号模糊搜索"),
    role: str | None = Query(None, description="角色筛选：admin / user"),
    is_enabled: bool | None = Query(None, description="状态筛选：true 正常 / false 已冻结"),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    total, rows = user_service.list_users(
        db, page=page, limit=limit, keyword=keyword, role=role, is_enabled=is_enabled
    )
    return UserPage(
        total=total,
        page=page,
        limit=limit,
        items=[UserOut.model_validate(u) for u in rows],
    )


# ====== 查（单个）=====

@router.get("/{user_id}", response_model=UserOut, summary="用户详情")
def read_user(
    user_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """管理员看任何人。归属校验已由 require_admin 前置完成，这里只做存在性检查。"""
    return user_service.get_user(db, user_id)


# ====== 改 ======

@router.post("/{user_id}/update", response_model=UserOut, summary="修改用户")
def update_user(
    user_id: int,
    data: UserUpdate,
    db: Session = Depends(get_db),
    current: User = Depends(require_admin),
):
    """管理员可改任意人的全部字段（余额、角色、冻结状态都能动）"""
    return user_service.update(db, user_id, data, current)


# ====== 删 ======

@router.post("/{user_id}/delete", summary="删除用户")
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    current: User = Depends(require_admin),
):
    """不能删自己，也不能删掉最后一个管理员"""
    return user_service.remove(db, user_id, current)
