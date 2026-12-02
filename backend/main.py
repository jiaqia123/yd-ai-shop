"""云东AI购 · 后端入口

启动方式（在 backend 目录下）：
    uvicorn main:app --reload
    # 或
    python main.py

访问：
    http://127.0.0.1:8000/          前端首页（登录）
    http://127.0.0.1:8000/docs      Swagger 接口文档
"""
import os
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

BASE_DIR = Path(__file__).resolve().parent

# 必须在导入 app.* 之前加载 .env
load_dotenv(BASE_DIR / ".env")

from app.db.postgres import Base, SessionLocal, engine  # noqa: E402
from app.models.address import Address  # noqa: E402,F401  （导入才能注册到 Base.metadata）
from app.models.banners import Banner  # noqa: E402,F401  （导入才能注册到 Base.metadata）
from app.models.cart import Cart  # noqa: E402,F401  （导入才能注册到 Base.metadata）
from app.models.categories import Category  # noqa: E402,F401  （导入才能注册到 Base.metadata）
from app.models.favorite import Favorite  # noqa: E402,F401  （导入才能注册到 Base.metadata）
from app.models.goods import Goods, GoodsSku  # noqa: E402,F401  （导入才能注册到 Base.metadata）
from app.models.orders import Order, OrderItem  # noqa: E402,F401  （导入才能注册到 Base.metadata）
from app.models.regions import Region  # noqa: E402,F401  （导入才能注册到 Base.metadata）
from app.models.users import User  # noqa: E402,F401  （导入才能注册到 Base.metadata）
from app.models.ai_guide import GuideSession, CheckoutPreview, GuideOperation  # noqa: E402,F401
from app.models.customer_service import CsMessage, CsSession, CsTicket  # noqa: E402,F401  （客服会话/消息/工单，schema=cs）
from app.utils.cs_config import CS_SCHEMA  # noqa: E402
from app.router import ALL_ROUTERS  # noqa: E402
from app.service import user_service  # noqa: E402
from app.service.exceptions import ServiceError  # noqa: E402

# 初始管理员账号
INIT_ADMIN_USERNAME = os.getenv("INIT_ADMIN_USERNAME", "admin")
INIT_ADMIN_PASSWORD = os.getenv("INIT_ADMIN_PASSWORD", "admin123")


def ensure_default_admin() -> User | None:
    """建表后兜底一个初始管理员。具体规则在 user_service 里。"""
    db = SessionLocal()
    try:
        return user_service.ensure_default_admin(
            db, INIT_ADMIN_USERNAME, INIT_ADMIN_PASSWORD
        )
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 启动时建表（已存在则跳过），不需要手动执行 SQL
    # cs 是独立 schema，SQLAlchemy 只建表不建 schema，所以先补一句；否则客服表建不出来
    with engine.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {CS_SCHEMA}"))
    Base.metadata.create_all(bind=engine, tables=[t for t in Base.metadata.sorted_tables if not t.name.startswith("ai_")])

    created = ensure_default_admin()
    if created:
        print("=" * 56)
        print(f"[init] 已创建初始管理员：{created.username} / {INIT_ADMIN_PASSWORD}")
        print("=" * 56)

    yield


app = FastAPI(
    title="云东AI购 · 后端接口",
    version="1.1.0",
    description=(
        "用户模块：增删改查 + JWT 登录 + 七牛云头像\n"
        "看板模块：今日/累计 GMV、订单、用户数 + 近 N 日趋势 + 待办\n"
        "轮播图模块：增删改查 + 上下移排序 + 定时上下线\n"
        "分类模块：两级分类 + 二级筛选属性\n"
        "商品模块：SPU + SKU（按分类筛选属性生成规格组合）\n"
        "订单模块：主从两表 + 商品快照 + 状态机（发货 / 收货 / 退款 / 取消）\n"
        "区划模块：省 / 市 / 区三级树 + 行政区划代码（下单地址三级联动用）"
    ),
    lifespan=lifespan,
)

# 允许前端单独起服务（如 VS Code Live Server）时跨域访问
# 生产环境请把 allow_origins 收紧成具体域名
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(ServiceError)
async def service_error_handler(request: Request, exc: ServiceError):
    """把 Service 层的业务异常统一翻译成 HTTP 响应

    返回体固定 {"detail": "..."}，和 FastAPI 自带的 HTTPException 保持同一种格式，
    前端那套解析逻辑不用区分错误是框架抛的还是业务抛的。
    """
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.message, **({"code": exc.code} if hasattr(exc, "code") else {})},
    )


# ==================== 业务路由 ====================
# 路由按权限分目录，注册顺序在 routers 里定好了（app/router/__init__.py）：
#   comment/  通用     /auth /banners /categories/tree /goods /regions/tree /upload/avatar /books
#   admin/    管理端   /admin/*（+ /upload/banner|category|goods，前缀例外）
#   users.py  普通用户 /users/me*
# 加资源不要往这里加行，去对应目录的 __init__.py 里加进 routers 列表。
for _router in ALL_ROUTERS:
    app.include_router(_router)


@app.get("/api/health", tags=["系统"], summary="健康检查")
def health():
    return {"status": "ok", "service": "yd_ai_shop"}


# ==================== 静态前端 ====================
# 两个前端各是一个独立的 Vite 工程，挂的是它们的构建产物（dist/）：
#   frontend_admin/dist  ->  /admin/   运营后台（React + antd，HashRouter）
#   frontend_web/dist    ->  /          前台商城（React + antd，HashRouter）
#
# 改了前端代码要重新 npm run build，后端正的是 dist 的静态文件，不是 src。
# 路由是 hash 的（#/dashboard、#/goods/12），所以这里不需要任何 SPA fallback：
# 浏览器永远只请求 "/" 和 "/admin/"，深链接都在 # 后面。

ROOT_DIR = BASE_DIR.parent
ADMIN_DIR = ROOT_DIR / "frontend_admin" / "dist"
FRONTEND_DIR = ROOT_DIR / "frontend_web" / "dist"


# 旧链接兜底：管理后台以前在 /admin.html，避免书签直接 404
@app.get("/admin.html", include_in_schema=False)
def legacy_admin_page():
    return RedirectResponse("/admin/", status_code=307)


# 少写一个斜杠也要能用（StaticFiles 对 "/admin" 会 404）
@app.get("/admin", include_in_schema=False)
def admin_no_slash():
    return RedirectResponse("/admin/", status_code=307)


# 原生版遗留的共用资源（assets/）已随 React 化一并移除；两个前端各自打包，不再挂载旧资源。
# 注意：前台的构建产物里 Vite 默认把 js/css 放在 dist/assets/ 下，页面写死 /assets/index-xxx.js，
# 所以这里**不能**占住 /assets 这个路径，否则前台自己的 js 会 404 → 白屏。

# 管理后台。
# 注意：Mount 是按注册顺序匹配的，/admin 必须排在 API 路由之后，
# 否则 /admin/users 这些接口会被静态目录一起吃掉（返回 404 而不是 JSON）。
if ADMIN_DIR.is_dir():
    app.mount("/admin", StaticFiles(directory=str(ADMIN_DIR), html=True), name="admin")
else:
    print(f"[warn] 管理后台构建产物不存在：{ADMIN_DIR}\n       先在 frontend_admin 下执行 npm run build")

# 前台。必须最后挂 "/"，否则会把上面所有路径吃掉。
if FRONTEND_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
else:
    print(f"[warn] 前台构建产物不存在：{FRONTEND_DIR}\n       先在 frontend_web 下执行 npm run build")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
