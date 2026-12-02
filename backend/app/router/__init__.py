"""路由层 —— 目录即权限

    admin/        管理端    每个接口都过 require_admin（唯一 URL 例外：/upload/banner 那一组）
    comment/      通用      免登录、或要登录但不分角色（登录注册、前台只读、头像上传、books 示例）
    users.py      普通用户  /users/me*：只能操作「我」，路径里没有别人的 id
    cart.py       普通用户  /cart*：我的购物车，同上（用户编号从 token 取）
    address.py    普通用户  /address*：我的收货地址，同上
    favorites.py  普通用户  /favorites*：我的收藏，同上
    orders.py     普通用户  /orders/me*：我的订单 + 下单 + 支付

main.py 只做一件事：`for r in ALL_ROUTERS: app.include_router(r)`。
加新资源时别去改 main.py，在对应目录里写好文件、在它的 `__init__.py` 里加进 routers 列表就行。

⚠️ 顺序上唯一真正要紧的是 main.py 里静态目录的 mount：
   `app.mount("/", ...)` 必须排在所有 include_router 之后，否则会把 API 全吃掉。
   这里 routers 之间的先后无所谓，各 router 前缀互不相同。
"""
from app.router import admin, comment
from app.router.ai_checkout import router as ai_checkout_router
from app.router.address import router as address_router
from app.router.cart import router as cart_router
from app.router.favorites import router as favorites_router
from app.router.orders import router as orders_router
from app.router.users import router as users_router

# 三个分组，main.py 想分开注册也随时能拿
ADMIN_ROUTERS = admin.routers
COMMON_ROUTERS = comment.routers
USER_ROUTERS = [
    ai_checkout_router,
    users_router,
    cart_router,
    address_router,
    favorites_router,
    orders_router,
]

ALL_ROUTERS = [*COMMON_ROUTERS, *ADMIN_ROUTERS, *USER_ROUTERS]
