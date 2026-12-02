# 云东AI购 · 埋点（行为分析）规划文档

> 文档定位：~~可执行方案~~ **已实施定稿（2026-10-23）**，实施记录见第 15 节，与代码不一致处以代码为准。
> 关联文档：`云东AI购经营分析多智能体可执行方案.md`（那份是"看完数字问为什么"，这份是"数字从哪来"）。

---

## 1. 一句话

在商城前台的关键行为处埋点，把「浏览 / 搜索 / 加购 / 下单 / 支付」记成事件流；后台新增「行为分析」页，用事件流回答「用户卡在哪一步、哪些页面和商品被看、改版有没有用」。

**为什么值得做**：现在的经营分析只能看到结果（成交多少），看不到过程（多少人看了没买、卡在哪个环节）。埋点补的就是这段过程。

---

## 2. 范围

### 做

| # | 内容 |
| --- | --- |
| 1 | 事件表 `track_events`（PG），只追加不改不删 |
| 2 | 前台上报接口 `POST /track`（免登录、批量、有去重） |
| 3 | 前台埋点 SDK（`src/track/`），覆盖 10 个事件 |
| 4 | 后台聚合接口 `GET /admin/track/*`（管理员） |
| 5 | 后台「行为分析」页：4 张指标卡 + 近 7 日柱状图 + 转化漏斗 + 热门页面/商品 + 事件明细 |

### 不做（明确划掉，避免范围膨胀）

| 不做 | 理由 |
| --- | --- |
| 实时大屏 / WebSocket 推送 | 单人运营后台，刷新页面就够 |
| Kafka / ClickHouse | 日 PV 百级，一年不到 10 万行，PG 索引足够 |
| 引入 Redis 做缓冲 | 同上；埋点是"写多读少"，但绝对量小，直写 PG 更简单可靠 |
| 用户画像标签体系 | 需要长期数据 + 运营规则，先把原始事件攒起来再说 |
| 第三方 SDK（GA / PostHog / Umami） | 数据在自己库里才好和订单表 join；也不想引入外网依赖 |
| 后台前端埋点 | 后台只有你自己用，埋了没分析价值 |
| 热力图 / 会话录屏 | 成本远大于收益 |

---

## 3. 事件模型

### 3.1 事件白名单（10 个）

对齐参考图的筛选下拉，命名用 `snake_case`，**前端只能上报这个列表里的值**，后端白名单校验。

| event | 中文名 | 触发时机 | 必带 props | 触发文件 |
| --- | --- | --- | --- | --- |
| `page_view` | 浏览页面 | 每次路由变化（含首次进入） | — | `App.jsx`（全局） |
| `search` | 搜索 | 商品列表带关键词查询 | `keyword` | `pages/ShopList.jsx` |
| `goods_view` | 浏览商品 | 商品详情页挂载成功 | `goods_id` | `pages/GoodsDetail.jsx` |
| `add_to_cart` | 加购 | 加购成功回调里 | `goods_id`, `sku_id`, `qty` | `pages/GoodsDetail.jsx:177` |
| `favorite` | 收藏 | 收藏成功 / 取消 | `goods_id`, `action` | `pages/GoodsDetail.jsx`、`member/MemberFavorites.jsx` |
| `banner_click` | 点击轮播 | 点首页轮播图 | `banner_id` | `components/HeroCarousel.jsx` |
| `checkout_start` | 进入结算 | 购物车点「去结算」 | `items`, `amount` | `pages/Cart.jsx` |
| `order_create` | 下单 | 下单接口成功返回 | `order_no`, `amount` | `pages/Checkout.jsx` |
| `pay_success` | 支付 | 支付接口成功返回 | `order_no`, `method` | `pages/Pay.jsx` |
| `login` | 登录 | 登录成功 | `role` | `pages/Login.jsx` |

> 为什么登录也要埋：漏斗的分母是"访问者"，登录是「游客 → 可成交用户」的转折点，能算「登录后转化率」。

### 3.2 一条事件的形状

```json
{
  "event": "add_to_cart",
  "path": "/goods/12",
  "visitor_id": "v_9f3a1c2e...",
  "goods_id": 12,
  "props": { "sku_id": 34, "qty": 2 },
  "ts": "2026-10-23T03:12:44.512Z"
}
```

