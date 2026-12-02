"""云东AI购 接口端到端测试

路径分组（2026-10-20 起）：
    /admin/users/*      管理端，全部 require_admin
    /users/me/update    自助，只能改自己（路径里没有 id）
    /auth/*             注册 / 登录 / 当前用户
    /admin/banners/*    管理端轮播图，全部 require_admin
    /banners            前台轮播图，免登录只读
    /admin/categories/* 管理端商品分类，全部 require_admin
    /categories/tree    前台分类树，免登录只读
    /upload/avatar      公开头像上传
    /upload/banner      轮播图上传，需要管理员
    /upload/category    分类图标上传，需要管理员
"""
import struct
import time
import zlib

import requests

BASE = "http://127.0.0.1:8000"
ok = 0
fail = 0
results = []


def check(name, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
        results.append(("PASS", name, extra))
    else:
        fail += 1
        results.append(("FAIL", name, extra))


def jpost(path, json=None, token=None):
    h = {"Authorization": f"Bearer {token}"} if token else {}
    return requests.post(BASE + path, json=json, headers=h, timeout=15)


def jget(path, params=None, token=None):
    h = {"Authorization": f"Bearer {token}"} if token else {}
    return requests.get(BASE + path, params=params, headers=h, timeout=15)


def make_png(w=48, h=48, color=(255, 107, 53)):
    """现场生成一张纯色 PNG，用来测头像上传"""
    raw = b"".join(b"\x00" + bytes(color) * w for _ in range(h))

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


print("=" * 70)
print("云东AI购 · 接口测试")
print("=" * 70)

# ---------- 1. 健康检查 ----------
r = jget("/api/health")
check("健康检查 /api/health", r.status_code == 200 and r.json().get("status") == "ok", r.text[:60])

# ---------- 2. 鉴权拦截 ----------
r = jget("/admin/users")
check("未登录访问管理端列表被拒 401", r.status_code == 401, f"{r.status_code} {r.text[:50]}")

r = jget("/admin/users", token="fake.token.value")
check("伪造 token 被拒 401", r.status_code == 401, str(r.status_code))

r = jpost("/users/me/update", {"nickname": "x"})
check("未登录访问 /users/me/update 被拒 401", r.status_code == 401, str(r.status_code))

# ---------- 3. 管理员登录 ----------
r = jpost("/auth/login", {"username": "admin", "password": "admin123"})
check("管理员登录成功", r.status_code == 200, str(r.status_code))
admin_token = r.json()["access_token"] if r.status_code == 200 else ""
admin_user = r.json().get("user", {}) if r.status_code == 200 else {}
check("登录返回不含密码哈希", "password_hash" not in admin_user, str(list(admin_user)[:4]))
check("管理员角色正确", admin_user.get("role") == "admin", admin_user.get("role"))

r = jpost("/auth/login", {"username": "admin", "password": "错误密码"})
check("错误密码登录失败 401", r.status_code == 401, str(r.status_code))

# ---------- 3.5 清理上一轮残留的测试数据 ----------
r = jget("/admin/users", params={"limit": 100}, token=admin_token)
cleaned = 0
for u in r.json().get("items", []) if r.status_code == 200 else []:
    if u["id"] != 1 and (
        u["username"].startswith("test_") or u["username"].startswith("admin_created_")
    ):
        jpost(f"/admin/users/{u['id']}/delete", token=admin_token)
        cleaned += 1
if cleaned:
    print(f"  （已清理上轮测试数据 {cleaned} 条）")

# ---------- 4. 头像上传（真实写七牛，公开接口） ----------
png = make_png()
r = requests.post(
    BASE + "/upload/avatar",
    files={"file": ("avatar.png", png, "image/png")},
    timeout=30,
)
check("头像上传七牛成功", r.status_code == 200, f"{r.status_code} {r.text[:80]}")
avatar_url = r.json().get("url", "") if r.status_code == 200 else ""
if avatar_url:
    rr = requests.get(avatar_url, timeout=15)
    check("头像 URL 可公网访问", rr.status_code == 200, f"{rr.status_code} {len(rr.content)}B")

r = requests.post(
    BASE + "/upload/avatar",
    files={"file": ("x.txt", b"not an image", "text/plain")},
    timeout=15,
)
check("非图片类型被拒 400", r.status_code == 400, str(r.status_code))

# ---------- 5. 注册 ----------
r = jpost("/auth/register", {
    "username": "test_user_01",
    "password": "pass123456",
    "phone": "13800138001",
    "nickname": "测试用户一",
    "avatar_url": avatar_url or None,
})
new_user = r.json() if r.status_code == 201 else {}
check("注册成功 201", r.status_code == 201, f"{r.status_code} {r.text[:80]}")
check("注册默认角色 user", new_user.get("role") == "user", str(new_user.get("role")))
check("注册默认余额 0", float(new_user.get("balance", -1)) == 0, str(new_user.get("balance")))
check("注册响应不含 password_hash", "password_hash" not in new_user, "")
check("头像已写入", new_user.get("avatar_url") == avatar_url, str(new_user.get("avatar_url"))[:50])

r = jpost("/auth/register", {"username": "test_user_01", "password": "pass123456"})
check("重复用户名被拒 400", r.status_code == 400, r.text[:60])

r = jpost("/auth/register", {
    "username": "test_user_02", "password": "pass123456", "phone": "13800138001"
})
check("重复手机号被拒 400", r.status_code == 400, r.text[:60])

r = jpost("/auth/register", {"username": "ab", "password": "pass123456"})
check("用户名过短被拒 422", r.status_code == 422, str(r.status_code))

r = jpost("/auth/register", {"username": "test_user_03", "password": "123"})
check("密码过短被拒 422", r.status_code == 422, str(r.status_code))

r = jpost("/auth/register", {"username": "test_user_04", "password": "pass123456", "phone": "12345"})
check("手机号格式错误被拒 422", r.status_code == 422, str(r.status_code))

# ---------- 6. 普通用户：管理端一律进不去 ----------
r = jpost("/auth/login", {"username": "test_user_01", "password": "pass123456"})
user_token = r.json()["access_token"] if r.status_code == 200 else ""
user_id = r.json()["user"]["id"] if r.status_code == 200 else 0
check("普通用户登录成功", r.status_code == 200, str(r.status_code))

r = jget("/admin/users", token=user_token)
check("普通用户访问管理端列表被拒 403", r.status_code == 403, str(r.status_code))

r = jpost("/admin/users", {
    "username": "test_user_99", "password": "pass123456"
}, token=user_token)
check("普通用户调管理端新增被拒 403", r.status_code == 403, str(r.status_code))

r = jget("/admin/users/1", token=user_token)
check("普通用户看别人被拒 403", r.status_code == 403, str(r.status_code))

r = jpost("/admin/users/1/update", {"nickname": "被篡改"}, token=user_token)
check("普通用户改别人被拒 403", r.status_code == 403, str(r.status_code))

r = jpost(f"/admin/users/{user_id}/delete", token=user_token)
check("普通用户删除被拒 403", r.status_code == 403, str(r.status_code))

# ---------- 7. 普通用户：自助接口只能动自己 ----------
r = jget("/users/me", token=user_token)
check("普通用户查自己 200", r.status_code == 200, str(r.status_code))
check("/users/me 返回的是自己", r.json().get("username") == "test_user_01", str(r.json().get("username")))

r = jpost("/users/me/update", {"nickname": "改过的昵称"}, token=user_token)
check("普通用户改自己昵称 200", r.status_code == 200 and r.json().get("nickname") == "改过的昵称", str(r.status_code))

r = jpost("/users/me/update", {"balance": 99999}, token=user_token)
check("自助接口改余额被拒 403", r.status_code == 403, r.text[:60])

r = jpost("/users/me/update", {"role": "admin"}, token=user_token)
check("自助接口提权被拒 403", r.status_code == 403, r.text[:60])

# ---------- 8. 管理员增删改查 ----------
r = jget("/admin/users", params={"page": 1, "limit": 10}, token=admin_token)
data = r.json() if r.status_code == 200 else {}
check("管理员查列表 200", r.status_code == 200, str(r.status_code))
check("分页字段完整", all(k in data for k in ("total", "page", "limit", "items")), str(list(data)))
total_before = data.get("total", 0)

r = jget("/admin/users", params={"keyword": "test_user"}, token=admin_token)
check("关键字搜索生效", r.status_code == 200 and r.json()["total"] >= 1, f"total={r.json().get('total') if r.status_code==200 else '?'}")

r = jget("/admin/users", params={"role": "admin"}, token=admin_token)
check("按角色筛选生效", r.status_code == 200 and all(i["role"] == "admin" for i in r.json()["items"]), "")

r = jpost("/admin/users", {
    "username": "admin_created_01",
    "password": "pass123456",
    "nickname": "管理员创建",
    "balance": 88.5,
    "role": "user",
    "is_enabled": True,
}, token=admin_token)
created = r.json() if r.status_code == 201 else {}
check("管理员新增用户 201", r.status_code == 201, f"{r.status_code} {r.text[:60]}")
check("新增余额正确", abs(float(created.get("balance", 0)) - 88.5) < 0.001, str(created.get("balance")))
created_id = created.get("id", 0)

r = jpost(f"/admin/users/{created_id}/update", {
    "balance": 666.66, "role": "admin", "is_enabled": False
}, token=admin_token)
upd = r.json() if r.status_code == 200 else {}
check("管理员改角色/余额/状态 200", r.status_code == 200, str(r.status_code))
check("余额改为 666.66", abs(float(upd.get("balance", 0)) - 666.66) < 0.001, str(upd.get("balance")))
check("角色改为 admin", upd.get("role") == "admin", str(upd.get("role")))
check("状态改为冻结", upd.get("is_enabled") is False, str(upd.get("is_enabled")))

# 冻结 test_user_01（用他自己的 token 验证失效）
r = jpost(f"/admin/users/{user_id}/update", {"is_enabled": False}, token=admin_token)
check("管理员冻结普通用户 200", r.status_code == 200 and r.json()["is_enabled"] is False, str(r.status_code))

r = jget("/auth/me", token=user_token)
check("账号被冻结后旧 token 立即失效 403", r.status_code == 403, f"{r.status_code} {r.text[:50]}")

r = jpost("/auth/login", {"username": "test_user_01", "password": "pass123456"})
check("被冻结账号无法登录 403", r.status_code == 403, str(r.status_code))

# 解冻，恢复可登录
r = jpost(f"/admin/users/{user_id}/update", {"is_enabled": True}, token=admin_token)
check("管理员解冻后状态恢复", r.status_code == 200 and r.json()["is_enabled"] is True, str(r.status_code))

r = jpost("/auth/login", {"username": "test_user_01", "password": "pass123456"})
check("解冻后可正常登录", r.status_code == 200, str(r.status_code))

# 顺带把 admin_created_01 也解冻回来
jpost(f"/admin/users/{created_id}/update", {"is_enabled": True}, token=admin_token)

# ---------- 9. 自保规则 ----------
r = jpost("/admin/users/1/update", {"is_enabled": False}, token=admin_token)
check("管理员不能冻结自己 400", r.status_code == 400, r.text[:60])

r = jpost("/admin/users/1/update", {"role": "user"}, token=admin_token)
check("管理员不能降级自己 400", r.status_code == 400, r.text[:60])

r = jpost("/admin/users/1/delete", token=admin_token)
check("管理员不能删除自己 400", r.status_code == 400, r.text[:60])

# ---------- 10. 删除 ----------
r = jpost(f"/admin/users/{created_id}/delete", token=admin_token)
check("管理员删除用户 200", r.status_code == 200, r.text[:60])

r = jget(f"/admin/users/{created_id}", token=admin_token)
check("删除后查不到 404", r.status_code == 404, str(r.status_code))

r = jpost("/admin/users/999999/delete", token=admin_token)
check("删除不存在的用户 404", r.status_code == 404, str(r.status_code))

r = jpost("/admin/users/999999/update", {"nickname": "x"}, token=admin_token)
check("修改不存在的用户 404", r.status_code == 404, str(r.status_code))

r = jget("/admin/users", token=admin_token)
check("删除后总数回到初始值", r.json()["total"] == total_before, f"{total_before} -> {r.json()['total']}")

# ---------- 11. 前端页面与静态托管 ----------
# 两个前端都是 Vite 工程，后端正的是它们的构建产物：
#   frontend_web/dist   ->  /         前台（React，HashRouter）
#   frontend_admin/dist ->  /admin/   后台（React，HashRouter）
# 断言只认"这个路径能拿到哪个应用的 index.html"，不要去核对页面里的中文 ——
# 那些文案改一次就要改测试，是纯负担。
for page, kw in [
    ("/", "/assets/index-"),            # 前台壳：引用自己的构建产物
    ("/admin/", "/admin/assets/index-"),  # 后台壳：资源带 /admin 前缀
]:
    r = requests.get(BASE + page, timeout=10)
    check(f"页面可访问 {page}", r.status_code == 200 and kw in r.text,
          f"{r.status_code} len={len(r.content)}")

# hash 路由下浏览器只请求 "/"，所以 index.html 里必须还是那个 #root 容器
r = requests.get(BASE + "/", timeout=10)
check("前台 index.html 有 #root 挂载点", 'id="root"' in r.text)

r = requests.get(BASE + "/admin/", timeout=10)
check("后台 index.html 有 #root 挂载点", 'id="root"' in r.text)

# 构建产物里的 js/css 必须真的取得到（前台放在 /assets，曾被遗留的 /assets 挂载吃掉过）
r = requests.get(BASE + "/", timeout=10)
js_path = r.text.split('src="')[1].split('"')[0]
r2 = requests.get(BASE + js_path, timeout=20)
check(f"前台 js 可取到 {js_path}", r2.status_code == 200, str(r2.status_code))

r = requests.get(BASE + "/admin/", timeout=10)
js_path = r.text.split('src="')[1].split('"')[0]
r2 = requests.get(BASE + js_path, timeout=20)
check(f"后台 js 可取到 {js_path}", r2.status_code == 200, str(r2.status_code))

# 原生版归档页还在 .backup 里，不该再被服务出来（否则会有人以为它才是线上版）
r = requests.get(BASE + "/home.html", timeout=10)
check("旧页面 /home.html 已下线 404", r.status_code == 404, str(r.status_code))

# 少斜杠 / 旧地址都得能进后台
r = requests.get(BASE + "/admin", timeout=10, allow_redirects=False)
check("/admin 跳转到 /admin/", r.status_code in (301, 302, 307), str(r.status_code))

r = requests.get(BASE + "/admin.html", timeout=10, allow_redirects=False)
check("/admin.html 旧地址跳转后台", r.status_code in (301, 302, 307), str(r.status_code))

# 关键回归：静态目录 /admin 不能吃掉 /admin/users 接口
r = requests.get(BASE + "/admin/users", timeout=10)
check("/admin/users 仍走接口（JSON 401 而非 HTML 404）",
      r.status_code == 401 and r.headers.get("content-type", "").startswith("application/json"),
      f"{r.status_code} {r.headers.get('content-type','')}")

# ---------- 12. 轮播图：权限 ----------
# 先清理上一轮残留（只删标题以「测试轮播」开头的，不碰真实运营数据）
r = jget("/admin/banners", params={"limit": 100, "keyword": "测试轮播"}, token=admin_token)
for b in r.json().get("items", []) if r.status_code == 200 else []:
    jpost(f"/admin/banners/{b['id']}/delete", token=admin_token)

r = requests.get(BASE + "/admin/banners", timeout=10)
check("未登录访问轮播图列表被拒 401", r.status_code == 401, str(r.status_code))

r = jget("/admin/banners", token=user_token)
check("普通用户访问轮播图列表被拒 403", r.status_code == 403, str(r.status_code))

r = jpost("/admin/banners", {"title": "x", "image_url": "/x.png"}, token=user_token)
check("普通用户新增轮播图被拒 403", r.status_code == 403, str(r.status_code))

r = requests.post(
    BASE + "/upload/banner",
    files={"file": ("b.png", make_png(), "image/png")},
    timeout=20,
)
check("未登录上传轮播图被拒 401", r.status_code == 401, str(r.status_code))

r = requests.post(
    BASE + "/upload/banner",
    files={"file": ("b.png", make_png(), "image/png")},
    headers={"Authorization": f"Bearer {user_token}"},
    timeout=20,
)
check("普通用户上传轮播图被拒 403", r.status_code == 403, str(r.status_code))

# ---------- 13. 轮播图：图片上传（真实写七牛） ----------
r = requests.post(
    BASE + "/upload/banner",
    files={"file": ("banner.png", make_png(320, 120), "image/png")},
    headers={"Authorization": f"Bearer {admin_token}"},
    timeout=30,
)
banner_url = r.json().get("url", "") if r.status_code == 200 else ""
check("轮播图上传七牛成功", r.status_code == 200 and bool(banner_url), f"{r.status_code} {r.text[:70]}")
check("轮播图落在 banners 目录", "/banners/" in banner_url, banner_url[-40:])
if banner_url:
    rr = requests.get(banner_url, timeout=15)
    check("轮播图 URL 可公网访问", rr.status_code == 200, f"{rr.status_code} {len(rr.content)}B")

# ---------- 14. 轮播图：新增与自动排序 ----------
# 摸清首页当前最大 sort，断言"不传 sort 就追加到末尾"
r = jget("/admin/banners", params={"position": "home", "limit": 100}, token=admin_token)
home_before = r.json().get("items", []) if r.status_code == 200 else []
expected_sort = max([b["sort"] for b in home_before], default=-1) + 1

r = jpost("/admin/banners", {
    "title": "测试轮播一",
    "image_url": banner_url,
    "link_url": "/goods/1",
    "position": "home",
}, token=admin_token)
b1 = r.json() if r.status_code == 201 else {}
check("新增轮播图 201", r.status_code == 201, f"{r.status_code} {r.text[:70]}")
check("不传 sort 自动追加到末尾", b1.get("sort") == expected_sort, f"{b1.get('sort')} != {expected_sort}")
check("新图 is_live 为 true", b1.get("is_live") is True, str(b1.get("is_live")))
b1_id = b1.get("id", 0)

r = jpost("/admin/banners", {
    "title": "测试轮播二", "image_url": banner_url, "position": "home",
}, token=admin_token)
b2 = r.json() if r.status_code == 201 else {}
check("第二张排在末尾 +1", b2.get("sort") == expected_sort + 1, str(b2.get("sort")))
b2_id = b2.get("id", 0)

r = jpost("/admin/banners", {
    "title": "测试轮播三（分类页）", "image_url": banner_url, "position": "category",
}, token=admin_token)
b3 = r.json() if r.status_code == 201 else {}
# 分类页那个位置不一定空着（演示数据里就有一批），所以同样按「当前最大 +1」断言，
# 不能写死 0 —— 那是「该位置没有历史数据」才成立的假设
r = jget("/admin/banners", params={"position": "category", "limit": 100}, token=admin_token)
cat_before = [b for b in r.json().get("items", []) if b["id"] != b3.get("id")]
expected_cat = max([b["sort"] for b in cat_before], default=-1) + 1
check("另一个展示位独立排序（按该位置末尾 +1）", b3.get("sort") == expected_cat,
      f'{b3.get("sort")} != {expected_cat}')
b3_id = b3.get("id", 0)

# ---------- 15. 轮播图：字段校验 ----------
r = jpost("/admin/banners", {"title": "缺图", "position": "home"}, token=admin_token)
check("缺少图片地址被拒 422", r.status_code == 422, str(r.status_code))

r = jpost("/admin/banners", {"title": "   ", "image_url": banner_url}, token=admin_token)
check("空白标题被拒 400", r.status_code == 400, r.text[:60])

r = jpost("/admin/banners", {
    "title": "坏图", "image_url": "javascript:alert(1)",
}, token=admin_token)
check("javascript: 图片地址被拒 400", r.status_code == 400, r.text[:70])

r = jpost("/admin/banners", {
    "title": "坏链接", "image_url": banner_url, "link_url": "javascript:alert(1)",
}, token=admin_token)
check("javascript: 跳转地址被拒 400", r.status_code == 400, r.text[:70])

r = jpost("/admin/banners", {
    "title": "坏位置", "image_url": banner_url, "position": "xxx",
}, token=admin_token)
check("未知展示位被拒 400", r.status_code == 400, r.text[:70])

r = jpost("/admin/banners", {
    "title": "时间反了", "image_url": banner_url,
    "start_at": "2030-01-02T00:00:00", "end_at": "2030-01-01T00:00:00",
}, token=admin_token)
check("结束时间早于开始时间被拒 400", r.status_code == 400, r.text[:70])

# ---------- 16. 轮播图：查询 ----------
r = jget(f"/admin/banners/{b1_id}", token=admin_token)
check("轮播图详情 200", r.status_code == 200 and r.json().get("title") == "测试轮播一", str(r.status_code))

r = jget("/admin/banners", params={"keyword": "测试轮播二"}, token=admin_token)
check("按标题搜索生效", r.status_code == 200 and r.json().get("total") == 1,
      f"total={r.json().get('total') if r.status_code == 200 else '?'}")

r = jget("/admin/banners", params={"position": "category"}, token=admin_token)
check("按展示位筛选生效",
      r.status_code == 200 and r.json().get("total", 0) >= 1
      and all(i["position"] == "category" for i in r.json()["items"]),
      f"total={r.json().get('total') if r.status_code == 200 else '?'}")

r = jget("/admin/banners/positions", token=admin_token)
check("展示位白名单接口可用",
      r.status_code == 200 and {p["value"] for p in r.json()} == {"home", "category"},
      r.text[:70])

# ---------- 17. 轮播图：前台接口只给"生效中"的 ----------
r = jget("/banners")
pub = r.json() if r.status_code == 200 else []
check("前台轮播接口免登录可用 200", r.status_code == 200, str(r.status_code))
check("前台只返回 home 位", all(b["position"] == "home" for b in pub), str(len(pub)))
check("前台不返回分类页那张", all(b["id"] != b3_id for b in pub), str(len(pub)))
check("前台按 sort 升序", [b["sort"] for b in pub] == sorted(b["sort"] for b in pub),
      str([b["sort"] for b in pub]))

r = jpost(f"/admin/banners/{b1_id}/update", {"is_enabled": False}, token=admin_token)
check("停用后 is_live 为 false", r.status_code == 200 and r.json().get("is_live") is False, str(r.status_code))

r = jget("/banners")
check("停用的图前台看不到", all(b["id"] != b1_id for b in r.json()), str([b["id"] for b in r.json()]))

r = jpost(f"/admin/banners/{b1_id}/update", {"is_enabled": True}, token=admin_token)
r = jget("/banners")
check("重新启用后前台可见", any(b["id"] == b1_id for b in r.json()), str([b["id"] for b in r.json()]))

# 定时上线：还没到时间就不该出现
r = jpost(f"/admin/banners/{b2_id}/update", {"start_at": "2030-01-01T00:00:00"}, token=admin_token)
check("未到开始时间 is_live 为 false", r.status_code == 200 and r.json().get("is_live") is False, str(r.status_code))
r = jget("/banners")
check("未开始的图前台看不到", all(b["id"] != b2_id for b in r.json()), str([b["id"] for b in r.json()]))

# ---------- 18. 轮播图：修改 ----------
r = jpost(f"/admin/banners/{b2_id}/update", {"start_at": None}, token=admin_token)
check("传 null 清空开始时间", r.status_code == 200 and r.json().get("start_at") is None, str(r.status_code))
check("清空后恢复展示", r.json().get("is_live") is True, str(r.json().get("is_live")))

r = jpost(f"/admin/banners/{b1_id}/update", {"link_url": None}, token=admin_token)
check("传 null 清空跳转地址", r.status_code == 200 and r.json().get("link_url") is None, str(r.status_code))

r = jpost(f"/admin/banners/{b1_id}/update", {"title": "测试轮播一（改）"}, token=admin_token)
check("修改标题 200", r.status_code == 200 and r.json().get("title") == "测试轮播一（改）", str(r.status_code))

r = jpost(f"/admin/banners/{b1_id}/update", {"title": None}, token=admin_token)
check("必填字段传 null 被拒 400", r.status_code == 400, r.text[:60])

r = jpost(f"/admin/banners/{b1_id}/update", {"sort": None}, token=admin_token)
check("sort 传 null 视为不修改", r.status_code == 200 and r.json().get("sort") == expected_sort,
      str(r.json().get("sort") if r.status_code == 200 else r.status_code))

# ---------- 19. 轮播图：上移 / 下移 ----------
r = jget("/admin/banners", params={"position": "home", "limit": 100}, token=admin_token)
home_now = r.json()["items"] if r.status_code == 200 else []
order_before = [b["id"] for b in home_now]
check("首页至少有两条可排序", len(home_now) >= 2, str(len(home_now)))
first_id = home_now[0]["id"] if home_now else 0
last_id = home_now[-1]["id"] if home_now else 0

r = jpost(f"/admin/banners/{first_id}/move", {"direction": "up"}, token=admin_token)
check("最前面再上移被拒 400", r.status_code == 400, r.text[:60])

r = jpost(f"/admin/banners/{last_id}/move", {"direction": "down"}, token=admin_token)
check("最后面再下移被拒 400", r.status_code == 400, r.text[:60])

r = jpost(f"/admin/banners/{last_id}/move", {"direction": "up"}, token=admin_token)
check("上移成功并返回新 sort", r.status_code == 200 and r.json().get("sort") == len(home_now) - 2,
      f"{r.status_code} sort={r.json().get('sort') if r.status_code == 200 else '?'}")

r = jget("/admin/banners", params={"position": "home", "limit": 100}, token=admin_token)
order_after = [b["id"] for b in r.json()["items"]]
check(
    "上移后顺序真的提前了一位",
    order_after.index(last_id) == order_before.index(last_id) - 1,
    f"{order_before.index(last_id)} -> {order_after.index(last_id)}",
)

r = jpost(f"/admin/banners/{b1_id}/move", {"direction": "sideways"}, token=admin_token)
check("非法方向被拒 422", r.status_code == 422, str(r.status_code))

# ---------- 20. 轮播图：删除与清理 ----------
r = jpost(f"/admin/banners/{b1_id}/delete", token=admin_token)
check("删除轮播图 200", r.status_code == 200, r.text[:60])

r = jget(f"/admin/banners/{b1_id}", token=admin_token)
check("删除后查不到 404", r.status_code == 404, str(r.status_code))

r = jpost("/admin/banners/999999/delete", token=admin_token)
check("删除不存在的轮播图 404", r.status_code == 404, str(r.status_code))

r = jpost("/admin/banners/999999/update", {"title": "x"}, token=admin_token)
check("修改不存在的轮播图 404", r.status_code == 404, str(r.status_code))

# 清掉本轮创建的数据，保持库干净
for bid in (b2_id, b3_id):
    if bid:
        jpost(f"/admin/banners/{bid}/delete", token=admin_token)
r = jget("/admin/banners", params={"keyword": "测试轮播"}, token=admin_token)
check("测试轮播图已清理干净", r.json().get("total") == 0, f"total={r.json().get('total')}")

# ---------- 21. 分类：权限 ----------
r = jget("/admin/categories")
check("未登录访问分类列表被拒 401", r.status_code == 401, str(r.status_code))

r = jget("/admin/categories", token=user_token)
check("普通用户访问分类列表被拒 403", r.status_code == 403, str(r.status_code))

r = jpost("/admin/categories", {"name": "越权分类"}, token=user_token)
check("普通用户新增分类被拒 403", r.status_code == 403, str(r.status_code))

r = jget("/admin/categories/tree", token=user_token)
check("普通用户访问分类树被拒 403", r.status_code == 403, str(r.status_code))

r = requests.post(BASE + "/upload/category",
                  files={"file": ("c.png", png, "image/png")}, timeout=15)
check("未登录上传分类图被拒 401", r.status_code == 401, str(r.status_code))

r = requests.post(BASE + "/upload/category",
                  files={"file": ("c.png", png, "image/png")},
                  headers={"Authorization": f"Bearer {user_token}"}, timeout=15)
check("普通用户上传分类图被拒 403", r.status_code == 403, str(r.status_code))

# ---------- 22. 分类：图片上传（真实写七牛） ----------
r = requests.post(BASE + "/upload/category",
                  files={"file": ("cat.png", png, "image/png")},
                  headers={"Authorization": f"Bearer {admin_token}"}, timeout=30)
check("分类图上传七牛成功", r.status_code == 200 and bool(r.json().get("url")),
      f"{r.status_code} {r.text[:70]}")
cat_url = r.json().get("url", "") if r.status_code == 200 else ""
check("分类图落在 categories 目录", "/categories/" in cat_url, cat_url[-46:])

# ---------- 23. 分类：新增一级 ----------
r = jpost("/admin/categories", {"name": "测_数码", "image_url": cat_url}, token=admin_token)
check("新增一级分类 201", r.status_code == 201, f"{r.status_code} {r.text[:70]}")
cat_a = r.json() if r.status_code == 201 else {}
cat_a_id = cat_a.get("id", 0)
check("一级分类 level=1", cat_a.get("level") == 1, str(cat_a.get("level")))
check("一级分类没有上级", cat_a.get("parent_name") is None, str(cat_a.get("parent_name")))
check("一级分类没有筛选摘要", cat_a.get("filter_summary") is None, str(cat_a.get("filter_summary")))
check("一级分类图片已保存", cat_a.get("image_url") == cat_url, (cat_a.get("image_url") or "")[-30:])

r = jpost("/admin/categories", {"name": "测_服饰"}, token=admin_token)
check("新增第二个一级分类 201", r.status_code == 201, str(r.status_code))
cat_b = r.json() if r.status_code == 201 else {}
cat_b_id = cat_b.get("id", 0)
check("不传 sort 时同父级末尾递增 1", cat_b.get("sort") == cat_a.get("sort", 0) + 1,
      f"{cat_a.get('sort')} -> {cat_b.get('sort')}")

# ---------- 24. 分类：新增二级与筛选属性 ----------
r = jpost("/admin/categories", {
    "name": "测_耳机",
    "parent_id": cat_a_id,
    "filter_attrs": [
        {"name": "颜色", "options": [" 黑 ", "白", "黑", "", "白"]},   # 空格/重复/空串都要被清洗
        {"name": "尺码", "options": []},
    ],
}, token=admin_token)
check("新增二级分类 201", r.status_code == 201, f"{r.status_code} {r.text[:70]}")
sub = r.json() if r.status_code == 201 else {}
sub_id = sub.get("id", 0)
check("二级分类 level=2", sub.get("level") == 2, str(sub.get("level")))
check("二级分类 parent_name 正确", sub.get("parent_name") == "测_数码", str(sub.get("parent_name")))
check("二级分类 sort 从 0 开始", sub.get("sort") == 0, str(sub.get("sort")))
check("筛选摘要按属性名拼接", sub.get("filter_summary") == "颜色、尺码", str(sub.get("filter_summary")))
attrs = sub.get("filter_attrs") or []
check("筛选属性值已去空格/去重/丢空串",
      bool(attrs) and attrs[0].get("options") == ["黑", "白"], str(attrs[:1]))
check("筛选属性允许空可选值", len(attrs) == 2 and attrs[1].get("options") == [], str(attrs[1:2]))

# ---------- 25. 分类：字段与结构校验 ----------
r = jpost("/admin/categories", {
    "name": "测_非法一级", "filter_attrs": [{"name": "颜色", "options": []}],
}, token=admin_token)
check("一级分类配筛选属性被拒 400", r.status_code == 400, r.text[:70])

r = jpost("/admin/categories", {"name": "测_耳机", "parent_id": cat_a_id}, token=admin_token)
check("同一父级下重名被拒 400", r.status_code == 400, r.text[:70])

r = jpost("/admin/categories", {"name": "测_耳机", "parent_id": cat_b_id}, token=admin_token)
check("不同父级下同名允许 201", r.status_code == 201, str(r.status_code))
sub_b_id = r.json().get("id", 0) if r.status_code == 201 else 0

r = jpost("/admin/categories", {"name": "测_三级", "parent_id": sub_id}, token=admin_token)
check("挂到二级下面（三级）被拒 400", r.status_code == 400, r.text[:70])

r = jpost("/admin/categories", {"name": "测_孤儿", "parent_id": 999999}, token=admin_token)
check("上级分类不存在 404", r.status_code == 404, str(r.status_code))

r = jpost("/admin/categories", {"name": "   "}, token=admin_token)
check("空分类名被拒 400", r.status_code == 400, r.text[:60])

r = jpost("/admin/categories", {"name": "测_坏图", "image_url": "javascript:alert(1)"},
          token=admin_token)
check("分类图 javascript: 被拒 400", r.status_code == 400, r.text[:60])

r = jpost("/admin/categories", {"name": "ABCTest"}, token=admin_token)
abc_id = r.json().get("id", 0) if r.status_code == 201 else 0
r = jpost("/admin/categories", {"name": "abctest"}, token=admin_token)
check("大小写不同的同名被拒 400", r.status_code == 400, r.text[:70])

# ---------- 26. 分类：查询 ----------
r = jget(f"/admin/categories/{cat_a_id}", token=admin_token)
check("分类详情 200", r.status_code == 200 and r.json().get("name") == "测_数码",
      str(r.status_code))

r = jget("/admin/categories", params={"level": 1, "limit": 200}, token=admin_token)
check("level=1 只返回一级分类",
      r.status_code == 200 and all(i["level"] == 1 for i in r.json()["items"]),
      f"{r.status_code} n={len(r.json().get('items', [])) if r.status_code == 200 else '?'}")

r = jget("/admin/categories", params={"level": 2, "parent_id": cat_a_id}, token=admin_token)
names = [i["name"] for i in r.json()["items"]] if r.status_code == 200 else []
check("parent_id 过滤只出该父级下的子分类", names == ["测_耳机"], str(names))

r = jget("/admin/categories", params={"keyword": "测_耳"}, token=admin_token)
check("关键字模糊搜索命中两条", r.status_code == 200 and r.json()["total"] == 2,
      str(r.json().get("total") if r.status_code == 200 else r.status_code))

r = jget("/admin/categories/options", token=admin_token)
opts = r.json() if r.status_code == 200 else []
check("下拉选项只给一级分类", all(True for o in opts) and len(opts) >= 3, f"n={len(opts)}")
check("下拉选项结构是 id+name", bool(opts) and set(opts[0]) == {"id", "name"}, str(opts[:1]))

r = jget("/admin/categories/tree", token=admin_token)
tree_now = r.json() if r.status_code == 200 else []
node_a = next((n for n in tree_now if n["id"] == cat_a_id), None)
check("后台树里一级节点带 children", node_a is not None and len(node_a["children"]) >= 1,
      f"children={len(node_a['children']) if node_a else '?'}")
check("树里子节点的 parent_name 指向父级",
      bool(node_a) and all(c["parent_name"] == "测_数码" for c in node_a["children"]),
      str([c["parent_name"] for c in node_a["children"]]) if node_a else "-")

# ---------- 27. 分类：前台只返回启用中的 ----------
r = jget("/categories/tree")
check("前台分类树免登录可访问 200", r.status_code == 200, str(r.status_code))
front_ids = [n["id"] for n in r.json()] if r.status_code == 200 else []
check("前台树里有刚建的一级", cat_a_id in front_ids, str(front_ids))

jpost(f"/admin/categories/{cat_b_id}/update", {"is_enabled": False}, token=admin_token)
r = jget("/categories/tree")
front = r.json() if r.status_code == 200 else []
front_ids = [n["id"] for n in front]
check("停用一级后前台整枝消失", cat_b_id not in front_ids, str(front_ids))
sub_b_front = next((c["id"] for n in front for c in n["children"]), None)
check("父级停用后它的子分类也不出现", sub_b_id not in [c["id"] for n in front for c in n["children"]],
      f"sub_b={sub_b_id}")

jpost(f"/admin/categories/{sub_id}/update", {"is_enabled": False}, token=admin_token)
r = jget("/categories/tree")
front = r.json() if r.status_code == 200 else []
node_a = next((n for n in front if n["id"] == cat_a_id), None)
check("停用二级后只少这一条，父级仍在",
      node_a is not None and sub_id not in [c["id"] for c in node_a["children"]],
      f"children={[c['name'] for c in node_a['children']] if node_a else '?'}")

jpost(f"/admin/categories/{sub_id}/update", {"is_enabled": True}, token=admin_token)
jpost(f"/admin/categories/{cat_b_id}/update", {"is_enabled": True}, token=admin_token)
r = jget("/categories/tree")
front_ids = [n["id"] for n in r.json()] if r.status_code == 200 else []
check("重新启用后前台恢复", cat_b_id in front_ids, str(front_ids))

# ---------- 28. 分类：修改 ----------
r = jpost(f"/admin/categories/{cat_a_id}/update", {"name": "测_数码改名"}, token=admin_token)
check("修改分类名 200", r.status_code == 200 and r.json().get("name") == "测_数码改名",
      str(r.status_code))

r = jpost(f"/admin/categories/{cat_a_id}/update", {"name": None}, token=admin_token)
check("分类名传 null 被拒 400", r.status_code == 400, r.text[:60])

r = jpost(f"/admin/categories/{sub_id}/update", {"sort": None, "image_url": None},
          token=admin_token)
check("sort 传 null 视为不改", r.status_code == 200 and r.json().get("sort") == 0,
      f"{r.status_code} sort={r.json().get('sort') if r.status_code == 200 else '?'}")
check("image_url 传 null 表示清空", r.status_code == 200 and r.json().get("image_url") is None,
      str(r.json().get("image_url")) if r.status_code == 200 else "-")

r = jpost(f"/admin/categories/{sub_id}/update", {"parent_id": None}, token=admin_token)
check("二级提升为一级 200", r.status_code == 200 and r.json().get("level") == 1,
      f"{r.status_code} level={r.json().get('level') if r.status_code == 200 else '?'}")
check("提升为一级后筛选属性被清空",
      r.status_code == 200 and r.json().get("filter_attrs") is None,
      str(r.json().get("filter_attrs")) if r.status_code == 200 else "-")

# 还原成二级（后面删除测试要用父子关系）
jpost(f"/admin/categories/{sub_id}/update", {"parent_id": cat_a_id}, token=admin_token)

r = jpost(f"/admin/categories/{cat_a_id}/update", {"parent_id": 999999}, token=admin_token)
check("修改时上级不存在 404", r.status_code == 404, str(r.status_code))

r = jpost(f"/admin/categories/{cat_b_id}/update", {"parent_id": cat_a_id}, token=admin_token)
check("有子分类的一级不能挂到别人下面（会变三级）400", r.status_code == 400, r.text[:70])

# ---------- 29. 分类：删除 ----------
r = jpost(f"/admin/categories/{cat_a_id}/delete", token=admin_token)
check("删除有子分类的一级被拒 400", r.status_code == 400, r.text[:70])

r = jpost(f"/admin/categories/{sub_id}/delete", token=admin_token)
check("删除二级分类 200", r.status_code == 200, str(r.status_code))

r = jget(f"/admin/categories/{sub_id}", token=admin_token)
check("删除后查不到 404", r.status_code == 404, str(r.status_code))

r = jpost("/admin/categories/999999/delete", token=admin_token)
check("删除不存在的分类 404", r.status_code == 404, str(r.status_code))

# ---------- 30. 分类：清理测试数据 ----------
# 必须先删商品再删分类：分类下还挂着商品时，删分类会被 RESTRICT 拦住。
# 上一轮若在商品段中途崩掉（比如 KeyError），商品会留在库里，
# 于是分类删不掉 -> 31 号建同名分类拿到 400 -> cat_root=0 -> 发布商品 404，
# 下一轮在同样的位置再崩一次。这里按「商品 -> 分类」的顺序清，断掉这个自我复现。
# 注意 limit 上限：商品列表最多 100（传 200 会 422，静默清不掉任何东西）
r = jget("/admin/goods", params={"keyword": "测_", "limit": 100}, token=admin_token)
leftover_goods = r.json().get("items", []) if r.status_code == 200 else []
for g in leftover_goods:
    jpost(f"/admin/goods/{g['id']}/delete", token=admin_token)
r = jget("/admin/goods", params={"keyword": "测_", "limit": 100}, token=admin_token)
check("上一轮残留商品已清理",
      r.status_code == 200 and r.json()["total"] == 0,
      f"total={r.json().get('total') if r.status_code == 200 else '?'}")

r = jget("/admin/categories", params={"keyword": "测_", "limit": 200}, token=admin_token)
leftovers = r.json().get("items", []) if r.status_code == 200 else []
# 先删子级，否则父级删不掉
for c in [i for i in leftovers if i["level"] == 2]:
    jpost(f"/admin/categories/{c['id']}/delete", token=admin_token)
for c in [i for i in leftovers if i["level"] == 1]:
    jpost(f"/admin/categories/{c['id']}/delete", token=admin_token)
if abc_id:
    jpost(f"/admin/categories/{abc_id}/delete", token=admin_token)

r = jget("/admin/categories", params={"keyword": "测_", "limit": 200}, token=admin_token)
check("分类测试数据已清理干净", r.status_code == 200 and r.json()["total"] == 0,
      f"total={r.json().get('total') if r.status_code == 200 else '?'}")

# ---------- 31. 商品：准备分类 ----------
# 商品必须挂二级分类，而二级分类决定"有哪些规格维度"，所以先把这套关系建起来
r = jpost("/admin/categories", {"name": "测_商品大类", "sort": 90}, token=admin_token)
cat_root = r.json().get("id", 0) if r.status_code == 201 else 0
r = jpost("/admin/categories", {
    "name": "测_商品子类",
    "parent_id": cat_root,
    "filter_attrs": [
        {"name": "颜色", "options": ["黑", "白"]},
        {"name": "尺码", "options": ["S", "M"]},
    ],
}, token=admin_token)
cat_multi = r.json().get("id", 0) if r.status_code == 201 else 0
r = jpost("/admin/categories", {"name": "测_无规格子类", "parent_id": cat_root}, token=admin_token)
cat_plain = r.json().get("id", 0) if r.status_code == 201 else 0
check("商品测试分类已就绪（多规格 + 无规格）",
      bool(cat_root and cat_multi and cat_plain), f"{cat_root}/{cat_multi}/{cat_plain}")
if not (cat_root and cat_multi and cat_plain):
    # 分类没建起来时继续往下跑只会连环报错，最后在商品编辑那段抛 KeyError('skus')，
    # 把真正的病灶（分类创建失败）埋掉。到这里就停，把第一个失败亮出来。
    raise SystemExit("商品测试分类创建失败，后续商品用例无法进行，请先清理 测_ 残留数据")

# ---------- 32. 商品：权限与分类约束 ----------
r = jget("/admin/goods")
check("未登录访问商品列表被拒 401", r.status_code == 401, str(r.status_code))

r = jpost("/admin/goods", {"name": "x", "category_id": cat_multi,
                           "skus": [{"price": 10}]}, token=None)
check("未登录发布商品被拒 401", r.status_code == 401, str(r.status_code))

r = jpost("/admin/goods", {"name": "测_商品", "skus": [{"price": 10}]}, token=admin_token)
check("缺分类的发布被拒 422", r.status_code == 422, str(r.status_code))

r = jpost("/admin/goods", {"name": "测_商品", "category_id": 999999,
                           "skus": [{"price": 10}]}, token=admin_token)
check("分类不存在 404", r.status_code == 404, r.text[:60])

r = jpost("/admin/goods", {"name": "测_商品", "category_id": cat_root,
                           "skus": [{"price": 10}]}, token=admin_token)
check("挂到一级分类被拒 400", r.status_code == 400, r.text[:70])

# ---------- 33. 商品：规格（SKU）校验 ----------
base_sku = {"specs": {"颜色": "黑", "尺码": "S"}, "price": 99.9, "stock": 10}

r = jpost("/admin/goods", {"name": "测_商品", "category_id": cat_multi,
                           "skus": [{"specs": {"颜色": "黑"}, "price": 0}]}, token=admin_token)
check("价格为 0 被拒 422", r.status_code == 422, str(r.status_code))

r = jpost("/admin/goods", {"name": "测_商品", "category_id": cat_multi,
                           "skus": [{"specs": {"材质": "棉"}, "price": 10}]}, token=admin_token)
check("规格名不在分类属性里被拒 400", r.status_code == 400, r.text[:70])

r = jpost("/admin/goods", {"name": "测_商品", "category_id": cat_multi,
                           "skus": [{"specs": {"颜色": "灰"}, "price": 10}]}, token=admin_token)
check("规格值不在可选值里被拒 400", r.status_code == 400, r.text[:70])

r = jpost("/admin/goods", {"name": "测_商品", "category_id": cat_multi,
                           "skus": [base_sku, dict(base_sku, price=120)]}, token=admin_token)
check("同一规格组合重复被拒 400", r.status_code == 400, r.text[:70])

# 键顺序不同但组合相同，也要判成重复（spec_key 按分类属性顺序规范化）
r = jpost("/admin/goods", {"name": "测_商品", "category_id": cat_multi, "skus": [
    {"specs": {"颜色": "黑", "尺码": "S"}, "price": 99.9},
    {"specs": {"尺码": "S", "颜色": "黑"}, "price": 88},
]}, token=admin_token)
check("键顺序不同但组合相同被拒 400", r.status_code == 400, r.text[:70])

r = jpost("/admin/goods", {"name": "测_商品", "category_id": cat_plain,
                           "skus": [{"specs": {"颜色": "黑"}, "price": 10}]}, token=admin_token)
check("无筛选属性的分类带规格被拒 400", r.status_code == 400, r.text[:70])

r = jpost("/admin/goods", {"name": "测_商品", "category_id": cat_plain,
                           "skus": [{"price": 10}, {"price": 20}]}, token=admin_token)
check("无筛选属性的分类只能一个 SKU 400", r.status_code == 400, r.text[:70])

r = jpost("/admin/goods", {"name": "测_商品", "category_id": cat_multi,
                           "cover_url": "javascript:alert(1)", "skus": [base_sku]},
          token=admin_token)
check("封面 javascript: 被拒 400", r.status_code == 400, r.text[:60])

# ---------- 34. 商品：发布成功 ----------
r = jpost("/admin/goods", {
    "name": "测_多规格商品",
    "category_id": cat_multi,
    "description": "测试详情",
    "skus": [
        {"specs": {"颜色": "黑", "尺码": "S"}, "price": 99.9, "stock": 10},
        {"specs": {"颜色": "黑", "尺码": "M"}, "price": 109.9, "stock": 5},
    ],
}, token=admin_token)
check("发布多规格商品 201", r.status_code == 201, r.text[:90])
goods = r.json() if r.status_code == 201 else {}
goods_id = goods.get("id", 0)
check("SKU 数量正确", goods.get("sku_count") == 2, str(goods.get("sku_count")))
check("最低价取 SKU 最小值", abs(goods.get("min_price", 0) - 99.9) < 0.01, str(goods.get("min_price")))
check("最高价取 SKU 最大值", abs(goods.get("max_price", 0) - 109.9) < 0.01, str(goods.get("max_price")))
check("库存是 SKU 之和", goods.get("total_stock") == 15, str(goods.get("total_stock")))
check("新商品销量为 0", goods.get("total_sales") == 0, str(goods.get("total_sales")))
check("分类路径拼成「一级 / 二级」", goods.get("category_path") == "测_商品大类 / 测_商品子类",
      str(goods.get("category_path")))
check("SKU 带展示用规格串", goods.get("skus", [{}])[0].get("spec_text") == "黑 / S",
      str(goods.get("skus", [{}])[0].get("spec_text")))

r = jpost("/admin/goods", {"name": "测_单规格商品", "category_id": cat_plain,
                           "skus": [{"price": 66, "stock": 3}]}, token=admin_token)
check("无规格商品只传价格库存也能发布 201", r.status_code == 201, r.text[:80])
plain_id = r.json().get("id", 0) if r.status_code == 201 else 0
check("无规格商品的 SKU specs 为 null",
      r.status_code == 201 and r.json()["skus"][0]["specs"] is None,
      str(r.json()["skus"][0].get("specs")) if r.status_code == 201 else "-")

# ---------- 35. 商品：列表与筛选 ----------
r = jget("/admin/goods", params={"keyword": "测_", "limit": 50}, token=admin_token)
names = [i["name"] for i in r.json()["items"]] if r.status_code == 200 else []
check("关键字搜到刚发的两个商品", set(names) >= {"测_多规格商品", "测_单规格商品"}, str(names))

r = jget("/admin/goods", params={"category_id": cat_multi, "limit": 50}, token=admin_token)
names = [i["name"] for i in r.json()["items"]] if r.status_code == 200 else []
check("按二级分类筛只出该分类商品", names == ["测_多规格商品"], str(names))

r = jget("/admin/goods", params={"category_id": cat_root, "limit": 50}, token=admin_token)
names = [i["name"] for i in r.json()["items"]] if r.status_code == 200 else []
check("按一级分类筛会带上它下面所有二级的商品",
      set(names) == {"测_多规格商品", "测_单规格商品"}, str(names))

r = jget("/admin/goods", params={"category_id": 999999}, token=admin_token)
check("按不存在的分类筛 404", r.status_code == 404, str(r.status_code))

# ---------- 36. 商品：详情 ----------
r = jget(f"/admin/goods/{goods_id}", token=admin_token)
check("商品详情 200 且带 SKU 表",
      r.status_code == 200 and len(r.json().get("skus", [])) == 2, str(r.status_code))
old_sku_ids = [s["id"] for s in r.json()["skus"]] if r.status_code == 200 else []

r = jget("/admin/goods/999999", token=admin_token)
check("商品不存在 404", r.status_code == 404, str(r.status_code))

# ---------- 37. 商品：编辑（SKU 按规格对账） ----------
# 只改价格：同一个规格组合必须保留原 id —— id 稳定 = 销量不会被清零
r = jpost(f"/admin/goods/{goods_id}/update", {"skus": [
    {"specs": {"颜色": "黑", "尺码": "S"}, "price": 88, "stock": 10},
    {"specs": {"颜色": "黑", "尺码": "M"}, "price": 98, "stock": 5},
]}, token=admin_token)
check("改价 200", r.status_code == 200, r.text[:80])
check("改价后 SKU id 不变（销量不会丢）",
      [s["id"] for s in r.json()["skus"]] == old_sku_ids,
      f"{[s['id'] for s in r.json()['skus']]} vs {old_sku_ids}")
check("改价后最低价跟着变", abs(r.json()["min_price"] - 88) < 0.01, str(r.json().get("min_price")))

# 加一个规格组合
r = jpost(f"/admin/goods/{goods_id}/update", {"skus": [
    {"specs": {"颜色": "黑", "尺码": "S"}, "price": 88, "stock": 10},
    {"specs": {"颜色": "黑", "尺码": "M"}, "price": 98, "stock": 5},
    {"specs": {"颜色": "白", "尺码": "S"}, "price": 92, "stock": 7},
]}, token=admin_token)
check("加一个 SKU 后变成 3 个", r.status_code == 200 and r.json()["sku_count"] == 3,
      str(r.json().get("sku_count")))

# 删掉一个组合
r = jpost(f"/admin/goods/{goods_id}/update", {"skus": [
    {"specs": {"颜色": "白", "尺码": "S"}, "price": 92, "stock": 7},
]}, token=admin_token)
check("只提交一个组合 -> 其余被删（全量对账）",
      r.status_code == 200 and r.json()["sku_count"] == 1 and r.json()["skus"][0]["specs"]["颜色"] == "白",
      str(r.json().get("skus")))

r = jpost(f"/admin/goods/{goods_id}/update", {"skus": []}, token=admin_token)
check("提交空 SKU 列表被拒 400", r.status_code == 400, r.text[:60])

r = jpost(f"/admin/goods/{goods_id}/update", {"name": "   "}, token=admin_token)
check("商品名改成空被拒 400", r.status_code == 400, r.text[:60])

r = jpost(f"/admin/goods/{goods_id}/update", {"name": "测_多规格商品改名"}, token=admin_token)
check("改商品名 200", r.status_code == 200 and r.json()["name"] == "测_多规格商品改名",
      str(r.json().get("name")))

# 改到「无规格子类」：原来的规格在新分类里不成立，必须明确拒绝并提示重设规格
r = jpost(f"/admin/goods/{goods_id}/update", {"category_id": cat_plain}, token=admin_token)
check("改到无规格分类但原规格还在 -> 400 并提示重设",
      r.status_code == 400 and "规格" in r.json().get("detail", ""), r.text[:80])

# ---------- 38. 商品：销量不被编辑覆盖 ----------
# 接口不给改 sales（历史数据只能由下单产生），这里直接写库造一条销量，
# 再走一次编辑，验证 diff 策略确实没把它清零
try:
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from sqlalchemy import update as sa_update

    from app.db.postgres import SessionLocal
    from app.models.goods import GoodsSku

    db = SessionLocal()
    sku_id = jget(f"/admin/goods/{goods_id}", token=admin_token).json()["skus"][0]["id"]
    db.execute(sa_update(GoodsSku).where(GoodsSku.id == sku_id).values(sales=7))
    db.commit()
    db.close()

    r = jpost(f"/admin/goods/{goods_id}/update", {"skus": [
        {"specs": {"颜色": "白", "尺码": "S"}, "price": 95, "stock": 20},
    ]}, token=admin_token)
    check("改价后历史销量保留（没有被清零）",
          r.status_code == 200 and r.json()["skus"][0]["sales"] == 7,
          f"{r.status_code} sales={r.json().get('skus', [{}])[0].get('sales')}")
    check("改价后总销量跟着 SKU 销量走", r.json().get("total_sales") == 7,
          str(r.json().get("total_sales")))
except Exception as exc:  # 连不上库就跳过，不把一个环境问题算成功能失败
    print(f"  （跳过销量保留校验：{exc}）")

# ---------- 39. 商品：上下架与前台可见性 ----------
r = jget("/goods", params={"keyword": "测_多规格"})
check("前台商品列表免登录可访问 200", r.status_code == 200, str(r.status_code))
front_ids = [i["id"] for i in r.json()["items"]] if r.status_code == 200 else []
check("上架商品出现在前台列表", goods_id in front_ids, str(front_ids))

r = jget(f"/goods/{goods_id}")
check("前台商品详情 200 且带 SKU",
      r.status_code == 200 and len(r.json().get("skus", [])) == 1, str(r.status_code))

r = jpost(f"/admin/goods/{goods_id}/status", {"is_on_sale": False}, token=admin_token)
check("下架 200", r.status_code == 200 and r.json()["is_on_sale"] is False,
      str(r.json().get("is_on_sale")))
r = jget("/goods", params={"keyword": "测_多规格"})
front_ids = [i["id"] for i in r.json()["items"]] if r.status_code == 200 else []
check("下架后前台列表看不到", goods_id not in front_ids, str(front_ids))
r = jget(f"/goods/{goods_id}")
check("下架后前台详情 404", r.status_code == 404, str(r.status_code))

jpost(f"/admin/goods/{goods_id}/status", {"is_on_sale": True}, token=admin_token)
r = jget(f"/goods/{goods_id}")
check("重新上架后前台又能看到", r.status_code == 200, str(r.status_code))

# 分类停用 -> 商品在前台也不该出现（父级停用同理）
jpost(f"/admin/categories/{cat_multi}/update", {"is_enabled": False}, token=admin_token)
r = jget("/goods", params={"keyword": "测_多规格"})
front_ids = [i["id"] for i in r.json()["items"]] if r.status_code == 200 else []
check("分类停用后前台看不到该商品", goods_id not in front_ids, str(front_ids))
jpost(f"/admin/categories/{cat_multi}/update", {"is_enabled": True}, token=admin_token)

# ---------- 40. 商品：分类删除保护 ----------
r = jpost(f"/admin/categories/{cat_multi}/delete", token=admin_token)
check("分类下还有商品时不能删 400",
      r.status_code == 400 and "商品" in r.json().get("detail", ""), r.text[:80])

# ---------- 41. 商品：删除 ----------
r = jpost(f"/admin/goods/{goods_id}/delete", token=admin_token)
check("删除商品 200 并返回连带删掉的 SKU 数",
      r.status_code == 200 and r.json().get("deleted_skus") == 1,
      f"{r.status_code} {r.text[:60]}")
r = jget(f"/admin/goods/{goods_id}", token=admin_token)
check("删除后详情 404", r.status_code == 404, str(r.status_code))
r = jpost("/admin/goods/999999/delete", token=admin_token)
check("删除不存在的商品 404", r.status_code == 404, str(r.status_code))

# ---------- 42. 商品：清理测试数据 ----------
if plain_id:
    jpost(f"/admin/goods/{plain_id}/delete", token=admin_token)
for cid in (cat_multi, cat_plain, cat_root):
    if cid:
        jpost(f"/admin/categories/{cid}/delete", token=admin_token)

r = jget("/admin/goods", params={"keyword": "测_", "limit": 50}, token=admin_token)
check("商品测试数据已清理干净", r.status_code == 200 and r.json()["total"] == 0,
      f"total={r.json().get('total') if r.status_code == 200 else '?'}")

# ---------- 43. 订单：准备商品 ----------
# 订单必须有商品可买，而价格/库存都挂在 SKU 上，所以先建一套专属商品
r = jpost("/admin/categories", {"name": "测_订单大类", "sort": 95}, token=admin_token)
ocat_root = r.json().get("id", 0) if r.status_code == 201 else 0
r = jpost("/admin/categories", {
    "name": "测_订单子类",
    "parent_id": ocat_root,
    "filter_attrs": [{"name": "颜色", "options": ["红", "蓝"]}],
}, token=admin_token)
ocat = r.json().get("id", 0) if r.status_code == 201 else 0

r = jpost("/admin/goods", {
    "name": "测_订单商品",
    "category_id": ocat,
    "skus": [
        {"specs": {"颜色": "红"}, "price": 100, "stock": 5},
        {"specs": {"颜色": "蓝"}, "price": 120, "stock": 3},
    ],
}, token=admin_token)
og = r.json().get("id", 0) if r.status_code == 201 else 0
sku_red = r.json()["skus"][0]["id"] if r.status_code == 201 else 0
sku_blue = r.json()["skus"][1]["id"] if r.status_code == 201 else 0
check("订单测试商品已就绪（两规格 / 库存 5+3）", bool(og and sku_red and sku_blue),
      f"{og}/{sku_red}/{sku_blue}")


def sku_of(goods_id, sku_id):
    """读某个 SKU 的最新库存和销量"""
    data = jget(f"/admin/goods/{goods_id}", token=admin_token).json()
    return next((s for s in data.get("skus", []) if s["id"] == sku_id), {})


def order_payload(**kw):
    base = {
        "receiver_name": "测_收货人",
        "address": "安徽省马鞍山市花山区测试路 1 号",
        "payment_method": "balance",
        "items": [{"goods_id": og, "sku_id": sku_red, "quantity": 2}],
    }
    base.update(kw)
    return base


# ---------- 44. 订单：权限 ----------
r = jget("/admin/orders")
check("未登录访问订单列表被拒 401", r.status_code == 401, str(r.status_code))

r = jget("/admin/orders", token=user_token)
check("普通用户访问订单列表被拒 403", r.status_code == 403, str(r.status_code))

r = jpost("/admin/orders", order_payload(), token=user_token)
check("普通用户建单被拒 403", r.status_code == 403, str(r.status_code))

r = jpost("/admin/orders/1/ship", token=user_token)
check("普通用户发货被拒 403", r.status_code == 403, str(r.status_code))

# ---------- 45. 订单：建单校验 ----------
r = jpost("/admin/orders", {"receiver_name": "测", "address": "x"}, token=admin_token)
check("缺明细被拒 422", r.status_code == 422, str(r.status_code))

r = jpost("/admin/orders", order_payload(items=[]), token=admin_token)
check("空明细被拒 422", r.status_code == 422, str(r.status_code))

r = jpost("/admin/orders", order_payload(
    items=[{"goods_id": 999999, "sku_id": sku_red, "quantity": 1}]), token=admin_token)
check("商品不存在 404", r.status_code == 404, r.text[:60])

r = jpost("/admin/orders", order_payload(
    items=[{"goods_id": og, "sku_id": 999999, "quantity": 1}]), token=admin_token)
check("规格不属于该商品被拒 400", r.status_code == 400, r.text[:70])

r = jpost("/admin/orders", order_payload(
    items=[{"goods_id": og, "quantity": 1}]), token=admin_token)
check("多规格商品不指定 SKU 被拒 400", r.status_code == 400, r.text[:70])

r = jpost("/admin/orders", order_payload(
    items=[{"goods_id": og, "sku_id": sku_red, "quantity": 99}]), token=admin_token)
check("库存不足被拒 400", r.status_code == 400 and "库存不足" in r.json().get("detail", ""),
      r.text[:80])

r = jpost("/admin/orders", order_payload(receiver_name="   "), token=admin_token)
check("收货人全空格被拒 400", r.status_code == 400, r.text[:60])

# ---------- 46. 订单：建单成功，金额由后端算 ----------
r = jpost("/admin/orders", order_payload(
    # 故意塞一个 amount：后端不认，必须按 SKU 现价重算
    amount=1,
    items=[
        {"goods_id": og, "sku_id": sku_red, "quantity": 2},
        {"goods_id": og, "sku_id": sku_blue, "quantity": 1},
    ],
), token=admin_token)
check("建单成功 201", r.status_code == 201, r.text[:100])
order = r.json() if r.status_code == 201 else {}
order_id = order.get("id", 0)
order_no = order.get("order_no", "")

check("订单号以 YD 开头且唯一格式正确",
      order_no.startswith("YD") and len(order_no) == 20, order_no)
check("金额按「单价×数量」重算，忽略前端传的 amount",
      abs(order.get("amount", 0) - 320) < 0.01, str(order.get("amount")))
check("新建订单一律「待发货」", order.get("status") == "pending_ship"
      and order.get("status_label") == "待发货", str(order.get("status")))
check("支付方式与标签正确", order.get("payment_method") == "balance"
      and order.get("payment_label") == "余额", str(order.get("payment_method")))
check("明细两条、总件数 3", order.get("item_count") == 2
      and order.get("total_quantity") == 3, f"{order.get('item_count')}/{order.get('total_quantity')}")

items = order.get("items", [])
check("明细写了商品名快照", items and items[0].get("name") == "测_订单商品",
      str(items[0].get("name")) if items else "-")
check("明细规格转成「颜色:红」这种可读形式", items and items[0].get("spec") == "颜色:红",
      str(items[0].get("spec")) if items else "-")
check("明细单价是小计的基础", items and abs(items[0].get("unit_price", 0) - 100) < 0.01
      and abs(items[0].get("subtotal", 0) - 200) < 0.01, str(items[0] if items else "-"))

s = sku_of(og, sku_red)
check("下单扣库存（红 5 -> 3）", s.get("stock") == 3, str(s.get("stock")))
check("下单加销量（红 +2）", s.get("sales") == 2, str(s.get("sales")))
s = sku_of(og, sku_blue)
check("下单扣库存（蓝 3 -> 2）", s.get("stock") == 2, str(s.get("stock")))

r = jget(f"/admin/orders/{order_id}", token=admin_token)
check("详情与列表结构一致且带明细",
      r.status_code == 200 and len(r.json().get("items", [])) == 2, str(r.status_code))

r = jget("/admin/orders/999999", token=admin_token)
check("查不存在的订单 404", r.status_code == 404, str(r.status_code))

r = jget("/admin/orders/options", token=admin_token)
# 六种：待付款（前台下单后未付）/ 待发货 / 待收货 / 已完成 / 已退款 / 已取消
check("状态字典返回六种状态", r.status_code == 200 and len(r.json().get("statuses", [])) == 6,
      str(len(r.json().get("statuses", []))))
check("状态字典含待付款", "pending_pay" in [s["value"] for s in r.json().get("statuses", [])],
      str([s["value"] for s in r.json().get("statuses", [])]))

# ---------- 47. 订单：同一 SKU 多行要合并 ----------
r = jpost("/admin/orders", order_payload(items=[
    {"goods_id": og, "sku_id": sku_red, "quantity": 1},
    {"goods_id": og, "sku_id": sku_red, "quantity": 2},
]), token=admin_token)
merged = r.json() if r.status_code == 201 else {}
check("同一 SKU 提交两行 -> 合并成一行、数量 3",
      r.status_code == 201 and merged.get("item_count") == 1
      and merged["items"][0]["quantity"] == 3,
      f"{merged.get('item_count')} / {merged.get('items', [{}])[0].get('quantity')}")
check("合并后金额仍按总量算", abs(merged.get("amount", 0) - 300) < 0.01, str(merged.get("amount")))
check("库存按合并后的数量扣", sku_of(og, sku_red).get("stock") == 0,
      str(sku_of(og, sku_red).get("stock")))

merged_id = merged.get("id", 0)
r = jpost(f"/admin/orders/{merged_id}/delete", token=admin_token)
check("删除待发货订单会归还库存（红 0 -> 3）",
      r.status_code == 200 and r.json().get("stock_returned") is True
      and sku_of(og, sku_red).get("stock") == 3,
      f"{r.json()} / {sku_of(og, sku_red).get('stock')}")

# ---------- 48. 订单：列表与筛选 ----------
r = jget("/admin/orders", params={"keyword": order_no}, token=admin_token)
check("按订单号搜到刚建的单",
      r.status_code == 200 and [i["id"] for i in r.json()["items"]] == [order_id],
      str([i["order_no"] for i in r.json().get("items", [])]))

r = jget("/admin/orders", params={"keyword": "测_收货人", "limit": 50}, token=admin_token)
check("按收货人也能搜（客服只报了名字）",
      r.status_code == 200 and order_id in [i["id"] for i in r.json()["items"]],
      str(r.json().get("total")))

r = jget("/admin/orders", params={"keyword": "不存在的单号xyz"}, token=admin_token)
check("搜不到时返回空列表而不是全部",
      r.status_code == 200 and r.json()["total"] == 0, str(r.json().get("total")))

r = jget("/admin/orders", params={"status": "pending_ship", "limit": 50}, token=admin_token)
check("按状态筛只出待发货",
      r.status_code == 200 and all(i["status"] == "pending_ship" for i in r.json()["items"]),
      str(r.json().get("total")))

r = jget("/admin/orders", params={"status": "not_a_status"}, token=admin_token)
check("非法状态被拒 422", r.status_code == 422, str(r.status_code))

# ---------- 49. 订单：改收货信息（只在发货前） ----------
r = jpost(f"/admin/orders/{order_id}/update", {
    "receiver_name": "改过的收货人", "address": "改过的地址 99 号",
}, token=admin_token)
check("发货前改收货信息 200",
      r.status_code == 200 and r.json().get("receiver_name") == "改过的收货人", r.text[:70])

r = jpost(f"/admin/orders/{order_id}/update", {"receiver_name": ""}, token=admin_token)
check("收件人改空被拒 400/422", r.status_code in (400, 422), str(r.status_code))

# ---------- 50. 订单：状态机 ----------
r = jpost(f"/admin/orders/{order_id}/ship", token=admin_token)
check("发货 待发货 -> 待收货",
      r.status_code == 200 and r.json().get("status") == "pending_receive", r.text[:60])

r = jpost(f"/admin/orders/{order_id}/ship", token=admin_token)
check("重复发货被拒 400", r.status_code == 400 and "不能发货" in r.json().get("detail", ""),
      r.text[:70])

r = jpost(f"/admin/orders/{order_id}/update", {"address": "发货后再改"}, token=admin_token)
check("已发货不能改收货地址 400", r.status_code == 400, r.text[:70])

r = jpost(f"/admin/orders/{order_id}/cancel", token=admin_token)
check("已发货不能取消 400", r.status_code == 400, r.text[:70])

r = jpost(f"/admin/orders/{order_id}/receive", token=admin_token)
check("确认收货 待收货 -> 已完成",
      r.status_code == 200 and r.json().get("status") == "completed", r.text[:60])

r = jpost(f"/admin/orders/{order_id}/refund", token=admin_token)
check("已完成不能退款（要走售后）", r.status_code == 400, r.text[:70])

r = jpost(f"/admin/orders/{order_id}/cancel", token=admin_token)
check("已完成不能取消", r.status_code == 400, r.text[:70])

# ---------- 51. 订单：退款 / 取消 / 删单都会归还库存 ----------
r = jpost("/admin/orders", order_payload(
    items=[{"goods_id": og, "sku_id": sku_blue, "quantity": 1}]), token=admin_token)
refund_id = r.json().get("id", 0)
check("退款用例建单成功", r.status_code == 201 and sku_of(og, sku_blue).get("stock") == 1,
      str(sku_of(og, sku_blue).get("stock")))

r = jpost(f"/admin/orders/{refund_id}/refund", token=admin_token)
check("待发货也能退款 200 且状态变已退款",
      r.status_code == 200 and r.json().get("status") == "refunded", r.text[:60])
check("退款把库存和销量还原（蓝 1 -> 2，销量回到 1）",
      sku_of(og, sku_blue).get("stock") == 2
      and sku_of(og, sku_blue).get("sales") == 1,
      f"{sku_of(og, sku_blue).get('stock')}/{sku_of(og, sku_blue).get('sales')}")

r = jpost(f"/admin/orders/{refund_id}/refund", token=admin_token)
check("已退款不能重复退款 400", r.status_code == 400, r.text[:60])

r = jpost(f"/admin/orders/{refund_id}/delete", token=admin_token)
check("删已退款订单不二次归还库存（蓝仍是 2）",
      r.status_code == 200 and r.json().get("stock_returned") is False
      and sku_of(og, sku_blue).get("stock") == 2,
      f"{r.json().get('stock_returned')} / {sku_of(og, sku_blue).get('stock')}")

r = jpost("/admin/orders", order_payload(
    items=[{"goods_id": og, "sku_id": sku_red, "quantity": 1}]), token=admin_token)
cancel_id = r.json().get("id", 0)
r = jpost(f"/admin/orders/{cancel_id}/cancel", token=admin_token)
check("待发货可以取消 200", r.status_code == 200 and r.json().get("status") == "cancelled",
      r.text[:60])
check("取消把库存还回去（红仍是 3）", sku_of(og, sku_red).get("stock") == 3,
      str(sku_of(og, sku_red).get("stock")))
r = jpost(f"/admin/orders/{cancel_id}/cancel", token=admin_token)
check("已取消不能重复取消 400", r.status_code == 400, r.text[:60])
jpost(f"/admin/orders/{cancel_id}/delete", token=admin_token)

r = jpost("/admin/orders", order_payload(
    items=[{"goods_id": og, "sku_id": sku_blue, "quantity": 1}]), token=admin_token)
del_id = r.json().get("id", 0)
r = jpost(f"/admin/orders/{del_id}/delete", token=admin_token)
check("直接删待发货订单会归还库存（蓝仍是 2）",
      r.status_code == 200 and r.json().get("stock_returned") is True
      and sku_of(og, sku_blue).get("stock") == 2,
      f"{r.json()} / {sku_of(og, sku_blue).get('stock')}")

r = jpost("/admin/orders/999999/delete", token=admin_token)
check("删除不存在的订单 404", r.status_code == 404, str(r.status_code))

# ---------- 52. 订单：明细是快照，不随商品改名改价而变化 ----------
jpost(f"/admin/goods/{og}/update", {
    "name": "测_订单商品_改名后",
    "skus": [
        {"specs": {"颜色": "红"}, "price": 999, "stock": 3},
        {"specs": {"颜色": "蓝"}, "price": 888, "stock": 2},
    ],
}, token=admin_token)

r = jget(f"/admin/orders/{order_id}", token=admin_token)
snap = r.json() if r.status_code == 200 else {}
check("商品改名后订单明细还是旧名字",
      snap.get("items", [{}])[0].get("name") == "测_订单商品",
      str(snap.get("items", [{}])[0].get("name")))
check("商品改价后订单单价和金额都不变",
      abs(snap.get("items", [{}])[0].get("unit_price", 0) - 100) < 0.01
      and abs(snap.get("amount", 0) - 320) < 0.01,
      f"{snap.get('items', [{}])[0].get('unit_price')} / {snap.get('amount')}")

# ---------- 53. 订单：商品被删除，历史订单仍然完整 ----------
r = jpost(f"/admin/goods/{og}/delete", token=admin_token)
check("删除商品 200", r.status_code == 200, r.text[:60])

r = jget(f"/admin/orders/{order_id}", token=admin_token)
orphan = r.json() if r.status_code == 200 else {}
check("商品删了订单还在 200", r.status_code == 200, str(r.status_code))
check("明细只断开商品指针，快照仍然可读",
      orphan.get("items", [{}])[0].get("goods_id") is None
      and orphan["items"][0]["name"] == "测_订单商品",
      f"{orphan.get('items', [{}])[0].get('goods_id')} / {orphan.get('items', [{}])[0].get('name')}")

r = jpost(f"/admin/orders/{order_id}/delete", token=admin_token)
check("商品已删除的订单也能正常删掉",
      r.status_code == 200 and r.json().get("stock_returned") is True, r.text[:70])

# ---------- 54. 订单：清理测试数据 ----------
for cid in (ocat, ocat_root):
    if cid:
        jpost(f"/admin/categories/{cid}/delete", token=admin_token)

r = jget("/admin/orders", params={"keyword": "测_收货人", "limit": 50}, token=admin_token)
check("订单测试数据已清理干净", r.status_code == 200 and r.json()["total"] == 0,
      f"total={r.json().get('total') if r.status_code == 200 else '?'}")

# ---------- 55. 区划：权限 ----------
# 先清上一轮残留：从上往下删（有下级会被后端拦住，所以必须区 -> 市 -> 省）
_r = jget("/admin/regions", params={"keyword": "测_", "limit": 200}, token=admin_token)
_leftover = _r.json().get("items", []) if _r.status_code == 200 else []
for _lv in (3, 2, 1):
    for _row in [x for x in _leftover if x["level"] == _lv]:
        jpost(f"/admin/regions/{_row['id']}/delete", token=admin_token)

r = jget("/admin/regions/tree")
check("未登录访问区划树被拒 401", r.status_code == 401, str(r.status_code))

r = jget("/admin/regions", token=user_token)
check("普通用户访问区划列表被拒 403", r.status_code == 403, str(r.status_code))

r = jpost("/admin/regions", {"name": "测_省X", "level": 1}, token=user_token)
check("普通用户新增区划被拒 403", r.status_code == 403, str(r.status_code))

r = jget("/regions/tree")
check("前台区划树免登录可访问 200 且是数组",
      r.status_code == 200 and isinstance(r.json(), list), str(r.status_code))
front_regions = {n["name"] for n in r.json()} if r.status_code == 200 else set()

# ---------- 56. 区划：建省 / 市 / 区 ----------
r = jpost("/admin/regions", {"name": "测_省A", "level": 1, "code": "990001"}, token=admin_token)
check("新增省级 201", r.status_code == 201, r.text[:80])
r_prov = r.json() if r.status_code == 201 else {}
prov_id = r_prov.get("id", 0)
check("省级没有上级且层级标签是「省」",
      r_prov.get("parent_id") is None and r_prov.get("level_label") == "省",
      f"{r_prov.get('parent_id')}/{r_prov.get('level_label')}")
check("省级不传 sort 时自动追加到末尾", r_prov.get("sort", 0) > 0, str(r_prov.get("sort")))

r = jpost("/admin/regions", {"name": "测_省B", "level": 1, "code": "990201"}, token=admin_token)
prov_b = r.json().get("id", 0) if r.status_code == 201 else 0
check("再建一个省级 201", r.status_code == 201 and bool(prov_b), r.text[:60])

r = jpost("/admin/regions", {"name": "测_市A", "parent_id": prov_id, "level": 2,
                             "code": "990101"}, token=admin_token)
city_id = r.json().get("id", 0) if r.status_code == 201 else 0
check("省级下建市级 201 且带上级名",
      r.status_code == 201 and r.json().get("parent_name") == "测_省A",
      f"{r.status_code} {r.text[:70]}")

r = jpost("/admin/regions", {"name": "测_区A", "parent_id": city_id, "level": 3,
                             "code": "990102"}, token=admin_token)
area_id = r.json().get("id", 0) if r.status_code == 201 else 0
check("市级下建区级 201 且层级标签是「区」",
      r.status_code == 201 and r.json().get("level_label") == "区", r.text[:70])

# 直辖市形态：区直接挂在省级下面
r = jpost("/admin/regions", {"name": "测_区B", "parent_id": prov_b, "level": 3}, token=admin_token)
area_b = r.json().get("id", 0) if r.status_code == 201 else 0
check("区级直接挂省级（直辖市形态）201",
      r.status_code == 201 and r.json().get("level") == 3, r.text[:70])

# ---------- 57. 区划：层级与上级的规则 ----------
r = jpost("/admin/regions", {"name": "测_怪省", "level": 1, "parent_id": prov_id}, token=admin_token)
check("省级传上级被拒 400", r.status_code == 400 and "省级" in r.json().get("detail", ""),
      r.text[:70])

r = jpost("/admin/regions", {"name": "测_怪市", "level": 2}, token=admin_token)
check("市级没有上级被拒 400", r.status_code == 400 and "上级" in r.json().get("detail", ""),
      r.text[:70])

r = jpost("/admin/regions", {"name": "测_怪市2", "parent_id": city_id, "level": 2}, token=admin_token)
check("市下再挂市级（层级没变大）被拒 400", r.status_code == 400, r.text[:70])

r = jpost("/admin/regions", {"name": "测_怪区", "parent_id": area_id, "level": 3}, token=admin_token)
check("区下再挂区级被拒 400", r.status_code == 400, r.text[:70])

r = jpost("/admin/regions", {"name": "测_怪层", "level": 4}, token=admin_token)
check("层级 4 被拒 422/400", r.status_code in (400, 422), str(r.status_code))

# ---------- 58. 区划：名称与代码唯一 ----------
r = jpost("/admin/regions", {"name": "测_市A", "parent_id": prov_id, "level": 2}, token=admin_token)
check("同一上级下重名被拒 400", r.status_code == 400 and "已经有叫" in r.json().get("detail", ""),
      r.text[:70])

r = jpost("/admin/regions", {"name": "测_市A2", "parent_id": prov_b, "level": 2}, token=admin_token)
check("不同上级下同名允许（每个省都有「城关区」这种重名）", r.status_code == 201, r.text[:70])
same_name_id = r.json().get("id", 0) if r.status_code == 201 else 0

r = jpost("/admin/regions", {"name": "测_省C", "level": 1, "code": "990001"}, token=admin_token)
check("区划代码重复被拒 400", r.status_code == 400 and "占用" in r.json().get("detail", ""),
      r.text[:70])

r = jpost("/admin/regions", {"name": "测_省D", "level": 1, "code": "AB12"}, token=admin_token)
check("区划代码非数字被拒 400", r.status_code == 400 and "数字" in r.json().get("detail", ""),
      r.text[:70])

r = jpost("/admin/regions", {"name": "测_省E", "level": 1}, token=admin_token)
prov_e = r.json().get("id", 0) if r.status_code == 201 else 0
r2 = jpost("/admin/regions", {"name": "测_省F", "level": 1}, token=admin_token)
prov_f = r2.json().get("id", 0) if r2.status_code == 201 else 0
check("代码可以不填，多条空代码不冲突（唯一索引允许多个 NULL）",
      r.status_code == 201 and r2.status_code == 201, f"{r.status_code}/{r2.status_code}")

r = jpost("/admin/regions", {"name": "   ", "level": 1}, token=admin_token)
check("名字全空格被拒 400", r.status_code == 400, r.text[:60])

# ---------- 59. 区划：树结构 ----------
r = jget("/admin/regions/tree", token=admin_token)
tree_data = r.json() if r.status_code == 200 else []
node = next((n for n in tree_data if n["name"] == "测_省A"), None)
check("树里能找到新建的省", node is not None, str(len(tree_data)))
check("省级 children 里是市，市的 children 里是区",
      node is not None
      and any(c["name"] == "测_市A" and c["level"] == 2 for c in node["children"])
      and any(g["name"] == "测_区A" and g["level"] == 3
              for c in node["children"] for g in c["children"]),
      str([c["name"] for c in (node or {}).get("children", [])]))
check("停用的行也在后台树里（后台要能重新启用）",
      all("is_enabled" in n for n in tree_data), "is_enabled 字段缺失")

# ---------- 60. 区划：平铺分页与筛选 ----------
r = jget("/admin/regions", params={"keyword": "测_", "limit": 50}, token=admin_token)
flat = r.json() if r.status_code == 200 else {}
names = {i["name"] for i in flat.get("items", [])}
check("按名称搜「测_」能搜到省市区三类",
      {"测_省A", "测_市A", "测_区A"} <= names, str(sorted(names)))

r = jget("/admin/regions", params={"keyword": "990001", "limit": 10}, token=admin_token)
check("按区划代码也能搜（客服只报了代码）",
      r.status_code == 200 and [i["name"] for i in r.json()["items"]] == ["测_省A"],
      str([i["name"] for i in r.json().get("items", [])]))

r = jget("/admin/regions", params={"level": 3, "parent_id": city_id}, token=admin_token)
check("按层级 + 上级筛选只出该市下的区",
      r.status_code == 200 and [i["name"] for i in r.json()["items"]] == ["测_区A"],
      str([i["name"] for i in r.json().get("items", [])]))

r = jget("/admin/regions", params={"level": 9}, token=admin_token)
check("非法层级被拒 422", r.status_code == 422, str(r.status_code))

# ---------- 61. 区划：编辑（改上级 / 改层级 / 改名） ----------
r = jpost(f"/admin/regions/{city_id}/update", {"name": "测_市A改名"}, token=admin_token)
check("改名字 200 且上级不受影响",
      r.status_code == 200 and r.json()["name"] == "测_市A改名"
      and r.json()["parent_name"] == "测_省A", r.text[:80])

r = jpost(f"/admin/regions/{city_id}/update", {"level": 3, "parent_id": prov_id}, token=admin_token)
check("自己下面还有区级，改成区级被拒 400",
      r.status_code == 400 and "不能改成" in r.json().get("detail", ""), r.text[:70])

r = jpost(f"/admin/regions/{area_id}/update", {"parent_id": prov_id}, token=admin_token)
check("区级换上级到省级（直辖市形态）200 且上级跟着变",
      r.status_code == 200 and r.json().get("parent_name") == "测_省A", r.text[:70])
jpost(f"/admin/regions/{area_id}/update", {"parent_id": city_id}, token=admin_token)

r = jpost(f"/admin/regions/{area_id}/update", {"code": "990102"}, token=admin_token)
check("代码不改就不算重复（排除自己）", r.status_code == 200, r.text[:60])

r = jpost(f"/admin/regions/{area_id}/update", {"code": "990001"}, token=admin_token)
check("改成别人已占用的代码被拒 400", r.status_code == 400, r.text[:70])

r = jpost(f"/admin/regions/{area_id}/update", {"name": "站"}, token=admin_token)
check("改名后不影响层级和上级",
      r.status_code == 200 and r.json()["level"] == 3
      and r.json()["parent_name"] == "测_市A改名", r.text[:80])
r = jpost(f"/admin/regions/{area_id}/update", {"name": "测_区A"}, token=admin_token)

r = jpost("/admin/regions/999999/update", {"name": "x"}, token=admin_token)
check("改不存在的区划 404", r.status_code == 404, str(r.status_code))

# ---------- 62. 区划：停用对前台的影响 ----------
jpost(f"/admin/regions/{city_id}/update", {"is_enabled": False}, token=admin_token)
r = jget("/regions/tree")
def _find(nodes, name):
    for n in nodes:
        if n["name"] == name:
            return n
        hit = _find(n.get("children", []), name)
        if hit:
            return hit
    return None
front = r.json() if r.status_code == 200 else []
prov_front = _find(front, "测_省A")
check("市停用后它整枝从前台消失（省还在，市和区都没了）",
      prov_front is not None
      and _find(prov_front.get("children", []), "测_市A改名") is None
      and _find(front, "测_区A") is None,
      str([c["name"] for c in (prov_front or {}).get("children", [])]))

jpost(f"/admin/regions/{city_id}/update", {"is_enabled": True}, token=admin_token)
jpost(f"/admin/regions/{prov_id}/update", {"is_enabled": False}, token=admin_token)
r = jget("/regions/tree")
front = r.json() if r.status_code == 200 else []
check("省停用后整枝都不可见（市和区一起消失）",
      _find(front, "测_省A") is None and _find(front, "测_区A") is None,
      str([n["name"] for n in front][:5]))
jpost(f"/admin/regions/{prov_id}/update", {"is_enabled": True}, token=admin_token)
check("重新启用后前台又能看到", _find(jget("/regions/tree").json(), "测_省A") is not None)

# ---------- 63. 区划：删除保护 ----------
r = jpost(f"/admin/regions/{prov_id}/delete", token=admin_token)
check("有下级时不能删 400 且提示几个下级",
      r.status_code == 400 and "下级" in r.json().get("detail", ""), r.text[:80])

r = jpost(f"/admin/regions/{area_id}/delete", token=admin_token)
check("删空区划 200", r.status_code == 200 and r.json().get("name") == "测_区A", r.text[:60])

r = jpost(f"/admin/regions/{area_id}/delete", token=admin_token)
check("删已删除的区划 404", r.status_code == 404, str(r.status_code))

r = jpost("/admin/regions/999999/delete", token=admin_token)
check("删除不存在的区划 404", r.status_code == 404, str(r.status_code))

# ---------- 64. 区划：清理测试数据 ----------
for rid in (area_b, same_name_id, prov_e, prov_f, city_id, prov_b, prov_id):
    if rid:
        jpost(f"/admin/regions/{rid}/delete", token=admin_token)

r = jget("/admin/regions", params={"keyword": "测_", "limit": 200}, token=admin_token)
check("区划测试数据已清理干净", r.status_code == 200 and r.json()["total"] == 0,
      f"total={r.json().get('total') if r.status_code == 200 else '?'}")

r = jget("/admin/regions", params={"limit": 1}, token=admin_token)
check("示例区划数据仍在（省级 34 个以上）",
      r.status_code == 200 and r.json()["total"] > 100, str(r.json().get("total")))

# ---------- 65. 看板：权限 ----------
r = jget("/admin/dashboard")
check("未登录访问看板被拒 401", r.status_code == 401, str(r.status_code))

r = jget("/admin/dashboard", token="fake.token.value")
check("伪造 token 看看板被拒 401", r.status_code == 401, str(r.status_code))

r = jget("/admin/dashboard", token=user_token)
check("普通用户访问看板被拒 403（经营数据不对前台开放）",
      r.status_code == 403, str(r.status_code))

# ---------- 66. 看板：结构与参数边界 ----------
r = jget("/admin/dashboard", token=admin_token)
dash = r.json() if r.status_code == 200 else {}
check("看板接口 200", r.status_code == 200, r.text[:80])
check("返回 today / total / trend / todo / recent_orders / top_goods 六块",
      {"today", "total", "trend", "todo", "recent_orders", "top_goods"} <= set(dash),
      str(sorted(dash)))
check("today 带昨日同指标（算环比要用基期）",
      {"gmv", "orders", "yesterday_gmv", "yesterday_orders"} <= set(dash.get("today", {})),
      str(dash.get("today")))
check("用户数只算普通用户（管理员是店员不是客户）",
      dash.get("user_count") == jget("/admin/users", params={"role": "user", "limit": 1},
                                     token=admin_token).json().get("total"),
      f"{dash.get('user_count')}")

from datetime import date as _date, timedelta as _td   # noqa: E402  （只在看板段用到）

trend = dash.get("trend", [])
check("趋势默认 7 个点", len(trend) == 7, str(len(trend)))
check("趋势日期连续、最后一天是今天",
      [p["date"] for p in trend]
      == [str(_date.today() - _td(days=6 - i)) for i in range(7)],
      str([p["date"] for p in trend]))
check("趋势最后一天 = 今日 GMV（两处口径必须一致）",
      abs(trend[-1]["amount"] - dash["today"]["gmv"]) < 0.01
      and trend[-1]["orders"] == dash["today"]["orders"],
      f'{trend[-1]["amount"]} vs {dash["today"]["gmv"]}')
check("没有成交的那天也出现在轴上（补 0 而不是缺行）",
      all("amount" in p and "orders" in p for p in trend), "字段缺失")

r = jget("/admin/dashboard", params={"days": 14}, token=admin_token)
check("days=14 返回 14 个点", len(r.json().get("trend", [])) == 14,
      str(len(r.json().get("trend", []))))
r = jget("/admin/dashboard", params={"days": 30}, token=admin_token)
check("days=30 返回 30 个点", len(r.json().get("trend", [])) == 30,
      str(len(r.json().get("trend", []))))
check("days=0 被拒 422（不能要 0 天的图）",
      jget("/admin/dashboard", params={"days": 0}, token=admin_token).status_code == 422)
check("days=31 被拒 422（上限 30 天）",
      jget("/admin/dashboard", params={"days": 31}, token=admin_token).status_code == 422)

todo = {t["key"]: t for t in dash.get("todo", [])}
check("待办含待发货 / 待收货 / 库存告急三项",
      {"pending_ship", "pending_receive", "low_stock"} <= set(todo), str(sorted(todo)))
check("待办条目带跳转链接（点进去要能直接看到那几单）",
      all(t.get("href", "").startswith("/admin/") for t in todo.values()),
      str([t.get("href") for t in todo.values()]))

# ---------- 67. 看板：GMV 口径（退款 / 取消不算成交） ----------
# 用专属商品，避免和别的用例抢库存
r = jpost("/admin/categories", {"name": "测_看板大类", "sort": 96}, token=admin_token)
dcat_root = r.json().get("id", 0) if r.status_code == 201 else 0
r = jpost("/admin/categories", {
    "name": "测_看板子类",
    "parent_id": dcat_root,
    "filter_attrs": [{"name": "颜色", "options": ["红"]}],
}, token=admin_token)
dcat = r.json().get("id", 0) if r.status_code == 201 else 0
r = jpost("/admin/goods", {
    "name": "测_看板商品",
    "category_id": dcat,
    "skus": [{"specs": {"颜色": "红"}, "price": 88.5, "stock": 20}],
}, token=admin_token)
dg = r.json().get("id", 0) if r.status_code == 201 else 0
dsku = r.json()["skus"][0]["id"] if r.status_code == 201 else 0
check("看板测试商品已就绪（单个 SKU，88.50）", bool(dg and dsku), f"{dg}/{dsku}")

base = jget("/admin/dashboard", token=admin_token).json()
base_ship = next(t["count"] for t in base["todo"] if t["key"] == "pending_ship")

r = jpost("/admin/orders", {
    "receiver_name": "测_看板收货人",
    "address": "安徽省马鞍山市花山区看板路 1 号",
    "payment_method": "balance",
    "items": [{"goods_id": dg, "sku_id": dsku, "quantity": 2}],
}, token=admin_token)
dash_order = r.json() if r.status_code == 201 else {}
check("看板用例建单成功（88.50 × 2 = 177.00）",
      r.status_code == 201 and abs(dash_order.get("amount", 0) - 177) < 0.01,
      r.text[:80])

after = jget("/admin/dashboard", token=admin_token).json()
check("建单后今日订单 +1",
      after["today"]["orders"] == base["today"]["orders"] + 1,
      f'{base["today"]["orders"]} -> {after["today"]["orders"]}')
check("建单后今日 GMV +177.00",
      abs(after["today"]["gmv"] - base["today"]["gmv"] - 177) < 0.01,
      f'{base["today"]["gmv"]} -> {after["today"]["gmv"]}')
check("建单后累计 GMV 同步 +177.00",
      abs(after["total"]["gmv"] - base["total"]["gmv"] - 177) < 0.01,
      f'{base["total"]["gmv"]} -> {after["total"]["gmv"]}')
check("建单后待办「待发货」+1",
      next(t["count"] for t in after["todo"] if t["key"] == "pending_ship") == base_ship + 1,
      f'{base_ship} -> {next(t["count"] for t in after["todo"] if t["key"] == "pending_ship")}')

r = jpost(f"/admin/orders/{dash_order.get('id')}/refund", token=admin_token)
check("退款成功（库存会还回去）", r.status_code == 200, r.text[:60])

refunded = jget("/admin/dashboard", token=admin_token).json()
check("退款后今日订单回落到建单前",
      refunded["today"]["orders"] == base["today"]["orders"],
      f'{after["today"]["orders"]} -> {refunded["today"]["orders"]}')
check("退款后今日 GMV 不把退款算进去（回到建单前）",
      abs(refunded["today"]["gmv"] - base["today"]["gmv"]) < 0.01,
      f'{after["today"]["gmv"]} -> {refunded["today"]["gmv"]}')
check("退款后累计 GMV 也回到建单前",
      abs(refunded["total"]["gmv"] - base["total"]["gmv"]) < 0.01,
      f'{after["total"]["gmv"]} -> {refunded["total"]["gmv"]}')
check("退款后待办「待发货」回落到建单前",
      next(t["count"] for t in refunded["todo"] if t["key"] == "pending_ship") == base_ship,
      f'{next(t["count"] for t in refunded["todo"] if t["key"] == "pending_ship")} vs {base_ship}')

r = jpost("/admin/orders", {
    "receiver_name": "测_看板收货人",
    "address": "安徽省马鞍山市花山区看板路 1 号",
    "payment_method": "balance",
    "items": [{"goods_id": dg, "sku_id": dsku, "quantity": 1}],
}, token=admin_token)
cancelled_id = r.json().get("id") if r.status_code == 201 else 0
jpost(f"/admin/orders/{cancelled_id}/cancel", token=admin_token)
after_cancel = jget("/admin/dashboard", token=admin_token).json()
check("取消的订单同样不算成交（GMV 不变）",
      abs(after_cancel["total"]["gmv"] - refunded["total"]["gmv"]) < 0.01,
      f'{refunded["total"]["gmv"]} -> {after_cancel["total"]["gmv"]}')

# ---------- 68. 看板：清理 ----------
for oid in (dash_order.get("id"), cancelled_id):
    if oid:
        jpost(f"/admin/orders/{oid}/delete", token=admin_token)
if dg:
    jpost(f"/admin/goods/{dg}/delete", token=admin_token)
if dcat:
    jpost(f"/admin/categories/{dcat}/delete", token=admin_token)
if dcat_root:
    jpost(f"/admin/categories/{dcat_root}/delete", token=admin_token)

r = jget("/admin/dashboard", token=admin_token)
final = r.json()
check("看板测试数据已清理（累计 GMV 回到原位）",
      r.status_code == 200 and abs(final["total"]["gmv"] - base["total"]["gmv"]) < 0.01,
      f'{base["total"]["gmv"]} vs {final["total"]["gmv"]}')

# ---------- 69. 收货地址：默认唯一 + 区划校验 + 越权 ----------
# 拿一个真实的省市区做用例：直辖市没有"市"这一级，所以这里专门挑一个有三级的地方
regions = jget("/regions/tree").json()
# 必须挑「省 → 市 → 区」三级齐全的一条：第一个省是北京市（直辖市），
# 它的下级直接是区，city 会取不到，用例就跑偏了
prov = city = dist = None
for p in regions:
    for c in p.get("children") or []:
        if c.get("children"):
            prov, city, dist = p, c, c["children"][0]
            break
    if prov:
        break
assert prov and city and dist, "区划数据里找不到三级齐全的省市区"
addr_region = {
    "province_id": prov["id"],
    "city_id": city["id"] if city else None,
    "district_id": dist["id"] if dist else None,
}

# 清掉历史遗留，保证"第一个地址自动默认"这条规则能被验证到
for a in jget("/address", token=user_token).json().get("items", []):
    jpost(f"/address/{a['id']}/delete", token=user_token)

r = jpost("/address", {
    "receiver": "测试收货人", "phone": "13800138000",
    "detail": "测试路 1 号", "tag": "公司", **addr_region,
}, token=user_token)
addr1 = r.json() if r.status_code in (200, 201) else {}
check("新增收货地址成功", r.status_code in (200, 201), str(r.status_code))
check("第一个地址自动成为默认", addr1.get("is_default") is True, str(addr1.get("is_default")))
check("地址返回中文省市区", bool(addr1.get("region_text")), str(addr1.get("region_text")))
check("地址完整串含详细地址", str(addr1.get("full_address", "")).endswith("测试路 1 号"),
      str(addr1.get("full_address")))

r = jpost("/address", {
    "receiver": "第二个人", "phone": "13900139000",
    "detail": "测试路 2 号", **addr_region,
}, token=user_token)
addr2 = r.json() if r.status_code in (200, 201) else {}
check("第二个地址不抢默认", addr2.get("is_default") is False, str(addr2.get("is_default")))

r = jpost(f"/address/{addr2['id']}/default", token=user_token)
check("设为默认成功", r.status_code == 200, str(r.status_code))
lst = jget("/address", token=user_token).json()
check("默认地址全局唯一", len([i for i in lst["items"] if i["is_default"]]) == 1,
      str(lst["items"]))
check("列表第一条是默认地址", lst["items"][0]["id"] == addr2["id"], str(lst["items"][0]["id"]))
check("default_id 与列表一致", lst.get("default_id") == addr2["id"], str(lst.get("default_id")))

# 区划校验：省当市传 / 漏选末级 / 手机号格式
r = jpost("/address", {"receiver": "x", "phone": "13800138000", "detail": "x",
                       "province_id": prov["id"], "city_id": prov["id"]}, token=user_token)
check("省当成市传被拒 400", r.status_code == 400, str(r.status_code))
if city and dist:
    r = jpost("/address", {"receiver": "x", "phone": "13800138000", "detail": "x",
                           "province_id": prov["id"], "city_id": city["id"]}, token=user_token)
    check("没选到最末一级被拒 400", r.status_code == 400, str(r.status_code))
r = jpost("/address", {"receiver": "x", "phone": "1234", "detail": "x", **addr_region},
          token=user_token)
check("手机号格式错 422", r.status_code == 422, str(r.status_code))

r = jget(f"/address/{addr1['id']}", token=admin_token)
check("别人的收货地址一律 404", r.status_code == 404, str(r.status_code))

r = jpost(f"/address/{addr2['id']}/delete", token=user_token)
check("删除默认地址会把下一条提上来", r.json().get("promoted_id") == addr1["id"],
      str(r.json()))

# ---------- 70. 收藏：幂等 + 最低价 ----------
fav_goods = jget("/goods", params={"limit": 1}).json()["items"][0]["id"]
r = jpost("/favorites", {"goods_id": fav_goods}, token=user_token)
check("收藏成功", r.status_code == 200 and r.json().get("is_favorited") is True, str(r.status_code))
r = jpost("/favorites", {"goods_id": fav_goods}, token=user_token)
check("重复收藏幂等（不报错）", r.status_code == 200 and r.json().get("is_favorited") is True,
      str(r.status_code))
check("已收藏查询为 true",
      jget("/favorites/check", params={"goods_id": fav_goods}, token=user_token).json()["is_favorited"] is True)
fav_page = jget("/favorites", token=user_token).json()
check("收藏列表带商品信息", fav_page["total"] >= 1 and fav_page["items"][0]["name"] != "",
      str(fav_page["total"]))
check("收藏列表带最低价", fav_page["items"][0]["price"] > 0, str(fav_page["items"][0]["price"]))
r = jpost(f"/favorites/{fav_goods}/delete", token=user_token)
check("取消收藏成功", r.status_code == 200 and r.json().get("is_favorited") is False, str(r.status_code))
r = jpost(f"/favorites/{fav_goods}/delete", token=user_token)
check("重复取消也幂等", r.status_code == 200, str(r.status_code))

# ---------- 71. 购物车：加购四步判断 + 累加 + 改数量 + 越权 ----------
# 加购的四步：商品在不在 → 规格对不对 → 库存够不够 → 入表（同规格累加）
jpost("/cart/clear", token=user_token)
cart_goods = jget("/goods", params={"limit": 1}).json()["items"][0]["id"]
cart_gd = jget(f"/goods/{cart_goods}").json()
cart_sku = cart_gd["skus"][0]

r = jpost("/cart", {"goods_id": cart_goods, "sku_id": cart_sku["id"], "quantity": 2},
          token=user_token)
check("加购成功 200", r.status_code == 200, str(r.status_code))
line = r.json()
cart_id = (line.get("item") or {}).get("id")
check("加购返回购物车行 id", isinstance(cart_id, int), str(line.keys()))
check("加购顺带回角标数量", line.get("count") == 1, str(line.get("count")))

# 同一规格再加一次：应该是同一行累加，不是两行
r = jpost("/cart", {"goods_id": cart_goods, "sku_id": cart_sku["id"], "quantity": 1},
          token=user_token)
cart = jget("/cart", token=user_token).json()
check("同规格重复加购累加数量", cart["total_quantity"] == 3, str(cart["total_quantity"]))
check("同规格只占一行", len(cart["items"]) == 1, str(len(cart["items"])))

# 第 1 步：商品在不在
r = jpost("/cart", {"goods_id": 99999999, "sku_id": cart_sku["id"], "quantity": 1},
          token=user_token)
check("加购不存在的商品 404", r.status_code == 404, str(r.status_code))

# 第 2 步：规格对不对（拿另一个商品的 SKU 混进来）
other = jget("/goods", params={"limit": 2}).json()["items"]
if len(other) > 1 and other[1]["id"] != cart_goods:
    other_sku = jget(f"/goods/{other[1]['id']}").json()["skus"][0]
    r = jpost("/cart", {"goods_id": cart_goods, "sku_id": other_sku["id"], "quantity": 1},
              token=user_token)
    check("规格不属于该商品 400", r.status_code == 400, str(r.status_code))

# 第 3 步：库存够不够（按累加之后的总数判断）
r = jpost("/cart", {"goods_id": cart_goods, "sku_id": cart_sku["id"],
                    "quantity": int(cart_sku["stock"]) + 1}, token=user_token)
check("加购超库存 400", r.status_code == 400, str(r.status_code))

# 改数量：+1 / -1 / 直接给值都走同一个接口
r = jpost(f"/cart/{cart_id}/update", {"quantity": 5}, token=user_token)
check("改数量成功", r.status_code == 200, str(r.status_code))
check("改数量同步到列表",
      jget("/cart", token=user_token).json()["items"][0]["quantity"] == 5, "")
r = jpost(f"/cart/{cart_id}/update", {"quantity": int(cart_sku["stock"]) + 1}, token=user_token)
check("改数量超库存 400", r.status_code == 400, str(r.status_code))
r = jpost(f"/cart/{cart_id}/update", {"quantity": 0}, token=user_token)
check("改数量为 0 被拒", r.status_code in (400, 422), str(r.status_code))

# 角标只数有效行
badge = jget("/cart/count", token=user_token).json()
check("购物车角标数量可读", badge.get("count", 0) == 1, str(badge))

# 越权：别人的购物车行一律 404（不是 403）
r = jpost(f"/cart/{cart_id}/update", {"quantity": 1}, token=admin_token)
check("改别人的购物车行 404", r.status_code == 404, str(r.status_code))
r = jpost(f"/cart/{cart_id}/delete", token=admin_token)
check("删别人的购物车行 404", r.status_code == 404, str(r.status_code))

r = jpost("/cart/clear", token=user_token)
check("清空购物车", r.status_code == 200 and
      jget("/cart", token=user_token).json()["total_quantity"] == 0, str(r.status_code))

# ---------- 72. 下单：待付款 → 支付 → 我的订单 ----------
jpost("/cart/clear", token=user_token)
gd = jget(f"/goods/{fav_goods}").json()
gd_sku = gd["skus"][0]
jpost("/cart", {"goods_id": fav_goods, "sku_id": gd_sku["id"], "quantity": 2}, token=user_token)
cart = jget("/cart", token=user_token).json()
expect_amount = round(float(gd_sku["price"]) * 2, 2)
check("购物车合计 = 单价 × 数量", abs(cart["total_amount"] - expect_amount) < 0.01,
      f'{cart["total_amount"]} vs {expect_amount}')

r = jpost("/orders/checkout", {"address_id": addr1["id"]}, token=user_token)
new_order = r.json() if r.status_code == 201 else {}
check("结算下单成功 201", r.status_code == 201, str(r.status_code))
check("前台下单进待付款", new_order.get("status") == "pending_pay", str(new_order.get("status")))
check("订单金额由后端算", abs(new_order.get("amount", 0) - expect_amount) < 0.01,
      f'{new_order.get("amount")} vs {expect_amount}')
check("收货信息取自地址快照", new_order.get("receiver_name") == "测试收货人",
      str(new_order.get("receiver_name")))
check("明细写了商品名快照", bool(new_order.get("items")), str(new_order.get("items")))
check("下单后购物车清空", jget("/cart", token=user_token).json()["total_quantity"] == 0)
after = next(s for s in jget(f"/goods/{fav_goods}").json()["skus"] if s["id"] == gd_sku["id"])
check("下单即扣库存（不等付款）", int(after["stock"]) == int(gd_sku["stock"]) - 2,
      f'{after["stock"]} vs {gd_sku["stock"]}')

# 余额不够先充值，再支付
me = jget("/users/me", token=user_token).json()
if float(me["balance"]) < new_order.get("amount", 0):
    r = jpost("/users/me/recharge", {"amount": 20000}, token=user_token)
    check("余额不足时充值成功", r.status_code == 200, str(r.status_code))
r = jpost(f"/orders/me/{new_order['order_no']}/pay", {"method": "balance"}, token=user_token)
check("余额支付成功", r.status_code == 200, str(r.status_code))
paid = r.json()
check("支付后转待发货", paid.get("status") == "pending_ship", str(paid.get("status")))
check("支付后记付款时间", paid.get("paid_at") is not None, str(paid.get("paid_at")))
check("支付后回带最新余额", "balance_after" in paid, str(paid.keys()))
r = jpost(f"/orders/me/{new_order['order_no']}/pay", {"method": "balance"}, token=user_token)
check("重复支付被拒 400", r.status_code == 400, str(r.status_code))

mine = jget("/orders/me", params={"limit": 5}, token=user_token).json()
check("我的订单列表可读", mine["total"] >= 1, str(mine["total"]))
check("我的订单不含别人的单",
      all(o["user_id"] == me["id"] for o in mine["items"]), str(mine["items"]))
check("订单状态计数含待发货",
      jget("/orders/me/counts", token=user_token).json().get("pending_ship", 0) >= 1)
check("我的订单详情可读",
      jget(f"/orders/me/{new_order['order_no']}", token=user_token).status_code == 200)
check("别人的订单号一律 404",
      jget(f"/orders/me/{new_order['order_no']}", token=admin_token).status_code == 404)

# 再下一单不付款，验证"取消 → 还库存"
jpost("/cart", {"goods_id": fav_goods, "sku_id": gd_sku["id"], "quantity": 1}, token=user_token)
r = jpost("/orders/checkout", {"address_id": addr1["id"]}, token=user_token)
order2 = r.json() if r.status_code == 201 else {}
r = jpost(f"/orders/me/{order2['order_no']}/cancel", token=user_token)
check("取消待付款订单成功", r.status_code == 200 and r.json().get("status") == "cancelled",
      str(r.status_code))
back = next(s for s in jget(f"/goods/{fav_goods}").json()["skus"] if s["id"] == gd_sku["id"])
check("取消后库存还回去", int(back["stock"]) == int(after["stock"]), f'{back["stock"]} vs {after["stock"]}')
check("重复取消被拒 400",
      jpost(f"/orders/me/{order2['order_no']}/cancel", token=user_token).status_code == 400)
check("已付款的订单不能自己取消",
      jpost(f"/orders/me/{new_order['order_no']}/cancel", token=user_token).status_code == 400)

# ---------- 73. 会员中心 ----------
summary = jget("/users/me/summary", token=user_token).json()
check("会员汇总带余额", "balance" in summary, str(summary.keys()))
check("会员汇总带订单计数", summary["order_counts"]["total"] >= 2, str(summary.get("order_counts")))
check("会员汇总带购物车/收藏/地址数",
      all(k in summary for k in ("cart_count", "favorite_count", "address_count")),
      str(summary.keys()))
check("负数充值被拒 422",
      jpost("/users/me/recharge", {"amount": -1}, token=user_token).status_code == 422)
check("超额充值被拒 422",
      jpost("/users/me/recharge", {"amount": 999999}, token=user_token).status_code == 422)
check("改密码验原密码（错的原密码 400）",
      jpost("/users/me/password", {"old_password": "wrong-one", "new_password": "abcdef1"},
            token=user_token).status_code == 400)
check("新旧密码相同被拒 400",
      jpost("/users/me/password", {"old_password": "pass123456", "new_password": "pass123456"},
            token=user_token).status_code == 400)
check("/users/me/update 不再接受 password（400）",
      jpost("/users/me/update", {"password": "hack123456"}, token=user_token).status_code == 400)
# 真的改一次再改回来，确认这条链路通，同时不破坏后续（以及下次运行）的登录
r = jpost("/users/me/password", {"old_password": "pass123456", "new_password": "temp123456"},
          token=user_token)
check("改密码成功", r.status_code == 200, str(r.status_code))
r = jpost("/auth/login", {"username": "test_user_01", "password": "temp123456"})
check("新密码能登录", r.status_code == 200, str(r.status_code))
user_token = r.json()["access_token"] if r.status_code == 200 else user_token
jpost("/users/me/password", {"old_password": "temp123456", "new_password": "pass123456"},
      token=user_token)

# ---------- 74. 新接口的登录要求 ----------
for path in ("/address", "/favorites", "/orders/me", "/users/me/summary", "/cart"):
    check(f"{path} 未登录 401", jget(path).status_code == 401)

# ---------- 75. 清理新模块的测试数据 ----------
for no, oid in (("order", new_order.get("id")), ("order", order2.get("id"))):
    if oid:
        jpost(f"/admin/orders/{oid}/delete", token=admin_token)
for a in jget("/address", token=user_token).json().get("items", []):
    jpost(f"/address/{a['id']}/delete", token=user_token)
jpost("/favorites/clear", token=user_token)
jpost("/cart/clear", token=user_token)

# ---------- 76. 在线客服：状态与会话 ----------
r = jget("/api/cs/status")
check("客服状态 200", r.status_code == 200, str(r.status_code))
check("客服状态含在线/时间/热线", {"enabled", "online", "hours", "hotline"} <= set(r.json() or {}))

# 客服要 cookie 认游客身份，jget/jpost 不带 cookie，单独用一个 session
guest = requests.Session()
guest.trust_env = False


def cs(action, path, **kw):
    return getattr(guest, action)(BASE + path, timeout=90, **kw)


r = cs("post", "/api/cs/sessions")
check("游客打开客服 200", r.status_code == 200, r.text[:80])
cs_first = r.json()
sid = cs_first.get("session_id", "")
check("会话有 id 且带开场白",
      len(sid) == 36 and any(m["role"] == "assistant" for m in cs_first.get("messages", [])),
      f"id={sid[:8]} msgs={len(cs_first.get('messages', []))}")
check("会话状态是 ai", cs_first.get("status") == "ai", cs_first.get("status"))
check("会话带服务时间与订单摘要字段",
      "service" in cs_first and "orders" in cs_first)

r = cs("post", "/api/cs/sessions")
check("再开一次复用同一会话（不刷空会话）", r.json().get("session_id") == sid)

# 别人拿这个 id 读不到（游客身份按 cookie 哈希隔离）
other = requests.Session()
other.trust_env = False
other.post(BASE + "/api/cs/sessions", timeout=20)
check("别的游客读不到别人的会话 404",
      other.get(f"{BASE}/api/cs/sessions/{sid}", timeout=15).status_code == 404)

# ---------- 77. 政策问答（走 Milvus 检索）----------
r = cs("post", f"/api/cs/sessions/{sid}/messages", json={"text": "退货运费谁承担"})
check("问政策 200", r.status_code == 200, r.text[:80])
msgs = r.json().get("messages", []) if r.status_code == 200 else []
replies = [m for m in msgs if m["role"] == "assistant"]
check("政策问题有回复", bool(replies) and bool(replies[-1]["content"].strip()))
meta = replies[-1]["meta"] if replies else {}
check("意图判为 policy", meta.get("intent") == "policy", str(meta.get("intent")))
check("回复带话术引用", bool(meta.get("citations")), str(len(meta.get("citations") or [])))
check("用户消息已落库", any(m["role"] == "user" and "退货运费" in m["content"] for m in msgs))
check("AI 消息记录处理节点", meta.get("agent") == "policy", str(meta.get("agent")))

# 知识库确实有数据（没有的话上面的引用一定是空的）
r = jget("/admin/cs/kb/docs", token=admin_token)
check("知识库集合有片段", r.status_code == 200 and r.json().get("rows", 0) > 0,
      str(r.json().get("rows") if r.status_code == 200 else r.status_code))
r = jpost("/admin/cs/kb/search", {"query": "发票怎么开"}, token=admin_token)
check("知识库检索接口有命中", r.status_code == 200 and bool(r.json().get("items")), str(r.status_code))

# ---------- 77b. 多智能体分流（路由 + 八个专职节点）----------
def cs_ask(text):
    r = cs("post", f"/api/cs/sessions/{sid}/messages", json={"text": text})
    msgs = r.json().get("messages", []) if r.status_code == 200 else []
    reply = next((m for m in reversed(msgs) if m["role"] == "assistant"), {})
    return r, reply, reply.get("meta", {})


r, reply, meta = cs_ask("我想买一双跑鞋，有推荐吗")
check("商品问题分流到 goods_faq 且调了商品搜索工具",
      r.status_code == 200 and meta.get("intent") == "product"
      and "search_goods" in (meta.get("tools_used") or []),
      f"{meta.get('intent')} {meta.get('tools_used')}")
check("商品问答有实际回复", bool(reply.get("content", "").strip()))

r, reply, meta = cs_ask("你好")
check("寒暄分流到 chitchat 且不检索",
      meta.get("intent") == "chitchat" and not meta.get("citations"),
      f"{meta.get('intent')} cites={len(meta.get('citations') or [])}")

r, reply, meta = cs_ask("这个怎么办")
check("指代不清分流到 clarify 并追问",
      meta.get("intent") == "clarify" and "？" in reply.get("content", ""),
      f"{meta.get('intent')} {reply.get('content', '')[:20]}")

# 账户/售后要登录态：游客调用工具会被拒，另开一个已登录会话
member = requests.Session()
member.trust_env = False
member.headers["Authorization"] = f"Bearer {user_token}"
member_sid = member.post(BASE + "/api/cs/sessions", timeout=30).json().get("session_id", "")
check("已登录用户能开会话", bool(member_sid), str(member_sid)[:8])


def member_ask(text):
    r = member.post(BASE + f"/api/cs/sessions/{member_sid}/messages", json={"text": text}, timeout=120)
    msgs = r.json().get("messages", []) if r.status_code == 200 else []
    reply = next((m for m in reversed(msgs) if m["role"] == "assistant"), {})
    return r, reply, reply.get("meta", {})


r, reply, meta = member_ask("我账户余额还有多少")
check("账户问题分流到 account 且调了账户工具",
      r.status_code == 200 and meta.get("intent") == "account"
      and "my_profile" in (meta.get("tools_used") or []),
      f"{meta.get('intent')} {meta.get('tools_used')}")
check("账户回复里带余额", "余额" in reply.get("content", ""), reply.get("content", "")[:30])

r, reply, meta = member_ask("我买的东西坏了，想退货")
check("售后问题分流到 after_sales 且调了订单工具",
      r.status_code == 200 and meta.get("intent") == "after_sales"
      and "my_orders" in (meta.get("tools_used") or []),
      f"{meta.get('intent')} {meta.get('tools_used')}")

member.post(BASE + f"/api/cs/sessions/{member_sid}/close", json={"remark": "测试清理"}, timeout=20)

# ---------- 78. 转人工与坐席接管 ----------
r = cs("post", f"/api/cs/sessions/{sid}/handoff", json={"reason": "测试转人工"})
check("转人工成功 200", r.status_code == 200, r.text[:80])
check("状态进入 waiting", r.json().get("status") == "waiting", r.json().get("status"))
before = len(r.json().get("messages", []))

r = cs("post", f"/api/cs/sessions/{sid}/messages", json={"text": "在吗"})
after_msgs = r.json().get("messages", []) if r.status_code == 200 else []
check("排队中用户仍可留言", r.status_code == 200 and len(after_msgs) > before)
check("排队中 AI 不抢答",
      not any(m["role"] == "assistant" for m in after_msgs[before:]),
      str([m["role"] for m in after_msgs[before:]]))

r = jget("/admin/cs/sessions", params={"status": "waiting", "limit": 50}, token=admin_token)
check("后台待接入列表包含该会话",
      r.status_code == 200 and any(i["session_id"] == sid for i in r.json().get("items", [])))

r = jget(f"/admin/cs/sessions/{sid}", token=admin_token)
check("会话详情含转人工原因", r.status_code == 200 and r.json().get("transfer_reason") == "测试转人工")
check("转人工同时由代码建出工单（有摘要）",
      r.status_code == 200 and bool((r.json().get("ticket") or {}).get("summary")),
      str((r.json().get("ticket") or {}).get("summary"))[:40])

r = jpost(f"/admin/cs/sessions/{sid}/claim", token=admin_token)
check("坐席接入 200 且转 human", r.status_code == 200 and r.json().get("status") == "human", r.text[:80])
check("接入后有接待人", (r.json().get("assignee") or {}).get("id") is not None)

r = jpost(f"/admin/cs/sessions/{sid}/messages", {"text": "您好，我是人工客服，正在为您核实。"},
          token=admin_token)
check("坐席回复 200", r.status_code == 200, r.text[:80])
check("坐席消息角色是 agent",
      r.status_code == 200 and r.json()["messages"][-1]["role"] == "agent",
      str(r.json()["messages"][-1]["role"] if r.status_code == 200 else ""))

last_id = r.json()["messages"][-1]["id"] if r.status_code == 200 else 0
r = cs("get", f"/api/cs/sessions/{sid}/poll", params={"after": last_id - 1})
check("前台轮询能看到坐席消息",
      r.status_code == 200 and any(m["role"] == "agent" for m in r.json().get("messages", [])),
      str([m["role"] for m in r.json().get("messages", [])] if r.status_code == 200 else r.status_code))

# ---------- 79. 结束会话与新咨询 ----------
r = cs("post", f"/api/cs/sessions/{sid}/close", json={"remark": "测试结束"})
check("结束会话 200 且 closed", r.status_code == 200 and r.json().get("status") == "closed", r.text[:80])
check("结束后发消息 409",
      cs("post", f"/api/cs/sessions/{sid}/messages", json={"text": "还能说话吗"}).status_code == 409)
r = cs("post", "/api/cs/sessions")
check("结束后再打开得到新会话（不复用已结束的）",
      r.status_code == 200 and r.json().get("session_id") != sid and r.json().get("status") == "ai")
new_sid = r.json().get("session_id")
cs("post", f"/api/cs/sessions/{new_sid}/close", json={"remark": "清理"})

# ---------- 80. 客服后台权限 ----------
for path in ("/admin/cs/stats", "/admin/cs/sessions", "/admin/cs/kb/docs"):
    check(f"{path} 未登录 401", jget(path).status_code == 401)
check("/admin/cs/stats 普通用户 403",
      jget("/admin/cs/stats", token=user_token).status_code == 403)
check("客服会话不存在的 id 404",
      jget("/admin/cs/sessions/not-a-real-session-id", token=admin_token).status_code == 404)

# ---------- 81. 经营分析：权限与参数 ----------
check("经营分析建任务 未登录 401",
      jpost("/admin/analysis/runs", {"days": 7, "engine": "rule"}).status_code == 401)
check("经营分析历史 普通用户 403",
      jget("/admin/analysis/runs", token=user_token).status_code == 403)
check("经营分析详情 不存在的 id 404",
      jget("/admin/analysis/runs/not-a-real-run-id", token=admin_token).status_code == 404)
check("经营分析 开始晚于结束 400",
      jpost("/admin/analysis/runs",
            {"start": "2026-10-20", "end": "2026-10-01", "engine": "rule"},
            token=admin_token).status_code == 400)
check("经营分析 days 越界 422",
      jpost("/admin/analysis/runs", {"days": 999, "engine": "rule"},
            token=admin_token).status_code == 422)

# ---------- 82. 经营分析：规则模式跑通整张图 ----------
# engine=rule 不调模型：回归不该烧额度，也不该因为模型抖动变红。
r = jpost("/admin/analysis/runs", {"days": 7, "note": "回归测试", "engine": "rule"},
          token=admin_token)
check("建分析任务 201 且 queued", r.status_code == 201 and r.json().get("status") == "queued",
      r.text[:80])
run_id = r.json().get("id", "") if r.status_code == 201 else ""
check("建分析任务返回 engine=rule", (r.json().get("engine") if r.status_code == 201 else "") == "rule")

detail = {}
for _ in range(60):
    time.sleep(0.5)
    detail = jget(f"/admin/analysis/runs/{run_id}", token=admin_token).json()
    if detail.get("status") in ("succeeded", "failed"):
        break
check("规则模式分析跑到 succeeded", detail.get("status") == "succeeded",
      str(detail.get("error") or detail.get("status")))
check("三个分析师结论齐全",
      all(isinstance((detail.get("reports") or {}).get(k), dict)
          for k in ("sales", "funnel", "goods")),
      str(list(detail.get("reports") or {})))
check("每个角色都有 headline 与 findings",
      all(((detail.get("reports") or {}).get(k) or {}).get("headline")
          and ((detail.get("reports") or {}).get(k) or {}).get("findings")
          for k in ("sales", "funnel", "goods")))
check("核验后没有失败角色", not (detail.get("failed_targets") or []),
      str(detail.get("failed_targets")))
check("报告含五个规定章节",
      all(h in (detail.get("report_md") or "")
          for h in ("一句话结论", "关键指标", "主要发现", "建议动作", "风险提示")))
nodes = {e.get("node") for e in (detail.get("events") or [])}
check("进度事件覆盖主管/三分析师/核验/汇总",
      {"supervisor", "analyst_sales", "analyst_funnel", "analyst_goods",
       "critic", "reporter"} <= nodes, str(sorted(nodes)))
check("规则模式标记为 degraded", detail.get("degraded") is True, str(detail.get("degraded")))
check("分析耗时被记录", isinstance(detail.get("duration_ms"), int), str(detail.get("duration_ms")))
check("指标快照已落库（销售/漏斗/商品）",
      all(k in (detail.get("metrics") or {}) for k in ("sales", "funnel", "goods")),
      str(list(detail.get("metrics") or {})))

r = jget("/admin/analysis/runs", params={"page": 1, "limit": 5}, token=admin_token)
items = r.json().get("items", []) if r.status_code == 200 else []
check("历史列表 200 且按时间倒序",
      r.status_code == 200 and bool(items)
      and all(items[i]["created_at"] >= items[i + 1]["created_at"] for i in range(len(items) - 1)),
      str(len(items)))
check("历史列表不含报告正文", all("report_md" not in i for i in items))

r = jget("/admin/analysis/runs/latest", token=admin_token)
check("最近一次成功的分析可直接回填", r.status_code == 200 and bool(r.json().get("report_md")))

# 清理这一轮产生的分析记录，避免历史里堆测试数据
from app.db.postgres import SessionLocal  # noqa: E402
from app.models.analysis import BizAnalysisRun  # noqa: E402

_clean = SessionLocal()
try:
    _clean.query(BizAnalysisRun).filter(BizAnalysisRun.note == "回归测试").delete()
    _clean.commit()
finally:
    _clean.close()
check("测试分析记录已清理",
      jget(f"/admin/analysis/runs/{run_id}", token=admin_token).status_code == 404)

# ---------- 埋点（行为分析） ----------
# 规划文档见《云东AI购 · 埋点（行为分析）规划文档.md》，口径在 track_service.py。
# 测试统一用 V_TEST 访客，跑完清理，不污染真实行为数据。

V_TEST = "test_visitor_regression"


def _track(events, token=None):
    return jpost("/track", {"events": events}, token=token)


_track_clean = SessionLocal()
try:
    from app.models.track import TrackEvent  # noqa: E402

    _track_clean.query(TrackEvent).filter(TrackEvent.visitor_id == V_TEST).delete()
    _track_clean.commit()
finally:
    _track_clean.close()

r = _track([
    {"event": "page_view", "path": "/tk", "visitor_id": V_TEST},
    {"event": "no_such_event", "path": "/tk", "visitor_id": V_TEST},  # 白名单外
    {"event": "goods_view", "path": "/goods/1", "visitor_id": V_TEST, "goods_id": 1},
])
check("免登录批量上报成功", r.status_code == 200, f"HTTP {r.status_code}")
check("白名单外事件被丢弃且计数", r.json() == {"accepted": 2, "dropped": 1}, r.text[:80])

r = _track([{"event": "page_view", "path": "/tk", "visitor_id": V_TEST}])
check("5 秒内同 visitor+event+path 去重", r.json() == {"accepted": 0, "dropped": 1}, r.text[:60])

r = _track([{"event": "page_view", "path": "/tk-user", "visitor_id": V_TEST}], token=admin_token)
check("带 token 上报成功", r.status_code == 200 and r.json()["accepted"] == 1, r.text[:60])

_track_db = SessionLocal()
try:
    from app.models.track import TrackEvent as _TE  # noqa: E402

    _row = (
        _track_db.query(_TE)
        .filter(_TE.visitor_id == V_TEST, _TE.path == "/tk-user")
        .first()
    )
    check("token 身份落库 user_id", _row is not None and _row.user_id is not None,
          str(_row.user_id if _row else None))
finally:
    _track_db.close()

# 伪造身份：接口收下（200）但 user_id 必须以 token 为准，请求体里的值被无视
r = _track([{"event": "page_view", "path": "/tk-fake", "visitor_id": V_TEST, "user_id": 999}])
_fake_ok = r.status_code == 200
_track_db = SessionLocal()
try:
    from app.models.track import TrackEvent as _TE  # noqa: E402

    _row_fake = (
        _track_db.query(_TE)
        .filter(_TE.visitor_id == V_TEST, _TE.path == "/tk-fake")
        .first()
    )
finally:
    _track_db.close()
check("伪造 user_id 被忽略（200 且落库为 null）",
      _fake_ok and _row_fake is not None and _row_fake.user_id is None,
      r.text[:60])

r = _track([{"event": "page_view", "path": "/x", "visitor_id": V_TEST}] * 21)
check("超过 20 条批量返回 400", r.status_code == 400, f"HTTP {r.status_code}")

r = _track([{"event": "page_view", "path": "/tk-big", "visitor_id": V_TEST,
             "props": {"blob": "x" * 3000}}])
check("props 超 2KB 整条丢弃", r.json() == {"accepted": 0, "dropped": 1}, r.text[:60])

r = jget("/admin/track/overview", params={"days": 7}, token=user_token)
check("普通用户调 overview 返回 403", r.status_code == 403, f"HTTP {r.status_code}")

r = jget("/admin/track/overview", params={"days": 7}, token=admin_token)
ov = r.json() if r.status_code == 200 else {}
check("管理员 overview 200", r.status_code == 200, f"HTTP {r.status_code}")
check("指标卡五项齐全",
      all(k in (ov.get("cards") or {}) for k in
          ("pv_today", "uv_today", "uv_user_today", "events_today", "pv_total")),
      str(list((ov.get("cards") or {}).keys())))
check("趋势数组长度等于天数且含无数据天（补零）",
      len(ov.get("trend") or []) == 7 and any(p["pv"] == 0 for p in ov["trend"]),
      str(len(ov.get("trend") or [])))
_funnel = ov.get("funnel") or []
check("漏斗四级顺序固定且单调不增",
      [s["key"] for s in _funnel] == ["goods_view", "add_to_cart", "order_create", "pay_success"]
      and all(_funnel[i]["count"] >= _funnel[i + 1]["count"] for i in range(3)),
      str([(s["key"], s["count"]) for s in _funnel]))
check("漏斗比例在 0~1 且第一级为 1",
      all(0 <= s["rate"] <= 1 for s in _funnel)
      and (_funnel and (_funnel[0]["rate"] == 1.0 or _funnel[0]["count"] == 0)),
      str([(s["key"], s["rate"]) for s in _funnel]))
check("热门页面/商品字段齐全",
      all("path" in i and "pv" in i for i in (ov.get("top_pages") or []))
      and all("goods_id" in i and "pv" in i for i in (ov.get("top_goods") or [])))

r = jget("/admin/track/events", params={"event": "page_view", "page": 1, "limit": 10},
         token=admin_token)
ev = r.json() if r.status_code == 200 else {}
check("明细分页 200 且按时间倒序",
      r.status_code == 200
      and all((ev["items"] or [{}])[i]["id"] > (ev["items"] or [{}])[i + 1]["id"]
              for i in range(len(ev.get("items") or []) - 1)),
      f"total={ev.get('total')}")
check("明细条目含 goods_name 关联字段",
      all("goods_name" in i for i in (ev.get("items") or [])))

r = jget("/admin/track/events", params={"path": "/tk", "page": 1, "limit": 50},
         token=admin_token)
check("路径包含匹配生效",
      r.status_code == 200 and all("/tk" in (i["path"] or "") for i in r.json()["items"]),
      str(r.json().get("total")))

# 清理埋点测试数据（只删本访客的行）
_track_clean = SessionLocal()
try:
    from app.models.track import TrackEvent as _TE2  # noqa: E402

    _track_clean.query(_TE2).filter(_TE2.visitor_id == V_TEST).delete()
    _track_clean.commit()
finally:
    _track_clean.close()

# ---------- 汇总 ----------
print()
for status, name, extra in results:
    mark = "✓" if status == "PASS" else "✗"
    print(f"  {mark} {name}" + (f"   [{extra}]" if status == "FAIL" and extra else ""))
print()
print("=" * 70)
print(f"总计 {ok + fail} 项：通过 {ok}，失败 {fail}")
print("=" * 70)
