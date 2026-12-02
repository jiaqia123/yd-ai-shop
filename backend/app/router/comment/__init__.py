"""通用路由（通用 = 不区分角色，不是"注释"）

放进来的是两类接口：

1. **完全公开**：`/auth/register`、`/auth/login`、`/banners`、`/categories/tree`、
   `/goods`、`/goods/{id}`、`/regions/tree`、`/upload/avatar` —— 游客直接能调。
2. **要登录但不分角色**：`/auth/me`，后台和前台都拿它校准登录态。

判断标准一句话：**这个接口的权限，跟"你是不是管理员"有没有关系？**
   没关系 → comment/          （游客能看，或者谁都调、返回自己的数据）
   必须是管理员 → admin/       （每个端点都过 require_admin）
   必须是"本人" → 根目录 users.py（路径里没有 id，服务端用 current.id）

同一份数据往往在两个目录各有一个入口，比如商品：
    comment/goods.py   GET /goods          ← 已上架 + 分类可见
    admin/goods.py     GET /admin/goods    ← 全部，含已下架
两者共用 goods_service，差别只在 `require_admin` 和 service 里那个 `only_on_sale` 开关。
**不要**在同一个 router 上挂查询参数来"顺带支持前台" —— 会出现同一 URL 有时 200 有时 401。
"""
from app.router.comment import (
    auth,
    ai_guide,
    ai_voice,
    banners,
    books,
    categories,
    cs,
    goods,
    pay,
    regions,
    track,
    upload,
)

# 顺序只影响 /docs 里的分组先后，不影响路由匹配（各 router 前缀互不相同）
routers = [
    ai_guide.router,
    ai_voice.router,   # /api/ai/voice/asr|tts  （语音导购：听写与播报）
    cs.router,         # /api/cs   （在线客服：政策问答 + 转人工）
    auth.router,       # /auth/register|login|me
    banners.router,    # /banners
    categories.router, # /categories/tree
    goods.router,      # /goods、/goods/{id}
    regions.router,    # /regions/tree
    upload.router,     # /upload/avatar
    pay.router,        # /pay/alipay/return  （支付宝同步回跳，免登录）
    track.router,      # /track  （前台行为埋点上报，免登录）
    books.router,      # /books  （学习示例，非商城业务）
]