| 字段 | 谁给 | 说明 |
| --- | --- | --- |
| `event` | 前端 | 白名单内 |
| `path` | 前端 | 路由 pathname（**不含 query 全串**，搜索词进 props，避免脏路径） |
| `visitor_id` | 前端 | localStorage 里的 UUID，游客也有 |
| `goods_id` | 前端 | 可空，有就单独存一列（热门商品要按它 group by） |
| `props` | 前端 | 自由 JSONB，超过 2KB 拒绝 |
| `user_id` | **后端** | 从 Authorization 头解出来；未登录为 null。**前端传的 user_id 一律忽略** |
| `ts` | 前端（可选） | 客户端时间，仅做参考；**入库以服务端 `now()` 为准** |
| `ua` / `ip` | 后端 | 排障用，不进聚合 |

---

## 4. 数据表

新文件 `backend/app/models/track.py`，表 `track_events`：

```sql
CREATE TABLE track_events (
    id          BIGSERIAL PRIMARY KEY,
    event       VARCHAR(32)  NOT NULL,
    path        VARCHAR(200),
    visitor_id  VARCHAR(40)  NOT NULL,
    user_id     INTEGER REFERENCES users(id) ON DELETE SET NULL,
    goods_id    INTEGER REFERENCES goods(id) ON DELETE SET NULL,
    props       JSONB        NOT NULL DEFAULT '{}'::jsonb,
    ua          VARCHAR(200),
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT now()
);

CREATE INDEX ix_track_created       ON track_events (created_at DESC);
CREATE INDEX ix_track_event_created ON track_events (event, created_at DESC);
CREATE INDEX ix_track_goods         ON track_events (goods_id) WHERE goods_id IS NOT NULL;
CREATE INDEX ix_track_visitor       ON track_events (visitor_id, created_at DESC);
```

四个设计决定，都是踩过的坑：

1. **`user_id` / `goods_id` 用 `ON DELETE SET NULL`，不是 CASCADE。**
   埋点是历史事实。用户注销、商品下架之后，「上个月有 300 人看过这件商品」这条结论不能跟着消失。
   这和 `cart` 表（临时意图，跟着删）刚好相反，理由和 `orders` 一致。
2. **`created_at` 用 `TIMESTAMPTZ`，不存本地时间。**
   项目已知问题：`utils/format.js` 的 `fmtTime` 不换算时区，全站显示比本地早 8 小时。
   埋点从第一天就存 UTC 带时区，展示时统一换算 —— 不要在后面再补一个"早 8 小时"的坑。
3. **`props` 用 JSONB 不开表。**
   不同事件的附加字段差异大（搜索词 / sku / 金额 / 支付方式），开列会变成一堆 nullable 的宽表。
   需要按 props 查询时再抽列或建表达式索引。
4. **只追加，不做 UPDATE / DELETE 业务接口。**
   数据修正靠 SQL 脚本，避免"改了事件导致漏斗变了"这种无法追溯的情况。

**容量估算**：日 PV 按 300、人均 8 个事件算 ≈ 2400 行/天 ≈ 88 万行/年。PG 单表毫无压力，
两年内不需要分区。超过千万行再按月分区（`PARTITION BY RANGE (created_at)`）。

---

## 5. 接口

### 5.1 上报：`POST /track`（免登录）

住 `backend/app/router/comment/track.py`（**通用组，不要求登录** —— 游客也要能埋）。

```
POST /track
Content-Type: application/json
Authorization: Bearer <token>   // 可选，有就解析出 user_id

{ "events": [ {...}, {...} ] }   // 1..20 条
```

| 规则 | 值 | 理由 |
| --- | --- | --- |
| 单次批量上限 | 20 条 | 超过拒绝而不是截断，前端才知道自己漏了 |
| 单条 props 上限 | 2KB | 防止有人把整个商品详情塞进来 |
| 返回 | `{"accepted": 8, "dropped": 2}` | 被去重/白名单丢掉的数量要能看到 |
| 失败策略 | 永远返回 200 | 埋点不能因为参数问题把前台弄出红叉；错误进日志 |

**去重**：同一 `visitor_id` + 同一 `event` + 同一 `path`，**5 秒内只记一条**。
用 `SELECT ... WHERE visitor_id=? AND event=? AND path=? AND created_at > now()-5s LIMIT 1` 判断，
不上 Redis（承接前面结论：数据量小，不值得多一个组件）。代价是每次批量多一次轻量查询。

