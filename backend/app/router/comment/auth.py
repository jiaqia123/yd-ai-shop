"""认证相关接口（/auth/*）

三件事：声明 URL、收参数、把 service 的结果套上 response_model。
所有判断（重名、密码对不对、账号是否冻结）都在 app/service/ 里。

为什么放 comment/ 而不是根目录：
    /auth/register、/auth/login 谁都能调（游客也要能注册）；
    /auth/me 需要 token，但**不分角色** —— 后台和前台都用它校准登录态。
    不专属于任何角色 = 通用，所以放这儿。角色私有的能力在 admin/ 和 users.py。
"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.deps import get_current_user
from app.models.users import User
from app.schemas.users import LoginIn, TokenOut, UserCreate, UserOut
from app.service import auth_service, user_service

router = APIRouter(prefix="/auth", tags=["认证"])


@router.post("/register", response_model=UserOut, status_code=201, summary="注册")
def register(data: UserCreate, db: Session = Depends(get_db)):
    """注册新用户。角色固定为 user，余额固定为 0，管理员不能通过注册接口注册出来。"""
    return user_service.register(db, data)


@router.post("/login", response_model=TokenOut, summary="登录")
def login(data: LoginIn, db: Session = Depends(get_db)):
    """登录成功返回 JWT，前端后续请求带上 Authorization: Bearer <token>"""
    return auth_service.login(db, data)


@router.get("/me", response_model=UserOut, summary="当前登录用户")
def read_me(current: User = Depends(get_current_user)):
    return current
