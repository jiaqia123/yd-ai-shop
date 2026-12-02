"""管理端路由（/admin/*）

**进这个目录的条件只有一个：每个接口都过 `Depends(require_admin)`。**
目录本身就是一道声明式防线 —— 想知道"普通用户能不能调"，不用读函数体，看它住在哪。

两个需要注意的地方：

1. `upload.py` 的前缀是 `/upload`，不带 `/admin`。这是全目录唯一的 URL 例外，
   两个前端和回归测试都写死了这组路径，改它要同步动三处、零收益。
   权限照样逐个用 require_admin 挡住，只是 URL 没搬。

2. 同名资源在 `app/router/comment/` 下还有一份「只读/公开」的部分
   （banners、categories、goods、regions、upload）。同一个 service，
   两个入口，权限差在 require_admin 上。不要在 admin 的 router 上加查询参数
   去兼前台 —— 一处 200 一处 401，肉眼分不出谁是谁。

顺着 url 就能反查文件：
    /admin/dashboard  -> admin/dashboard.py
    /admin/users      -> admin/users.py
    /admin/orders     -> admin/orders.py
"""
from app.router.admin import (
    analysis,
    banners,
    categories,
    cs,
    dashboard,
    goods,
    orders,
    regions,
    track,
    upload,
    users,
)

# 顺序只影响 /docs 里的分组先后，不影响路由匹配（各 router 前缀互不相同）
routers = [
    dashboard.router,   # /admin/dashboard
    users.router,       # /admin/users
    banners.router,     # /admin/banners
    categories.router,  # /admin/categories
    goods.router,       # /admin/goods
    orders.router,      # /admin/orders
    regions.router,     # /admin/regions
    upload.router,      # /upload/banner|category|goods   ← 前缀例外，见上
    cs.router,          # /admin/cs/sessions|kb  （坐席工作台 + 知识库）
    analysis.router,    # /admin/analysis/runs    （经营分析中心，LangGraph 多智能体）
    track.router,       # /admin/track/*          （行为分析：埋点聚合与明细）
]