**为什么用 `sendBeacon`**：用户点完链接立刻跳走，普通 `fetch` 会被浏览器中断。
前端在 `visibilitychange` / `pagehide` 时用 `navigator.sendBeacon` 补发队列。

### 5.2 查询：`GET /admin/track/*`（管理员）

住 `backend/app/router/admin/track.py`，全部 `Depends(require_admin)`。

| 接口 | 参数 | 返回 |
| --- | --- | --- |
| `/admin/track/overview` | `days=7` | 4 张卡 + 近 N 日趋势 + 漏斗 + 热门页面 + 热门商品（**一个接口拿全**，对齐 `/admin/dashboard` 的做法） |
| `/admin/track/events` | `event`、`path`、`start`、`end`、`page`、`limit` | 分页明细 |

`overview` 的返回结构：

```json
{
  "cards": { "pv_today": 7, "uv_today": 3, "events_today": 13, "pv_total": 7 },
  "trend": [ { "date": "2026-10-17", "pv": 0, "uv": 0 } ],
  "funnel": [
    { "key": "goods_view",   "label": "浏览商品", "count": 1, "rate": 1.0 },
    { "key": "add_to_cart",  "label": "加购",     "count": 1, "rate": 1.0 },
    { "key": "order_create", "label": "下单",     "count": 1, "rate": 1.0 },
    { "key": "pay_success",  "label": "支付",     "count": 1, "rate": 1.0 }
  ],
  "top_pages": [ { "path": "/", "pv": 6 } ],
  "top_goods": [ { "goods_id": 12, "name": "云朵纯棉圆领T恤", "pv": 1 } ]
}
```

> **趋势要补零**：SQL 分组只返回有数据的那几天，直接丢给图表会出现"柱子挤在一起"（`dashboard_service` 里已经踩过这个坑，这里复用同一套补零写法）。

新建两个文件，**不改 main.py**：

- `backend/app/service/track_service.py` —— 上报清洗 + 聚合口径（不 import fastapi）
- `backend/app/schemas/track.py` —— 请求/响应模型
- `backend/app/router/comment/track.py` / `admin/track.py`
- `backend/app/models/track.py`
- `backend/app/router/comment/__init__.py`、`admin/__init__.py` 各加一行注册

---

## 6. 前台接入

### 6.1 SDK：`frontend_web/src/track/index.js`

对外只暴露两个函数，页面不用关心队列和重试：

```js
import { track, trackPageView } from "../track";

track("add_to_cart", { goods_id: 12, sku_id: 34, qty: 2 });
trackPageView();   // 由 App.jsx 统一调用，页面不用管
```

内部要点：

| 要点 | 做法 |
| --- | --- |
| `visitor_id` | `localStorage["yd_visitor_id"]`，首次生成 `crypto.randomUUID()`；**清缓存会变成新访客，这是可接受的** |
| 缓冲 | 数组队列，满 10 条或 5 秒 flush 一次 |
| 离场补发 | `pagehide` / `visibilitychange` → `navigator.sendBeacon` |
| 失败 | 静默丢弃 + `console.warn`，**绝不弹窗** |
| 开发环境 | `import.meta.env.DEV` 时同步打印 `[track] event props`，方便本地核对 |
| 禁止行为 | 不读页面 DOM、不抓用户输入框内容（隐私红线） |

### 6.2 接入点（改 7 个文件，每个加 1~3 行）

| 文件 | 加什么 |
| --- | --- |
| `App.jsx` | 一个 `useEffect` 监听 `useLocation().pathname` → `trackPageView()` |
| `pages/ShopList.jsx` | 有关键词时 `track("search", { keyword })`（防抖，只在查询参数变化时打） |
| `pages/GoodsDetail.jsx` | 挂载后 `track("goods_view", { goods_id })`；加购成功的 `message.success` 旁边加 `track("add_to_cart", {...})`；收藏回调里 `track("favorite", {...})` |
| `pages/Cart.jsx` | 「去结算」点击 → `track("checkout_start", { items, amount })` |
| `pages/Checkout.jsx` | 下单成功 → `track("order_create", { order_no, amount })` |
| `pages/Pay.jsx` | 支付成功 → `track("pay_success", { order_no, method })` |
| `pages/Login.jsx` | 登录成功 → `track("login", { role })` |
| `components/HeroCarousel.jsx` | 点击图 → `track("banner_click", { banner_id })` |

**不埋 AiGuide / 客服浮窗的行为**（第一版），但它们产生的 `page_view` 会自动记到 —— 因为 `App.jsx` 是全局的。

---

## 7. 后台页面

新页 `frontend_admin/src/pages/Track.jsx` + `track.css`，路由 `/track`，菜单名「行为分析」，位置**紧跟「经营分析」之后**（先看结果，再看过程）。

布局完全对齐参考图，但样式用现有的 `analysis.css` 变量体系（`--card-shadow` 那一套），不引入新风格：

```
┌ 指标卡 × 4 ─────────────────────────────────┐
│ 今日 PV │ 今日 UV │ 今日事件 │ 累计 PV        │
├──────────────────────┬─────────────────────┤
│ 近 7 日浏览量（柱状）  │ 转化漏斗（横条）      │
├──────────────────────┼─────────────────────┤
│ 热门页面（表格）       │ 热门商品（表格）      │
├──────────────────────────────────────────────┤
│ 事件明细：筛选（事件/路径/日期范围）+ 分页表格  │
└──────────────────────────────────────────────┘
```

| 区块 | 实现要点 |
| --- | --- |
| 指标卡 | 复用 `Dashboard.jsx` 的卡片刻度（数字滚动用同一套 `CountUp` 思路） |
| 柱状图 | **手写 SVG/div 柱**，和 `Dashboard` 一致，不引入 echarts |
| 漏斗 | 横条 + 百分比，`rate = count / 第一级 count`；某一级为 0 时显示 `—` 而不是 `NaN` |
| 明细表 | `antd Table` + 事件类型 `Tag`（不同事件不同颜色，对齐截图里的彩色小标签）+ 本地时间换算 |
| 空态 | 无数据时用 `Empty`，不要画空坐标轴 |

新增代码：`frontend_admin/src/pages/Track.jsx`、`track.css`、`api/index.js` 加 `AdminTrackApi`、
`App.jsx` 加路由、`layout/AdminLayout.jsx` 的 `NAV` 加一项。

---

## 8. 统计口径（最容易出错的部分，先定死）

| 指标 | 定义 | SQL 要点 |
| --- | --- | --- |
| 今日 PV | 今天 `page_view` 的事件数 | `event='page_view' AND created_at >= 今天 00:00` |
| 今日 UV | 今天 `page_view` 的**去重 visitor_id 数** | `COUNT(DISTINCT visitor_id)` |
| 今日事件 | 今天全部事件条数（含 PV） | 不加 event 过滤 |
| 累计 PV | 历史全部 `page_view` 条数 | 无时间条件 |
| 漏斗 | 时间窗内 4 级，**按 visitor_id 去重** | `COUNT(DISTINCT visitor_id) WHERE event=?` |
| 热门页面 | `page_view` 按 `path` 分组计数 | 取 Top 10 |
| 热门商品 | `goods_view` 按 `goods_id` 分组计数 | join `goods` 取名称，商品已删除的显示 `#id` |

### 三个必须写进代码注释的判断

1. **"一天"的边界用半开区间** `>= 今天00:00 AND < 明天00:00`，不要 `date(created_at) = today`
   —— 后者用不上索引（`dashboard_service` 里已有这条约定）。
2. **漏斗和订单表不是一回事。** 事件流漏斗统计"做过这个动作的访客"；
   `orders` 表是"当前状态快照"。两者数字会有差异，这是正常的，**不要为了对齐硬改**。
   埋点漏斗的好处正是不倒挂 —— 之前用 `cart` 表做漏斗时，下单成功会删掉购物车行，导致"加购 < 下单"。
3. **时区**：库里存 UTC，接口返回带时区的 ISO 串，前端统一 `toLocaleString("zh-CN")`。
   顺手把 `frontend_admin/src/utils/format.js` 的 `fmtTime` 改成会换算（**独立小改动，可单独确认**）。

---

## 9. 非功能

| 项 | 结论 |
| --- | --- |
| 性能 | 单条上报 < 5ms；`overview` 在 88 万行上靠 `(event, created_at)` 索引，预计 < 50ms |
| 防刷 | 5 秒去重 + 单批 20 条 + props 2KB；不做 IP 黑名单（单人后台，过度设计） |
| 隐私 | 不采输入框内容、不采设备指纹、不采精确地理位置；只记 path 和业务 id |
| 存储 | 只增不改；提供 `backend/scripts/purge_track.py --before YYYY-MM-DD` 手动清理脚本 |
| 可用性 | 上报失败不影响主流程（永远 200 + 静默） |
| 回归 | `backend/tests/test_api.py` 追加约 20 项，现有 503 项必须保持全绿 |

---

## 10. 实施顺序（每阶段可独立验收）

| 阶段 | 内容 | 验收 |
| --- | --- | --- |
| **P1 后端地基** | 模型 + 建表脚本 + 上报接口 + 去重 | `curl` 上报 5 条，表里 5 行；重复上报只留 1 行；`pytest` 全绿 |
| **P2 前台埋点** | SDK + 8 个接入点 | 手动逛一圈（首页→列表→详情→加购→结算→下单→支付），DB 里出现完整事件链 |
| **P3 后台接口** | `overview` + `events` | 每个数字都能用 SQL 复算一遍，结果一致 |
| **P4 后台页面** | `Track.jsx` + 菜单 + 路由 | 4 卡、趋势、漏斗、热门、明细全部有数据；0 数据时不报错 |

P1 完成后就能开始攒数据 —— 越早开始，P4 做出来时越有东西可看。

---

## 11. 验收清单（已全部实测通过，2026-10-23）

- [x] 未登录上报成功，`user_id` 为 null
- [x] 带 token 上报，`user_id` 正确落库
- [x] 前端伪造 `user_id` 被忽略（schema 收下但不用，见 15.3 偏离 ②）
- [x] 非白名单事件被丢弃，`dropped` 计数 +1
- [x] 21 条批量被拒绝（400）
- [x] 5 秒内同一 visitor 同 event 同 path 只落 1 行（批量内相邻重复也去重，见 15.3 偏离 ③）
- [x] 普通用户调 `/admin/track/overview` 返回 403
- [x] 漏斗四级单调不增（演示数据实测 4→3→2→1）
- [x] 趋势数组长度 = `days`，没数据的那天是 0 而不是缺失
- [x] 无头 Chrome 真实访问前台，`page_view /home` 落库、visitor UUID 自动生成（端到端）
- [x] 明细表按时间倒序，分页正确
- [x] 回归 **521 项全绿**（原 503 + 埋点 18）

---

## 12. 三个岔路（已定稿，按默认执行）

| # | 岔路 | 结论 | 影响 |
| --- | --- | --- | --- |
| 1 | UV 口径 | **按设备**（visitor_id，含游客）；`cards.uv_user_today` 额外返回登录用户 UV | 设备口径能看到"游客来了没买"，更贴近转化分析 |
| 2 | 漏斗第一级 | **浏览商品** | 用首页 PV 当分母会把刷首页的人也算进来，转化率虚低 |
| 3 | 数据保留 | **先不删**，提供 `backend/scripts/purge_track.py` 手动清理 | 88 万行/年，留着还能做同比 |

---

## 13. 文件清单

### 新增（10 个）

```
backend/app/models/track.py                     事件表模型
backend/app/schemas/track.py                    请求/响应模型
backend/app/service/track_service.py            上报清洗 + 聚合口径
backend/app/router/comment/track.py             POST /track
backend/app/router/admin/track.py               GET /admin/track/*
backend/scripts/migrate_track.py                幂等建表
backend/scripts/purge_track.py                  按日期清理（手动跑）
backend/tests/test_track.py                     离线口径测试
frontend_web/src/track/index.js                 埋点 SDK
frontend_admin/src/pages/Track.jsx              行为分析页
frontend_admin/src/pages/track.css              页面样式
```

### 修改（7 个）

```
backend/app/router/comment/__init__.py       +1 行注册
backend/app/router/admin/__init__.py         +1 行注册
frontend_web/src/App.jsx                     +page_view 监听
frontend_web/src/pages/GoodsDetail.jsx       +goods_view / add_to_cart / favorite
frontend_web/src/pages/{ShopList,Cart,Checkout,Pay,Login}.jsx   +1 行各
frontend_web/src/components/HeroCarousel.jsx +banner_click
frontend_admin/src/App.jsx                   +路由
frontend_admin/src/layout/AdminLayout.jsx    +菜单项
frontend_admin/src/api/index.js              +AdminTrackApi
```

**不动**：`main.py`、`order_service.py`、`cart_service.py`、任何现有表结构、`analysis_*` 系列。

---

## 14. 风险

| 风险 | 应对 |
| --- | --- |
| `sendBeacon` 在部分浏览器被拦 | 保留 `fetch(keepalive:true)` 兜底 |
| 去重查询拖慢上报 | 只查 5 秒窗口，走 `(visitor_id, created_at)` 索引；超过 20ms 就改成批量一次性查 |
| 前台埋点写错导致主流程报错 | SDK 内部全部 `try/catch`，页面调用不 await、不接收返回值 |
| 页面数字与预期不符 | 先用 SQL 手算一遍再对页面 —— 这段此前在经营分析上踩过（漏斗倒挂、支付段口径），照旧流程走 |
| 数据量超预期 | 超过 1000 万行时按月分区，`created_at` 已经是范围查询主键，迁移成本低 |

---

## 15. 实施记录（2026-10-23）

四个阶段（P1 后端 → P2 前台埋点 → P3 后台接口 → P4 后台页面）一次做完，回归 **521 项全绿**。

### 15.1 落地文件

| 层 | 文件 |
| --- | --- |
| 模型/建表 | `app/models/track.py`、`scripts/migrate_track.py`（幂等；启动时 create_all 也会建） |
| 上报 | `app/schemas/track.py`、`app/service/track_service.py`、`app/router/comment/track.py` |
| 查询 | `app/router/admin/track.py`（`/admin/track/overview` + `/events`） |
| 清理 | `scripts/purge_track.py --before YYYY-MM-DD [--dry-run]` |
| 前台 SDK | `frontend_web/src/track/index.js`（`track()` / `trackPageView()`） |
| 前台接入 | App.jsx（全局 page_view）、ShopList（search）、GoodsDetail（goods_view / add_to_cart / favorite）、Cart（checkout_start）、Checkout（order_create）、Pay（pay_success，仅余额）、Login（login）、HeroCarousel（banner_click）、MemberFavorites（favorite remove） |
| 后台页面 | `frontend_admin/src/pages/Track.jsx` + `track.css`、api `AdminTrackApi`、路由 `/track`、菜单「行为分析」 |
| 回归 | `tests/test_api.py` +18 项（521 全绿） |

### 15.2 验证方式

- service 层直连冒烟：白名单丢弃、批量内去重、漏斗单调、400 分支，全过；
- curl 过协议：免登录/带 token/伪造身份/21 条 400/403/明细分页，全过；
- 无头 Chrome 两轮：① 访问线上前台 `/#/home`，`page_view` 真实落库（visitor UUID 自动生成）；② 后台 `/admin/#/track` 截图，四卡 / 柱状图 / 漏斗（4→3→2→1）/ 热门榜 / 明细全部渲染；
- 演示数据：4 个访客走漏斗不同深度（19 条），复现脚本 `.tmp/track_shot.py`。

### 15.3 与方案的有意偏离（4 处，均为实施中发现的问题）

1. **离场补发以 `fetch(keepalive:true)` 为主、sendBeacon 兜底**（原方案相反）。
   sendBeacon 带不了 Authorization 头，keepalive 可以 —— 登录用户离场前最后几个事件不至于丢身份。
2. **伪造 `user_id` 不做 422 拒绝**：schema 收下该字段但服务端无视。
   StrictModel 默认禁止额外字段会 422 掉整批上报，违背"埋点不弄出红叉"的约定。
3. **去重前显式 `db.flush()`**：`SessionLocal` 是 `autoflush=False`，
   批量内相邻的重复事件在查重时看不到同批刚 add 的行，实测 8 条放行 7 条；
   flush 后才是 6/2。这是方案没预见、冒烟测出来的真 bug。
4. **dev 代理加 `/track`**：`frontend_web/vite.config.js` 的 API_PREFIXES 补了一项，
   否则 vite dev 下上报打到页面自己的 404（生产同源不受影响）。

另有一个纯前端 bug 当场修掉：行为分析页柱状图外层类名误写成 `tk-chart`，
而 `.chart-grid/.chart-y/.chart-cols` 全是锚定 dashboard.css 的 `.chart`（relative + 定高）定位的，
换了类名整张图几何散架。修正为 `className="chart tk-chart"`。

### 15.4 上线后第一件事

打开前台随便逛一圈，回 `/admin/#/track` 看数字动没动 —— 动了就开始攒数据；
从这天起的每一次改版、每一次运营动作，都有前后对比的依据了。
