# 云东AI购 · 运营看板 + 用户 + 轮播图 + 商品分类 + 商品（SPU/SKU） + 订单 + 省市区 + 商城首页

FastAPI + PostgreSQL + 七牛云 Kodo，含运营看板（GMV / 订单 / 趋势 / 待办）、用户增删改查、
JWT 登录注册、轮播图管理（定时上下线）、两级商品分类（筛选属性）、商品发布与 SKU 规格管理、
订单（主从两表 + 状态机 + 商品快照）、省市区三级行政区划、管理员后台与个人中心。

前端是**两个独立的 React 工程**（Vite + React 18 + Ant Design 5），后端正的是它们的 `dist/`：

| 工程 | 挂载 | 说明 |
| --- | --- | --- |
| `frontend_admin/` | `/admin/` | 运营后台，10 个页面（看板 / 用户 / 轮播图 / 分类 / 商品 / 订单 / 省市区 / 坐席工作台 / 知识库 / 经营分析） |
| `frontend_web/` | `/` | 前台商城，本轮只到骨架：登录 / 注册 / 首页 / 个人中心（商品列表与下单下一轮） |

## AI 文字导购

导购入口为 `/#/ai-guide`。使用 LangChain `create_agent` + 通义 `qwen-plus` 单智能体，支持真实商品检索、规格选择、加购和结算草稿；本期不包含语音。后端接口在 `app/router/`，业务和工具在 `app/service/`，请求及状态结构在 `app/schemas/`，配置和提示词在 `app/utils/`。

本机已在 `backend/.venv-ai` 中验证依赖。新环境先安装原商城后端依赖，再安装 AI 版本清单；该清单锁定 AI 直接依赖和关键运行时版本，不包含原商城的完整依赖：

```bash
# 以下命令从项目根目录执行；本机已有 .venv-ai 可跳过环境创建和安装
/opt/miniconda3/envs/AI_study/bin/python -m venv --system-site-packages backend/.venv-ai
backend/.venv-ai/bin/python -m pip install -r backend/requirements-ai.lock
```

参考 `backend/.env.ai.example`，在 `backend/.env` 中**合并** AI 配置，不要覆盖原数据库等配置。填写 `DASHSCOPE_API_KEY`，开启时设置 `AI_GUIDE_ENABLED=1`；密钥只保留在后端。默认百炼地址为中国内地兼容接口，其他地域需调整 `DASHSCOPE_BASE_URL`。关闭开关后商城照常运行，AI 入口隐藏，直接访问导购页会显示未开启。

首次接入或升级 AI 存储时，先停止旧后端，再显式迁移，最后重新启动。目标数据库来自原商城配置，脚本可重复运行：

```bash
backend/.venv-ai/bin/python backend/scripts/migrate_ai_guide.py
```

AI 的 7 张表统一放在独立的 `ai_guide` schema：`ai_guide_sessions`、`ai_checkout_previews`、`ai_guide_operations`、`checkpoints`、`checkpoint_blobs`、`checkpoint_writes`、`checkpoint_migrations`。商城商品、用户、订单等表仍在原 `public` schema。数据库客户端刷新后，展开 Schemas → `ai_guide` 即可查看 AI 表。

升级时脚本用 `ALTER TABLE ... SET SCHEMA` 移动既有 `public` AI 原表，保留数据、索引、序列和外键，并逐表核验原表身份和行数；发现两处同名表会停止，避免覆盖。空库则首次初始化。后端启动和聊天请求均不会自动创建 AI 表。生产环境应先按原有流程备份并确认数据库连接和 schema 权限。可用 `AI_GUIDE_CHECKPOINT_URL` 将 checkpoint 单独放入另一个 PostgreSQL 数据库，格式为 `postgresql://...`；其 checkpoint 表也使用 `ai_guide` schema。

构建前台并启动（所有命令从根目录执行）：

```bash
npm --prefix frontend_web run build
backend/.venv-ai/bin/python backend/scripts/dev_server.py
```

浏览器打开 `http://127.0.0.1:8000`，首页右侧会显示「AI购智能体」，也可直接访问 `http://127.0.0.1:8000/#/ai-guide`。本机 `backend/.env` 已持久设置 `AI_GUIDE_ENABLED=1`；修改 `.env` 后需重启后端并刷新页面。请使用上述 `.venv-ai` 环境，原 Python 环境可能缺少 AI 依赖。

`YD_SHOP_PORT` 未配置时默认 8000；需要并行验收时，可在启动命令前加 `YD_SHOP_PORT=8011`。前台 Vite 开发代理默认仍指向 8000。部署时将 `AI_GUIDE_ALLOWED_ORIGINS` 配成真实站点 origin，多个使用逗号分隔。

验收测试仅执行新增 AI 用例。以下入口显式创建随机 `ai_guide_test_<uuid>` 业务 schema 及对应的 `_ai` schema；迁移用例另建随机 `ai_guide_test_move_<uuid>` 空间。结束后仅删除这些测试空间，需要数据库账号具备建 schema 权限。不会写入正式 `public` 或 `ai_guide` 表：

```bash
backend/.venv-ai/bin/python backend/scripts/test_ai_guide.py --isolated-project-schema
# 可选：额外调用真实 qwen-plus，只验证无业务数据的工具调用，会产生模型调用费用
backend/.venv-ai/bin/python backend/scripts/test_ai_guide.py --isolated-project-schema --model-smoke
```

也可以通过 `AI_GUIDE_TEST_DATABASE_URL` 指定专用测试库，并设 `AI_GUIDE_TEST_ALLOW_SCHEMA=1`；未显式配置时数据库用例跳过，不会回落到默认业务库。不要将旧项目的全量回归脚本当作此处的测试入口。

行为边界：

- `prepare_checkout` 只准备确认卡，不创建订单、不扣库存、不扣款。用户切换地址会重新备单并使旧卡失效。
- 卡片唯一按钮为「确认下单并支付」。点击后重新校验现价、库存、地址和购物车，原子创建待付款订单并转到既有支付页，由用户自行完成付款。重复确认返回同一订单。
- 游客可以选品，个人操作引导登录；登录后绑定游客会话，不自动重放加购或结算。
- 知识库位于 `backend/data/knowledge/`，目前保持空库；没有审核过的知识时只使用真实商品详情。
- 右下角「客服」不再是占位：已接入 AI + 人工的在线客服，见下一节「AI 智能客服」。

## AI 智能客服

全站右下角「客服」打开浮层（挂在 `WebLayout` 上，所以每一页都有）。后端 `app/router/comment/cs.py`（前台）+ `app/router/admin/cs.py`（坐席台与知识库），规则在 `app/service/cs_service.py`，图在 `app/service/cs_agent_service.py`。

多智能体：一个 LangGraph 图，**路由 + 八个专职节点**。

```
route（qwen-plus 结构化输出，无工具循环）
  ├─ policy       政策问答     固定检索 Milvus + 单次 LLM
  ├─ order        订单查询     代码固定查订单 + 单次 LLM
  ├─ goods_faq    商品问答     ReAct：search_goods / goods_detail / search_faq
  ├─ account      账户服务     ReAct：my_profile / my_addresses / search_faq
  ├─ after_sales  售后服务     ReAct：my_orders / order_detail / search_faq
  ├─ clarify      意图澄清     单次 LLM（只负责追问）
  ├─ chitchat     闲聊         单次 LLM
  └─ human        转人工       模型只写工单摘要，转人工与建单由代码执行
```

为什么商品/账户/售后做成「会自己调工具」的智能体，政策和订单不做：
「想买双鞋」要先搜什么词、要不要看详情、看完要不要再搜，没法预编排；
而政策就是一个检索、订单就是一个查库，多给模型选择只会多几次往返。
`app/service/cs_tools.py` 里的工具用**闭包**把 `user_id` 焊死，签名里根本没有这个参数 ——
模型无法通过编一个 id 去查别人的订单，越权在类型层面就不成立。

只有 policy / goods_faq / account / after_sales 会检索话术；
`order`、`chitchat`、`clarify` 不查资料，没有资料时直接回「拿不准 + 建议转人工」，不让模型自由发挥。

**知识库（Milvus）**

- 话术文档：`backend/data/documents/*.md`（当前 8 篇 / 43 个片段），按 `##` 小节切分，超长按句再切、重叠 80 字，标题并进正文。
- 集合：`yd_cs_kb`，向量 1024 维（`text-embedding-v4`），索引 HNSW + COSINE。
- 低于 `CS_KB_MIN_SCORE`（默认 0.35）的片段直接丢弃 —— 硬塞给模型只会得到假引用。
- 文档改完不用重启，二选一生效：

```bash
# 命令行（从 backend 目录）
/opt/miniconda3/envs/AI_study/bin/python scripts/ingest_cs_kb.py            # 增量，id 幂等
/opt/miniconda3/envs/AI_study/bin/python scripts/ingest_cs_kb.py --rebuild  # 改了切分规则时重建
/opt/miniconda3/envs/AI_study/bin/python scripts/ingest_cs_kb.py --selftest # 11 个典型问题自查命中
```

后台 `/#/knowledge` 也能「增量入库 / 重建索引」，并带检索测试（分数低于阈值会标黄）。

**会话表（`cs` schema）**

`cs_sessions` + `cs_messages` + `cs_tickets`，与导购的 `ai_guide` schema 分开。转人工时由**代码**建工单，模型只提供摘要（写不出来就用规则拼一句），坐席台顶部显示。后端启动时自动建 schema 与表；也可以显式跑 `python scripts/migrate_cs.py`。消息用全局自增 id，前台按 `?after=<id>` 增量轮询（2s），页面隐藏时暂停。

**状态机与硬规则**

```
ai ──用户说「人工」/ 连续两轮未命中──▶ waiting ──坐席点「接入」──▶ human ──任一方结束──▶ closed
closed ──用户点「新咨询」──▶ 新建 ai 会话（已结束的会话不再复用）
```

- `waiting` / `human` 状态下 **AI 不再自动回复**，否则排队时抢答、坐席接入后还插嘴。
- 转人工只在营业时间（`CS_SERVICE_HOURS`，默认 9–21）提示「请稍候」，非营业时间换文案为留言排队。
- 坐席 = 管理员（本期只有 `admin` 一个账号，没有 agent 角色）。
- 模型或 Milvus 不可用时：用户消息照常落库，回固定话术并自动转人工，不给前端 500。

**配置**（`backend/.env`，都已有默认值）

```bash
CS_ENABLED=1
MILVUS_URI="http://127.0.0.1:19530"
CS_KB_COLLECTION="yd_cs_kb"
CS_KB_EMBED_MODEL="text-embedding-v4"
CS_KB_DIM="1024"
CS_KB_MIN_SCORE="0.35"
CS_SERVICE_HOURS="9-21"
CS_HOTLINE="400-000-8888"
```

Milvus 用本机 Docker 的 `milvus-standalone`（19530）。集合不存在时检索返回空、客服降级为「拿不准 + 转人工」，不会报错。

回归：`python -u tests/test_api.py`（当前 **503 项**，含客服 44 项、经营分析 20 项）。

## 经营分析中心（LangGraph Supervisor 多智能体）

后台 `/#/analysis`。和客服那张图的设计刚好相反：客服是**一次对话走一条分支**（主管由 LLM 分类），
这里是**一次请求走三条并行分支**（主管是规则，不花模型调用去决定派谁）。

```
supervisor（规则派发，重试时只派失败角色）
  ├─ analyst_sales   销售分析师  固定指标 + 单次 LLM
  ├─ analyst_funnel  漏斗分析师  固定指标 + 单次 LLM
  └─ analyst_goods   商品分析师  固定指标 + 单次 LLM
        ↓ 三路并行、同一 superstep 汇聚
      critic（规则） 查缺：三份齐不齐、有没有 error、关键字段空不空
        ├─ retry（规则）只重派失败角色，最多一次 → 回 supervisor
        └─ reporter     综合报告（单次 LLM，Markdown）
```

三个硬约束：

1. **模型不查库、不选工具**。`analysis_metrics.py` 三个固定查询（销售 / 漏斗 / 商品）在进图前一次查完，
   复用看板常量 `VALID_STATUS`、`LOW_STOCK_THRESHOLD`，同一份快照塞进 state —— 三个角色描述的一定是同一时刻的数据。
2. **并行靠"各写各的 key"**。三个 analyst 分别写 `sales` / `funnel` / `goods`，不存在覆盖；
   只有 `retry_count` 用 `Annotated[int, operator.add]` 累加。`_dispatch` 必须返回**列表**才会 fan-out。
3. **接口是异步的**。`POST` 只建任务返 `run_id`，报告靠轮询（一轮 3 次并行 + 1 次汇总，实测 20~45 秒）。
   状态落库不落内存 —— POST 和 GET 可能落在不同 worker。

**口径与限制**（写死在 `analysis_metrics.py`，报告页脚也会注明）

- 成交只算 `pending_ship / pending_receive / completed`；退款、取消不是业绩。
- 漏斗从**下单**开始：下单 → 支付 → 成交 → 完成，四段同一个 cohort。
  加购（`cart`）在下单时会被删行，用户少时它比下单人数还少，**不能**当漏斗第一段，只作意向指标。
- 没有埋点表，所以没有 PV/UV，不画"浏览 → 加购 → 下单"。这是数据事实，不是没做。

**接口**（全部 `require_admin`）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/admin/analysis/runs` | `{days? / start?, end?, note?, engine?}` → 201 `{id, status:"queued"}` |
| GET | `/admin/analysis/runs` | 历史列表（不含报告正文） |
| GET | `/admin/analysis/runs/latest` | 最近一次成功，页面首次进入回填 |
| GET | `/admin/analysis/runs/{id}` | 进度事件 + 三份角色结论 + 报告 + 指标快照 |

`engine`：`auto`（默认，调模型）或 `rule`（不调模型，用指标拼结论）。规则模式既给运营省额度，
也让回归测试不连外网 —— 页面上就是「快速模式」那个开关。

**存储**：`biz_analysis_runs`（public schema，20 列），`python scripts/migrate_analysis.py` 幂等建表。
指标快照 `metrics_json` 与报告一起落库，三个月后回看仍是当时那份数 —— 订单表早变了，
重新查算不出同样的报告。

**前端**：`frontend_admin/src/pages/Analysis.jsx`。角色卡状态由 `events` 驱动（谁在跑、谁失败），
报告用一个 60 行的白名单 Markdown 渲染（二级标题 / 表格 / 列表 / 引用），没引 marked 之类的依赖。

回归：`python tests/test_analysis_graph.py`（图的 15 项：并行、重试只派失败角色、只重试一次、缺项写明）。

## 快速开始

```bash
# 1) 先构建两个前端（后端只认 dist，改完 src 不 build 是不生效的）
cd frontend_admin && npm install && npm run build
cd ../frontend_web && npm install && npm run build

# 2) 再起后端
cd ../backend
/opt/miniconda3/envs/AI_study/bin/python main.py     # 或 uvicorn main:app --reload
```

浏览器打开 **http://127.0.0.1:8000**

> 本机沙箱里临时目录被拦，`python main.py` 会因 qiniu SDK 导入失败起不来，
> 这种环境用 `python scripts/dev_server.py`（内部把 `tempfile.tempdir` 定死到 `.tmp/`）。

开发模式（改代码即时热更新，不用 build）：

```bash
cd frontend_admin && npm run dev     # http://127.0.0.1:5173  → 后台
cd frontend_web   && npm run dev     # http://127.0.0.1:5174  → 前台
```

两个 dev server 都把 `/auth`、`/admin`、`/goods` 等接口前缀 proxy 到 `127.0.0.1:8000`。

### 数据库（本机 PostgreSQL）

后端连的是**本机库**，不是云端：`backend/.env` 里 `DB_HOST=localhost DB_PORT=5432
DB_USER=postgres DB_PASSWORD=postgres DB_NAME=yd_ai_shop`。

```bash
docker start pg-local            # postgres:17-alpine，5432 已映射到宿主，restart=unless-stopped
docker exec pg-local psql -U postgres -d yd_ai_shop -c '\dt'   # 看表
```

> `DB_HOST` 必须写 `localhost`（解析到 IPv6 回环 `::1`）。写成 `127.0.0.1` 会被
> IntelliJ 的数据库/端口转发抢走——它绑在 `127.0.0.1:5432` 上，比 Docker 的
> `0.0.0.0:5432` 更具体，表现是 `server closed the connection unexpectedly`。
> 想用 127.0.0.1 就先在 IDEA 里断开那个数据源。

| 地址 | 说明 |
| --- | --- |
| `/` | 前台 · **商城首页**（游客可看，轮播图 + 分类导航 + 商品推荐） |
| `/#/login`、`/#/register` | 前台 · 登录 / 注册 |
| `/#/goods/:id` | 前台 · 商品详情（选规格 / 加购 / 收藏 / 立即购买） |
| `/#/cart` | 前台 · 购物车（需登录；全选、改数量、删除、去结算） |
| `/#/checkout` | 前台 · 确认订单（选收货地址 + 商品清单 + 备注 + 金额） |
| `/#/pay/:orderNo` | 前台 · 订单支付（余额支付，余额不足就地充值） |
| `/#/member` | 前台 · **会员中心**（余额 / 待付款 / 待收货 / 收藏 + 待办 + 最近订单） |
| `/#/member/orders` | 前台 · 我的订单（六种状态页签，页签在 URL 上，可直接分享） |
| `/#/member/favorites` | 前台 · 我的收藏 |
| `/#/member/address` | 前台 · 收货地址（三级联动 + 默认地址） |
| `/#/member/profile` | 前台 · 账户安全（头像 / 昵称 / 手机号 / 改密码） |
| `/#/me` | 前台 · 个人中心（旧页，保留） |
| `/admin/` | 后台 · **看板**（5 个指标 + 近 N 日销售额 + 待办 + 最近订单 + 热销） |
| `/admin/#/users` | 后台 · 用户管理（列表 + 冻结 + 头像） |
| `/admin/#/banners` | 后台 · 轮播图管理（列表 + 实时预览 + 上下移） |
| `/admin/#/categories` | 后台 · 分类管理（两级树 + 筛选属性 + 图片） |
| `/admin/#/goods` | 后台 · 商品管理（发布 + SKU 规格 + 上下架开关） |
| `/admin/#/orders` | 后台 · 订单管理（列表 + 详情抽屉 + 建单 + 发货/退款/取消） |
| `/admin/#/regions` | 后台 · 省市区管理（三级树 + 折叠 + 加下级 + 区划代码） |
| `/docs` | Swagger 接口文档 |

`/admin`、`/admin.html` 都会 307 跳到 `/admin/`，少写斜杠或旧书签都不会 404。

**地址里那个 `#` 是刻意的（HashRouter）**：`/admin/users`、`/goods/12`、`/regions/tree`
这些既是接口路径又是页面路径，用浏览器路由时一刷新就被 FastAPI 的接口吃掉（返回 JSON 而不是页面）。
hash 路由下浏览器只请求 `/` 和 `/admin/`，页面路由全在 `#` 后面，永远撞不上。

首次启动会自动建表，并在库里没有任何管理员时创建初始账号：

| 账号 | 密码 | 角色 |
| --- | --- | --- |
| `admin` | `admin123` | 管理员 |
| `test_user_01` | `pass123456` | 普通用户（演示用） |

## 目录结构

```
yd_ai_shop/
├── data/                          各种数据库存放文件（空，Postgres 在远程，暂不落本地）
├── learning/                      学习目录 ✅
│   ├── 04_接口最初形态.py           FastAPI 最简接口
│   ├── 05_获取过滤参数.py.py        Path / Query / Body 参数校验
│   ├── 操作数据库.py                书籍 CRUD
│   ├── database.py                 SQLAlchemy 数据库连接
│   ├── models.py                   ORM 模型（Book）
│   ├── 七牛云对象存储Kodo.py        七牛上传示例
│   └── 关系型数据库Postgres_*.py    建表 / 增加 / 查询
├── assets/                         原生 HTML 版的共用样式（React 化后没人引用，挂在 /legacy-assets）
├── frontend_admin/                 ★ 运营后台（Vite + React + antd）→ 挂载到 /admin
│   ├── vite.config.js              base=/admin/、dev proxy、端口 5173
│   ├── dist/                       构建产物，后端真正挂的就是它
│   └── src/
│       ├── main.jsx                ConfigProvider(zhCN) → AntApp → HashRouter → AuthProvider
│       ├── theme.js                antd token 对齐原生配色（主色 #ff6b35、控件高 34）
│       ├── App.jsx                 路由表 + RequireAdmin 守卫
│       ├── api/{client,index}.js   axios 封装（token / 401 / 错误文案）+ 全部接口
│       ├── auth/AuthContext.jsx    登录态，启动时用 /auth/me 校准
│       ├── layout/AdminLayout.jsx  横向导航 + 用户下拉 + 退出二次确认
│       ├── components/RollNumber.jsx  看板里程表数字滚动
│       ├── utils/format.js         金额 / 时间 / 订单状态映射
│       └── pages/                  Login / Dashboard / Users / Banners / Categories / Goods / Orders / Regions
├── frontend_web/                   ★ 前台商城（Vite + React + antd）→ 挂载到 /
│   ├── vite.config.js              base=/、dev proxy、端口 5174
│   ├── dist/                       构建产物
│   └── src/
│       ├── App.jsx                 路由表 + RequireLogin / RequireMember 守卫
│       ├── theme.js                antd token（主色 #d9352f）
│       ├── api/{client,index}.js   AuthApi / MeApi / ShopApi / CartApi / AddressApi / FavoriteApi / OrderApi / MemberApi
│       ├── layout/WebLayout.jsx    顶栏（搜索 / 分类导航 / 购物车角标）+ 用户下拉 + 页脚
│       ├── components/
│       │   ├── GoodsCard.jsx       商品卡（首页 / 列表 / 收藏共用）
│       │   └── HeroCarousel.jsx    首页轮播，堆叠 + opacity（不用 antd Carousel，见下）
│       ├── styles/global.css       品牌色变量、按钮、卡片、分页、徽标等公共样式
│       └── pages/
│           ├── Login / Register / Me / ComingSoon
│           ├── Home / ShopList / GoodsDetail      首页、分类列表、商品详情（含收藏按钮）
│           ├── Cart / Checkout / Pay              购物车、确认订单、订单支付
│           └── member/                            会员中心（左侧菜单 + 5 个子页）
│               ├── MemberLayout / MemberHome      骨架、个人中心（四个数 + 待办 + 最近订单）
│               ├── MemberOrders                   我的订单（状态页签走 URL，详情抽屉）
│               ├── MemberFavorites                我的收藏
│               ├── MemberAddress                  收货地址（Cascader 三级 + 默认地址）
│               ├── MemberProfile                  账户安全（头像 / 昵称 / 手机号 / 改密码）
│               └── order-status.js                状态中文名 / 配色 / 页签顺序（前后台各一份）
├── .backup/                        改动前的快照，可回滚（旧 HTML 在 legacy_html_20261021/）
└── backend/                        接口目录 ✅
    ├── .env                        环境变量：DB / 七牛 / JWT
    ├── .gitignore                  忽略 .env
    ├── main.py                     入口：加载配置、建表、建管理员、挂路由与两个 dist、业务异常翻译
    ├── scripts/dev_server.py       沙箱环境专用启动脚本（定死 tempfile 目录）
    ├── app/
    │   ├── deps.py                 get_current_user / require_admin 依赖
    │   ├── db/postgres.py          连接池 + get_db + Base
    │   ├── models/users.py         User 模型
    │   ├── models/banners.py       Banner 模型（含 is_live 计算属性）
    │   ├── models/categories.py  Category 模型（自关联两级树 + JSONB 筛选属性）
    │   ├── models/goods.py       Goods（SPU）+ GoodsSku 模型（含 min_price / total_sales 派生属性）
    │   ├── models/cart.py        Cart 模型（(user_id, sku_id) 唯一）
    │   ├── models/address.py     Address 模型（部分唯一索引保证"一人一默认"）
    │   ├── models/favorite.py    Favorite 模型（(user_id, goods_id) 唯一）
    │   ├── models/orders.py      Order（主表）+ OrderItem（明细快照）模型
    │   ├── models/regions.py     Region 模型（自关联三级树 + 区划代码）
    │   ├── schemas/users.py      用户请求/响应模型
    │   ├── schemas/dashboard.py  看板响应模型（TodayMetric / TrendPoint / TodoItem / DashboardOut）
    │   ├── schemas/banners.py    轮播图请求/响应模型
    │   ├── schemas/categories.py 分类请求/响应模型（含递归 CategoryNode）
    │   ├── schemas/goods.py      商品请求/响应模型（SkuIn / GoodsDetail / GoodsPage）
    │   ├── schemas/cart.py       购物车（CartAddIn / CartLine / CartOut）
    │   ├── schemas/address.py    收货地址（AddressCreate / AddressUpdate / AddressOut）
    │   ├── schemas/favorite.py   收藏（FavoriteItemOut / FavoriteToggleOut）
    │   ├── schemas/orders.py     订单（OrderCreate / CheckoutIn / PayIn / OrderDetail / PayResult）
    │   ├── schemas/regions.py    区划请求/响应模型（含递归 RegionNode）
    │   ├── router/               ★ 只回答「这个 URL 干什么」，**目录即权限**
    │   │   ├── admin/            管理端：进这个目录的，每个接口都过 require_admin
    │   │   │   ├── dashboard.py      /admin/dashboard     看板（一个读接口拿全）
    │   │   │   ├── users.py          /admin/users/*       用户增删改查 + 冻结
    │   │   │   ├── banners.py        /admin/banners/*     轮播图增删改查 + 上下移
    │   │   │   ├── categories.py     /admin/categories/*  分类增删改查
    │   │   │   ├── goods.py          /admin/goods/*       发布 / 上下架 / 改 / 删
    │   │   │   ├── orders.py         /admin/orders/*      含发货/收货/退款/取消四个动词接口
    │   │   │   ├── regions.py        /admin/regions/*     省市区增删改查
    │   │   │   └── upload.py         /upload/banner|category|goods  ← 前缀例外，见下
    │   │   ├── comment/          通用：免登录，或要登录但不分角色
    │   │   │   ├── auth.py            /auth/register|login|me
    │   │   │   ├── banners.py         GET /banners
    │   │   │   ├── categories.py      GET /categories/tree
    │   │   │   ├── goods.py           GET /goods、GET /goods/{id}
    │   │   │   ├── regions.py         GET /regions/tree
    │   │   │   ├── upload.py          POST /upload/avatar
    │   │   │   └── books.py           图书示例（学习用，不是商城业务）
    │   │   └── *.py              普通用户：直接放在 router/ 下，路径里没有别人的 id
    │   │       ├── users.py          /users/me*        资料 / 会员汇总 / 充值 / 改密码
    │   │       ├── cart.py           /cart/*           购物车
    │   │       ├── address.py        /address/*        收货地址
    │   │       ├── favorites.py      /favorites/*      我的收藏
    │   │       └── orders.py         /orders/*         结算下单 / 我的订单 / 支付 / 取消 / 收货
    │   ├── service/              ★ 只回答「这件事按什么规则做成」
    │   │   ├── exceptions.py     业务异常（状态码挂在类上，不 import fastapi）
    │   │   ├── dashboard_service.py 看板口径（成交状态 / 今日边界 / 补零 / 用户数只算普通用户）
    │   │   ├── user_service.py   唯一性/默认值/权限矩阵/管理员自保/最后管理员保护
    │   │   ├── auth_service.py   凭证校验、冻结判断、签发 token
    │   │   ├── member_service.py 会员中心汇总 / 充值 / 改密码
    │   │   ├── banner_service.py 地址白名单/展示位白名单/时间窗/排序追加与交换
    │   │   ├── category_service.py 两级限制/同父重名/一级禁筛选/删除前查子级和商品
    │   │   ├── goods_service.py  只能挂二级/规格来自分类属性/spec_key 判重/SKU 全量对账
    │   │   ├── cart_service.py   加购四步判断/累加数量/失效标记/结算行挑选
    │   │   ├── address_service.py 区划三级校验/一人一默认/删默认后补位
    │   │   ├── favorite_service.py 幂等加删/失效保留不删
    │   │   ├── order_service.py  金额后端算/明细快照/状态机/库存扣减与回滚/余额支付
    │   │   ├── region_service.py 三级层级校验/直辖市的区挂省下/名称与代码唯一/有下级不能删
    │   │   └── upload_service.py 把七牛的三类失败翻译成业务异常
    │   └── utils/                  纯技术工具，不做业务判断
    │       ├── security.py         bcrypt 密码哈希 + JWT 签发校验
    │       └── qiniu_upload.py     七牛上传封装
    ├── data/
    │   ├── documents/              文档存储（空，预留）
    │   └── uploads/                上传图片（空，预留：头像走七牛，暂不落本地）
    ├── scripts/
    │   ├── prep_and_upload.py      素材去水印 + 统一尺寸 + 上传七牛，产出 urls.json
    │   ├── seed_regions.py         全国省市区 567 条
    │   ├── seed_shop.py            顾客 / 分类 / 轮播图 / 商品与 SKU / 订单 / 图书
    │   └── seed_dashboard_demo.py  只补近 7 天订单的轻量脚本（可 --reset 清除）
    └── tests/test_api.py           接口回归测试（437 项）
```

### 与原始规划的差异

| 位置 | 原始规划 | 现在 | 理由 |
| --- | --- | --- | --- |
| `frontend_admin/` `frontend_web/` | `admin/` `frontend/` 放静态 HTML | 两个 Vite + React 工程 | 页面多了以后原生 JS 的「一页一文件 + 手动拼 DOM」维护成本明显上来；React 化后状态和接口拆成可复用模块，代价是不能双击 HTML 就跑，必须先 `npm run build` |
| `app/service/` | 无此目录 | 已有 13 个文件 | 就是你定义的「规则层」，路由瘦身后的落点 |
| `app/deps.py` | 无此文件 | 已存在 | `get_current_user` 挂在 FastAPI `Depends` 生命周期上，属于 HTTP 适配层，不适合放进 `service/` |
| `tests/` | 无此目录 | 已存在 | 437 项回归，改路由或静态目录后靠它兜底 |

⚠️ **`data/` 和 `backend/data/` 同名但职责不同**，别混：

- 根 `data/` —— 数据库存放文件（sqlite 文件、dump、初始化 SQL），属于数据资产
- `backend/data/` —— 运行时上传落盘（`documents/` 文档、`uploads/` 图片），属于服务产物

目前两者都是空的：数据库在本机 PostgreSQL（Docker 容器 `pg-local`，`localhost:5432`），图片存七牛。
云端库已于 2026-10-22 停用，停用前的完整备份留在 `data/yd_ai_shop_cloud_20261022.dump`（pg_dump custom 格式）。
等要加「商品图本地兜底」或「导入导出」时才用得上，届时往 `backend/data/` 写要记得加进 `.gitignore`。

### 静态目录是怎么挂的

```python
for _router in ALL_ROUTERS:                               # ① 所有 API 路由先注册
    app.include_router(_router)                           #    （列表在 app/router/__init__.py）
app.mount("/legacy-assets", StaticFiles(...))             # ② 原生版遗留样式（没人引用）
app.mount("/admin", StaticFiles(..., html=True))          # ③ 后台：frontend_admin/dist
app.mount("/", StaticFiles(..., html=True))               # ④ 前台：frontend_web/dist，必须最后
```

**顺序不能乱**：Mount 是按注册顺序匹配的。`/admin` 如果排在 API 之前，
`/admin/users` 会被静态目录当成找不到的文件，返回 HTML 404 而不是 JSON。
测试里专门有一条 `GET /admin/users 返回 401 JSON` 来盯这件事，改乱了会立刻红。

**第二个坑（这轮踩到了）**：Vite 默认把 js/css 输出到 `dist/assets/`，页面里写的绝对路径就是
`/assets/index-xxx.js`。如果后端仍然把老的共用资源挂在 `/assets`，按注册顺序它会先命中那个目录，
前台自己的 js 直接 404 → 整页白屏（curl 看 `/assets/index-*.js` 是 404，但 `/` 是 200，很容易误判）。
所以老资源改挂 `/legacy-assets`。

因为用了 HashRouter，后端**不需要**任何 SPA fallback：浏览器只会请求 `/` 和 `/admin/`，
其余路由都在 `#` 后面，静态目录一个 `html=True` 就够。

**改前端必须重新 build**：后端挂的是 `dist/`，不是 `src/`。页面没变化先怀疑忘了 `npm run build`。

### 分层约定

| 层 | 职责 | 硬约束 |
| --- | --- | --- |
| `router/` | 声明 URL、收参数、套 `response_model`；**子目录就是权限**（`admin/` 管理端、`comment/` 通用、根目录 `users.py` 本人） | 不写业务判断，不 `try/except` 业务异常 |
| `service/` | 校验、权限、默认值、状态流转 | **不 import fastapi**，只抛 `ServiceError` |
| `utils/` | 密码哈希、七牛上传 | 不判断"谁能不能做什么" |
| `models/` `schemas/` | 表结构、请求/响应结构 | 不写流程 |

`ServiceError` 由 `main.py` 的全局处理器统一转成 `{"detail": "..."}` + 对应状态码，
和 FastAPI 自带 `HTTPException` 的返回格式完全一致，前端解析逻辑不用区分。

这样拆的直接好处：`service` 能被命令行脚本、定时任务直接调用，不用假装自己在处理 HTTP 请求。

```python
# 不走 HTTP 也能复用同一套业务规则
from app.service import user_service
user_service.register(db, UserCreate(username="alice", password="pass123456"))
```


## users 表

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | serial PK | 主键 |
| username | varchar(50) unique | 用户名，注册后不可改 |
| password_hash | varchar(255) | bcrypt 哈希，不存明文 |
| phone | varchar(20) unique null | 手机号 |
| nickname | varchar(50) null | 昵称，空则显示 username |
| avatar_url | varchar(500) null | 七牛云图片地址 |
| balance | numeric(12,2) | 账户余额，默认 0 |
| role | varchar(20) | `admin` / `user` |
| is_enabled | boolean | false = 冻结，不能登录 |
| created_at | timestamp | 创建时间 |
| updated_at | timestamp | 更新时间，自动刷新 |

## banners 表

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | serial PK | 主键 |
| title | varchar(100) | 标题，后台识别 + 图片 alt，前台不显示 |
| image_url | varchar(500) | 七牛地址，只存 URL |
| link_url | varchar(500) null | 点击跳转，空 = 不可点 |
| position | varchar(20) | 展示位：`home` / `category`（白名单） |
| sort | int | 排序，越小越靠前；联合索引 `(position, sort)` |
| is_enabled | bool | 运营开关 |
| start_at | timestamp null | 定时上线，空 = 立即 |
| end_at | timestamp null | 定时下线，空 = 永不下线 |
| created_at / updated_at | timestamp | 时间戳 |

**`is_live` 不落库**，是查询时现算的：`is_enabled=true` 且 `now ∈ [start_at, end_at)`。
落库会随时间过期而变脏，只能靠定时任务刷，没必要。

## categories 表

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | serial PK | 主键 |
| name | varchar(50) | 分类名，**同一父级下唯一**（大小写不敏感） |
| parent_id | int null FK→categories.id | 上级分类；`NULL` = 一级分类，联合索引 `(parent_id, sort)` |
| image_url | varchar(500) null | 分类图标（七牛地址），空 = 前台用首字占位 |
| sort | int | 同父级内排序，越小越靠前 |
| is_enabled | bool | 运营开关，关掉后台还在、前台消失 |
| filter_attrs | jsonb null | 二级分类的筛选属性，见下 |
| created_at / updated_at | timestamp | 时间戳 |

**只做两级。** `parent_id` 只能指向一个 `parent_id` 为 NULL 的分类，
数据库层再加 `ON DELETE RESTRICT` 兜底。电商导航基本就是「大类 + 小类」两层，
无限树要处理路径枚举、移动子树、面包屑，复杂度换不来实际收益。

**`filter_attrs` 用 JSONB 而不是再开一张表**：

```json
[
  {"name": "颜色", "options": ["黑", "白"]},
  {"name": "尺码", "options": []}
]
```

它是「跟着分类走的一小段配置」，没有独立生命周期、不需要单独查询某个属性名。
开表要 join、要级联删除、要防孤儿行，换来的只是结构更"正规"。
真要做成跨分类复用的属性库时再迁表，JSONB 内容可以整体搬过去。

**`level` 和 `filter_summary` 不落库**：前者由 `parent_id` 现算，后者是属性名的拼接
（`"颜色、尺码"`），都是纯派生值，落库就会有不一致的风险。

## goods 表（SPU）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | serial PK | 主键 |
| name | varchar(100) | 商品名 |
| category_id | int FK→categories.id | **必须是二级分类**，`ON DELETE RESTRICT` |
| cover_url | varchar(500) null | 封面图（七牛地址），空 = 前台用首字占位 |
| description | text null | 商品详情，纯文本 |
| is_on_sale | bool | 上架开关，关掉后台还在、前台消失 |
| sort | int | **全局**排序权重，越小越靠前；默认 0，同权重按新到旧 |
| created_at / updated_at | timestamp | 时间戳 |

## goods_sku 表（最小库存单元）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | serial PK | 主键 |
| goods_id | int FK→goods.id | 所属商品，`ON DELETE CASCADE`，联合唯一 `(goods_id, spec_key)` |
| specs | jsonb null | 规格组合，如 `{"颜色":"黑","尺码":"M"}`；无规格为 `NULL` |
| spec_key | varchar(300) | 规范化字符串 `颜色=黑\|尺码=M`，**同一商品内唯一** |
| price | numeric(10,2) | 售价 |
| stock | int | 可售库存 |
| sales | int | 已售数量（历史数据，编辑商品不覆盖，接口不开放修改） |
| image_url | varchar(500) null | 该 SKU 的图，空 = 用商品封面 |

### 为什么拆 SPU + SKU

同一款跑鞋有「40 码白、41 码白、40 码黑」——它们共用一个名字、一张主图、一个详情，
但价格、库存、销量各不相同。只建一张表要么把规格揉进商品名（占好几行），
要么一个字段塞多个值（没法查"黑色还有多少件"）。

拆开以后：**SPU 回答「这是什么」，SKU 回答「具体哪一个能买、卖多少钱、还剩几件」**。
库存是按 SKU 记的、下单扣的也是它，所以它必须是不可再分的那一层。

### 为什么要有 spec_key

1. 唯一约束没法直接建在 JSONB 上（内容任意、key 顺序不稳定）
2. `{"颜色":"黑","尺码":"M"}` 和 `{"尺码":"M","颜色":"黑"}` 是同一个 SKU，
   按分类属性顺序规格化成 `颜色=黑|尺码=M` 才能比较
3. 编辑商品时用它跟库里对账：同一个 key 保留原 id 和销量，只更新价格库存

**`min_price` / `max_price` / `total_stock` / `total_sales` / `sku_count` 都不落库**，
都是 SKU 的聚合结果。落库就要在「改价、改库存、下单扣减」每个入口手动同步，
漏一处就长期显示错价；商品量级在几千，现算的开销远小于维护冗余字段的出错风险。

## orders 表（订单主表）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | serial PK | 主键 |
| order_no | varchar(32) unique | 订单号：`YD + 年月日时分秒 + 4 位随机`，对外展示用它而不是自增 id |
| user_id | int FK→users.id null | 下单用户，`ON DELETE SET NULL`（用户删了订单还在） |
| amount | numeric(10,2) | 订单金额，**由后端按明细算**，不接受前端传 |
| status | varchar(20) | `pending_pay` 待付款 / `pending_ship` 待发货 / `pending_receive` 待收货 / `completed` 已完成 / `refunded` 已退款 / `cancelled` 已取消 |
| payment_method | varchar(20) null | `balance` = 余额支付；`NULL` = 未支付 |
| paid_at | timestamp null | 付款时间。**只有付过款才有值**，和 `created_at` 区分开 |
| remark | varchar(200) null | 买家备注（「工作日白天送」这类），随订单流下去，后台可见 |
| receiver_name | varchar(50) | 收货人 |
| address | varchar(255) | 收货地址 |
| created_at / updated_at | timestamp | 下单时间 / 任何状态变化自动刷新 |

## order_items 表（订单明细 = 商品快照）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | serial PK | 主键 |
| order_id | int FK→orders.id | 所属订单，`ON DELETE CASCADE` |
| goods_id | int FK→goods.id null | 商品被删时置空（只断指针，快照还在） |
| sku_id | int FK→goods_sku.id null | 退款 / 取消时用它把库存还回具体规格 |
| name | varchar(100) | 商品名称**快照** |
| spec | varchar(100) | 规格**快照**，如 `颜色:黑 尺码:41` |
| unit_price | numeric(10,2) | 下单时的单价**快照** |
| quantity | int | 数量，默认 1 |

### 为什么订单要拆主从两张表

一个订单可以买多件商品，每件规格、单价、数量都不一样。只建一张表的话，
「商品 + 规格 + 单价 + 数量」只能揉成 JSON 塞进一个字段：查不了、统计不了、
也没法给商品表建外键。拆开以后主表回答**「这笔交易是谁、多少钱、到哪一步了」**，
从表回答**「具体买了什么」**。

### 为什么明细要复制一份商品信息（快照）

订单是历史事实，商品是会变的：今天把「跑步鞋」改名、把价格从 359 调到 299、
甚至把商品删掉，用户三个月前的订单都必须还是当时那个名字、那个价格。
所以从表复制 `name / spec / unit_price`，商品表怎么改都不影响历史。
`goods_id` / `sku_id` 允许为空就是为了这个——商品被删时只断指针，订单照样能展示。

### 为什么没有 subtotal 列

小计 = `unit_price × quantity`，是纯派生值。落库就要在改数量、改单价时同步维护，
漏一处就和主表 `amount` 对不上。现算最稳，`amount` 本身也只在建单时算一次。

## regions 表（省 / 市 / 区三级）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | serial PK | 主键 |
| name | varchar(50) | 区划名，同一上级下不允许重名 |
| parent_id | int FK→regions.id null | 上级区划，`ON DELETE RESTRICT`；`NULL` = 省级 |
| level | smallint | 1=省 2=市 3=区，带 `CHECK (level BETWEEN 1 AND 3)` |
| code | varchar(12) null | 行政区划代码（GB/T 2260），如北京 `110000`、东城区 `110101`；可空但唯一 |
| sort | int | 同上级内的排序，越小越靠前；不传时自动追加 |
| is_enabled | bool | 运营开关，关掉后前台选不到，下级记录还在 |
| created_at / updated_at | timestamp | 创建 / 修改时间 |

### 为什么 level 要落库，不像分类那样由 parent_id 现算

分类只有两级，父级为 `NULL` 就是一级，层级算得出来。区划不行：
**直辖市（北京市）是省级，它的下级「东城区」直接就是区级** —— 深度是 2、层级是 3。
按深度推层级会把东城区算成「市」，前台三级联动就错了。

所以层级显式存，规则只有一条：**下级层级必须大于上级层级**。
这一条同时覆盖三种合法形态：

```
省 ── 市 ── 区        河北省 → 石家庄市 → 长安区（差一级）
省 ─────── 区        北京市 → 东城区（差两级，直辖市）
省                     台湾省（没有下级）
```

### 为什么删除不级联

省下面挂着十几个市、每个市下面又挂着区，级联删一次能连带删掉上百条；
而订单地址上写的还是这些名字，事后没法还原。所以有下级就拦下来，让人从下往上删。

## cart 表（购物车）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | serial PK | 主键 |
| user_id | int FK→users.id | 谁的购物车，`ON DELETE CASCADE` |
| goods_id | int FK→goods.id | 商品，`ON DELETE CASCADE` |
| sku_id | int FK→goods_sku.id | 具体规格，**非空**：加购必须先选定规格，`ON DELETE CASCADE` |
| quantity | int | 数量，1~999 |
| created_at / updated_at | timestamp | 加购时间 / 改数量时间 |

`(user_id, sku_id)` 上有唯一约束：同一规格重复加购是**累加数量**，
不是再插一行。购物车是「我打算买什么」的暂存，不是流水。

`goods_id` 其实能顺着 `sku_id` 反查出来，这里冗余一份是刻意的：
列表页要商品名和封面、要判断「是否下架」，都是按 `goods_id` 走最省事，
省掉每行的 `sku → goods` 一跳。写入多一个字段，读的时候省一次 join。

**购物车不存价格**。列表页每次用 `goods.min_price` + `sku.price` 现算，
商品调价后购物车里立刻是新价 —— 否则会出现「购物车显示 129、结算变成 159」
这种没法解释的差价。真正锁价发生在下单那一刻（写进 `order_items.unit_price`）。

## address 表（收货地址）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | serial PK | 主键 |
| user_id | int FK→users.id | 谁的地址，`ON DELETE CASCADE` |
| receiver | varchar(50) | 收货人姓名 |
| phone | varchar(20) | 手机号，校验 `^1[3-9]\d{9}$` |
| province_id | int FK→regions.id | 省，`ON DELETE RESTRICT` |
| city_id | int FK→regions.id null | 市，可空（直辖市只有省 → 区） |
| district_id | int FK→regions.id null | 区，可空（台湾/港澳到市级为止） |
| detail | varchar(255) | 详细地址（街道、门牌、楼栋） |
| is_default | bool | 是否默认地址 |
| tag | varchar(20) null | 标签：家 / 公司 / 学校，纯展示，不参与任何逻辑 |
| created_at / updated_at | timestamp | 创建 / 修改时间 |

### 一人只能有一个默认地址，这条用索引兜，不靠代码自觉

```python
Index("uq_address_one_default_per_user", "user_id",
      unique=True, postgresql_where=text("is_default"))
```

这是**部分唯一索引**：只对 `is_default = true` 的行做唯一性约束。效果是
「同一个用户最多一条默认地址」，但非默认的可以随便多条。

设默认时如果先在应用层「查旧的 → 改成 false → 把新的改成 true」，
两条 UPDATE 在同一个事务里发出去时，数据库会在**第一条还没生效前**校验第二条，
撞唯一键报错。所以 `_clear_default()` 里先 `flush()` 把旧默认落库，再设新默认。

### 区划 id 校验四件事（`address_service._check_regions`）

1. 省的 id 必须存在且 `is_enabled`
2. 传了市 / 区，就必须真的挂在上一级下面（防止前端传「广东省 + 杭州市」）
3. 选到的必须是最末一级：下面还有启用中的下级就拒绝（「省 + 市」但没选区）
4. 上级停用也一并拒绝 —— 只查自己启不启用，会放进来一棵停用的枝

### 为什么 region_id 是 RESTRICT 不是 SET NULL

订单地址可以存字符串快照，收货地址不行：它要能重新拼出「省 市 区 + 详细地址」，
区划被删掉就再也拼不回来了。所以有地址引用着，区划就删不掉。

## favorite 表（收藏）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | serial PK | 主键 |
| user_id | int FK→users.id | 谁收藏的，`ON DELETE CASCADE` |
| goods_id | int FK→goods.id | 收藏的商品，`ON DELETE CASCADE` |
| created_at | timestamp | 收藏时间（列表按它倒序） |

`(user_id, goods_id)` 唯一约束。加收藏 / 取消收藏都做成**幂等**：
重复收藏不报错、重复取消也不报错，接口统一返回「操作之后的状态」。

**加的时候拦，看的时候不藏**。收藏一个已经下架、或所属分类被停用的商品，
接口会 400 拒掉（前台本来就看不到它，收进来没有意义）；但**已经收藏过**的商品
后来下架了，收藏行要保留、`is_valid` 标成 false 让前端置灰 —— 悄悄从列表里删掉，
用户只会觉得「我的收藏怎么凭空少了」。

## 接口

### 认证

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| POST | `/auth/register` | 公开 | 注册，角色固定 user |
| POST | `/auth/login` | 公开 | 登录，返回 JWT |
| GET | `/auth/me` | 登录 | 当前用户信息（前端启动时验 token） |

### 管理端（前缀 `/admin`，全部需要管理员）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/admin/dashboard` | 看板：今日/累计指标 + 近 N 日趋势 + 待办 + 最近订单 + 热销，`?days=7`（1~30） |
| GET | `/admin/users` | 列表，支持 page/limit/keyword/role/is_enabled |
| POST | `/admin/users` | 新增用户 |
| GET | `/admin/users/{id}` | 详情 |
| POST | `/admin/users/{id}/update` | 修改任意字段（含余额、角色、冻结状态） |
| POST | `/admin/users/{id}/delete` | 删除 |

### 自助（只能操作自己，路径里没有 id）

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/users/me` | 登录 | 我的资料 |
| POST | `/users/me/update` | 登录 | 改我的 手机号/昵称/头像（**不含密码**，见下） |
| GET | `/users/me/summary` | 登录 | 会员中心的四个数 + 待办统计，一个接口拿全 |
| POST | `/users/me/recharge` | 登录 | 余额充值（演示用，不接真实支付渠道） |
| POST | `/users/me/password` | 登录 | 改密码，**必须带原密码** |

`/users/me/update` 里 `password` 从 `SELF_EDITABLE` 中被移除了：只要登录态就能改密码，
等于拿到一台没锁屏的电脑就能把号锁死。改密码走 `/users/me/password`，必须验原密码。

### 公共

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| POST | `/upload/avatar` | 公开 | 上传头像到七牛（注册页未登录也要用） |

路径风格与项目里已有的 `books` 路由保持一致（更新/删除用 `POST .../update`、`.../delete`）。

### 轮播图 · 管理端（前缀 `/admin/banners`，全部需要管理员）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/admin/banners` | 列表，支持 page/limit/keyword/position/is_enabled，按 sort 升序 |
| POST | `/admin/banners` | 新增，**不传 sort 自动追加到该展示位末尾** |
| GET | `/admin/banners/positions` | 展示位白名单（前端下拉用，避免前后端各写一份） |
| GET | `/admin/banners/{id}` | 详情 |
| POST | `/admin/banners/{id}/update` | 修改，只改传上来的字段 |
| POST | `/admin/banners/{id}/move` | 上移 / 下移，body `{"direction":"up"\|"down"}`，边界返回 400 |
| POST | `/admin/banners/{id}/delete` | 删除（七牛上的图不跟着删） |

### 轮播图 · 前台

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/banners?position=home&limit=10` | 公开 | 只返回生效中的，按 sort 升序 |

### 商品分类 · 管理端（前缀 `/admin/categories`，全部需要管理员）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/admin/categories` | 平铺分页，支持 keyword/level/parent_id/is_enabled |
| POST | `/admin/categories` | 新增，`parent_id` 空 = 一级；不传 `sort` 自动追加到同父级末尾 |
| GET | `/admin/categories/tree` | 整棵树（含停用的），一级带 `children` |
| GET | `/admin/categories/options` | 一级分类下拉选项，`[{id, name}]` |
| GET | `/admin/categories/{id}` | 详情（带 `parent_name`） |
| POST | `/admin/categories/{id}/update` | 修改，`parent_id` 传 `null` = 提升为一级 |
| POST | `/admin/categories/{id}/delete` | 删除；**有子分类或有商品时返回 400，不级联删** |

`/tree` 和 `/options` 必须声明在 `/{id}` 之前，否则 `"tree"` 会被当成 id 去转 int 直接 422。

### 商品分类 · 前台

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/categories/tree` | 公开 | 只返回启用的；父级停用则整枝都不出现 |

### 商品 · 管理端（前缀 `/admin/goods`，全部需要管理员）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/admin/goods` | 列表，支持 page/limit/keyword/category_id/is_on_sale，按 `sort asc, id desc` |
| POST | `/admin/goods` | 发布，body 带 `skus`（至少一条）；分类必须是二级 |
| GET | `/admin/goods/{id}` | 详情，**带整张 SKU 表**（编辑弹窗要用） |
| POST | `/admin/goods/{id}/update` | 修改；`skus` 传了 = 按 spec_key 全量对账 |
| POST | `/admin/goods/{id}/status` | 上架 / 下架，body `{"is_on_sale": true\|false}`，列表开关走这个 |
| POST | `/admin/goods/{id}/delete` | 删除，连带删掉它的所有 SKU |

`category_id` 传一级分类 = 它下面所有二级分类的商品，前台点「数码电器」就能拿到整个大类。

### 商品 · 前台

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/goods` | 公开 | 只返回已上架 + 分类可见（含父级启用）的，支持 keyword / category_id |
| GET | `/goods/{id}` | 公开 | 下架或分类不可见的商品一律 404，不暴露「有这个商品但不能看」 |

### 订单 · 管理端（前缀 `/admin/orders`，全部需要管理员）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/admin/orders` | 列表，支持 page/limit/keyword（**订单号或收货人**）/status，按 `created_at desc, id desc` |
| POST | `/admin/orders` | 建单（后台补录），body 只传 `goods_id/sku_id/quantity`，金额后端算 |
| GET | `/admin/orders/options` | 状态 / 支付方式字典 + 状态流转表，前端下拉与徽标文案都从这取 |
| GET | `/admin/orders/{id}` | 详情，带整张明细表（右侧抽屉用） |
| POST | `/admin/orders/{id}/update` | 改收货人 / 地址，**只在发货前** |
| POST | `/admin/orders/{id}/ship` | 发货：待发货 → 待收货 |
| POST | `/admin/orders/{id}/receive` | 确认收货：待收货 → 已完成 |
| POST | `/admin/orders/{id}/refund` | 退款：待发货 / 待收货 → 已退款，库存还回去 |
| POST | `/admin/orders/{id}/cancel` | 取消：只有待发货能取消，库存还回去 |
| POST | `/admin/orders/{id}/delete` | 删除，连带删明细；还占着库存的先归还 |

`/options` 必须声明在 `/{id}` 之前，否则 `"options"` 会被当成 id 去转 int 直接 422。

**为什么不做一个通用的 `POST /{id}/status`**：发货、收货、退款、取消是四件不同的事，
副作用（退款/取消要还库存）和业务含义都不同。动词化接口让路由自己说清「这个 URL 干什么」，
也跟 service 里的四个函数一一对应，前端还能按当前状态直接决定显示哪几个按钮。

### 省市区 · 管理端（前缀 `/admin/regions`，全部需要管理员）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/admin/regions` | 平铺分页，支持 page/limit/keyword（**名称或区划代码**）/level/parent_id/is_enabled |
| POST | `/admin/regions` | 新增：`level=1` 不传上级，`level=2/3` 必须传上级 |
| GET | `/admin/regions/tree` | 三级树（省级 → 市 → 区），停用的也返回 |
| GET | `/admin/regions/{id}` | 详情 |
| POST | `/admin/regions/{id}/update` | 改任意字段（含改上级、改层级、清空代码） |
| POST | `/admin/regions/{id}/delete` | 删除，**有下级时 400，不级联** |

`/tree` 必须声明在 `/{id}` 之前，否则 `"tree"` 会被当成 id 去转 int 直接 422。

### 省市区 · 前台

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/regions/tree` | 公开 | 只返回启用的；上级停用则整枝都不出现（下单地址三级联动用） |

### 购物车（前缀 `/cart`，全部需要登录）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/cart` | 加入购物车，body `{goods_id, sku_id, quantity}`；同规格重复加购累加数量 |
| GET | `/cart` | 我的购物车，商品信息 JOIN 进来一起返回；失效行带 `is_valid=false` + `invalid_reason` |
| GET | `/cart/count` | 角标数量（顶栏那个小红圈，只数有效行） |
| POST | `/cart/{cart_id}/update` | 改数量，body `{quantity}`；越界 / 超库存 400 |
| POST | `/cart/{cart_id}/delete` | 移出购物车 |
| POST | `/cart/clear` | 清空 |

`/count` 必须声明在 `/{cart_id}` 之前，否则 `"count"` 会被当成 id 去转 int 直接 422。

### 收货地址（前缀 `/address`，全部需要登录）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/address` | 我的地址列表，带翻译好的 `province_name/city_name/district_name`，另返回 `default_id` |
| GET | `/address/default` | 我的默认地址（没有返回 `null`，结算页用它预选） |
| GET | `/address/{address_id}` | 详情 |
| POST | `/address` | 新增；第一个地址自动成为默认 |
| POST | `/address/{address_id}/update` | 修改；**不接受 `is_default`**，设默认走下面的专用接口 |
| POST | `/address/{address_id}/default` | 设为默认（先清旧默认，再设新的） |
| POST | `/address/{address_id}/delete` | 删除；删掉的是默认地址时，自动把最新的一条提为默认 |

`/default` 必须声明在 `/{address_id}` 之前 —— 同上，否则 `"default"` 转 int 会 422。

### 我的收藏（前缀 `/favorites`，全部需要登录）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/favorites` | 分页列表，失效商品保留并标 `is_valid=false` |
| GET | `/favorites/check?goods_id=` | 是否已收藏（详情页那个心形按钮用） |
| POST | `/favorites` | 收藏，body `{goods_id}`；重复收藏幂等 |
| POST | `/favorites/{goods_id}/delete` | 取消收藏；没收藏过也返回成功 |
| POST | `/favorites/clear` | 清空 |

### 我的订单与支付（前缀 `/orders`，全部需要登录）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/orders/checkout` | 结算下单，body `{address_id, cart_ids?, remark?}`；`cart_ids` 不传 = 结算全部有效行。**下单即扣库存**，状态 `pending_pay` |
| GET | `/orders/me` | 我的订单，支持 `status`（不传/`all` = 全部）、`page`、`limit` |
| GET | `/orders/me/counts` | 各状态数量，一次 `GROUP BY` 拿全（四个页签的数字不用发五次请求） |
| GET | `/orders/me/{order_no}` | 详情（按订单号，不用自增 id） |
| POST | `/orders/me/{order_no}/pay` | 余额支付，body `{method:"balance"}`；返回里带 `balance_after` |
| POST | `/orders/me/{order_no}/cancel` | 取消，**只有 `pending_pay` 能取消**，取消即还库存 |
| POST | `/orders/me/{order_no}/receive` | 确认收货，`pending_receive → completed` |

`/me/counts` 必须声明在 `/me/{order_no}` 之前，否则 `"counts"` 会被当成订单号。

### 区划的业务规则（都在 `region_service.py`）

| 规则 | 违反时 |
| --- | --- |
| 区划名去空格后不能为空 | 400 |
| 同一上级下不能重名（大小写不敏感）；不同上级可以同名 | 400 / 201 |
| 层级只能是 1/2/3 | 400 / 422 |
| 省级不能有上级 | 400 `省级区划不能有上级，请把「上级」留空` |
| 市级/区级必须有上级 | 400 `市级区划必须选择上级` |
| **上级层级必须小于自己的层级** | 400 `「北京市」是省级，不能把市级区划挂在它下面` |
| 不能挂到自己的下级上（成环） | 400 `「东城区」是它自己的下级，不能反过来挂上去` |
| 自己下面已有下级时，不能把自己改到不低于它们的层级 | 400 `「石家庄市」下面还有区级区划，它自己不能改成区级` |
| 区划代码填了就必须唯一（空代码可以多条） | 400 `行政区划代码「110000」已经被别的区划占用了` |
| 区划代码只能是数字 | 400 |
| 有下级时不能删 | 400 `下面还有 N 个下级区划，请先删除或移走它们` |
| 新增不传 `sort` 时追加到同上级末尾 | 静默 |

**「上级层级 < 自己层级」这一条把大部分错误都挡住了**，包括层级倒挂（市下面挂市）、
三级之外的深度、以及成环（要把 A 挂到 A 的下级 B 下面，就得让 B 的层级小于 A，
但 B 本来就是 A 的下级，层级本来更大）。代码里还是留了显式的环检测——
改层级和改上级是能同时提交的，别指望两条规则永远同步。

### 分类的业务规则（都在 `category_service.py`）

| 规则 | 违反时 |
| --- | --- |
| 分类名去空格后不能为空 | 400 |
| 同一父级下不能重名（大小写不敏感） | 400 |
| `parent_id` 必须存在 | 404 |
| `parent_id` 只能指向一级分类（最多两级） | 400 `「耳机」已经是二级分类，最多只支持两级` |
| 一级分类不允许配 `filter_attrs` | 400 |
| 有子分类的分类不能挂到别人下面（会变三级） | 400 |
| 二级提升为一级时自动清空 `filter_attrs` | 200，属性清空 |
| 有子分类时不能删 | 400 `下面还有 N 个子分类，请先删除或移走它们` |
| 有商品时不能删 | 400 `下面还有 N 个商品，请先把商品删掉或改到别的分类` |
| 筛选属性名不能重复 | 400 |
| 筛选属性可选值自动去空格、去重、丢空串 | 静默规整 |

**宁可让运营多点一次，也不级联删。** 点一次删除把整棵子树和挂在子类上的商品一起干掉、
又没有回收站，是最容易出事故的操作。所以删除前先看有没有子分类、有没有商品，有就拦下来。

### 商品的业务规则（都在 `goods_service.py`）

| 规则 | 违反时 |
| --- | --- |
| 商品名去空格后不能为空 | 400 |
| `category_id` 必须存在 | 404 |
| `category_id` 必须指向二级分类（一级只是导航） | 400 `「数码电器」是一级分类，商品请挂到它下面的二级分类上` |
| 至少一个 SKU | 400 |
| 价格必须 > 0（最多两位小数） | 422 / 400 |
| SKU 的规格名必须是该分类配过的筛选属性 | 400 `规格「材质」不是「耳机」的可选维度，当前可用：类型、颜色` |
| SKU 的规格值必须在该属性的可选值里 | 400 `规格「颜色」没有「灰」这个值，可选：黑、白` |
| 同一商品内规格组合不能重复（按规范化后的 spec_key 判） | 400 |
| 分类没配筛选属性 → 只能一个 SKU（不分规格） | 400 |
| 「不分规格」和「分规格」不能混着提交 | 400 |
| 改分类后原规格在新分类里不成立 | 400 `换成「xx」后原规格不成立，请重新设置规格` |
| 图片地址必须 `http://`、`https://` 或 `/` 开头 | 400 |

**发布商品时「选分类」和「设规格」是同一件事的两面**：
分类上配的 `filter_attrs` 就是这件商品可以被拆的维度，勾中的可选值做笛卡尔积 → 每一格就是一个 SKU。
所以后台发布弹窗的顺序是：先选二级分类 → 页面按该分类的属性渲染勾选项 → 自动生成 SKU 表格填价格库存。

**编辑时 SKU 是「按 spec_key 对账」，不是「删光重插」**：
删光重插会让所有 SKU 换新 id、销量归零——运营只是改了个价钱，「已售 1204」却变成 0。
所以对得上的就地更新（保留 id 和 sales），新增的插入，这次没提交的才删掉。

### 订单的业务规则（都在 `order_service.py`）

| 规则 | 违反时 |
| --- | --- |
| 金额 = Σ(单价 × 数量)，由后端按 SKU 现价算，前端传 `amount` 一律忽略 | 静默忽略 |
| 收货人 / 地址去空格后不能为空（`min_length` 挡不住三个空格） | 400 |
| 明细至少一条 | 422 |
| 商品必须存在 | 404 |
| `sku_id` 必须属于该商品 | 400 `规格（id=x）不属于「xx」，请重新选择` |
| 多规格商品必须指定 SKU（只有一个 SKU 时可省略） | 400 |
| 库存不足不能下单（按 SKU 判断） | 400 `「xx」（颜色:黑）库存不足，只剩 3 件` |
| 同一 SKU 提交多行 → 合并数量只留一行 | 静默合并 |
| 新建订单一律从「待发货」开始，状态不接受调用方指定 | 不可指定 |
| 状态只能沿状态机走，不能回退 | 400 `「已完成」的订单不能退款` |
| 已发货不能改收货信息 | 400 |
| 退款 / 取消 / 删单归还库存与销量 | 200，`stock_returned` 标记 |
| 已退款 / 已取消的订单再删，**不会二次归还** | 静默跳过 |

**状态机**（`TRANSITIONS`，没列出来的组合一律拒绝）：

```
pending_ship 待发货 ──发货──▶ pending_receive 待收货 ──确认收货──▶ completed 已完成
      │                              │
      ├──退款──▶ refunded 已退款 ◀───┘
      └──取消──▶ cancelled 已取消
```

已完成是终态：货已签收，退款要走售后（退货入库、可能还要算折旧），不是点一下就完事，
所以 `completed` 既不能退款也不能取消，也没有任何出边。

**库存为什么要 `with_for_update()`**：
「读库存 → 判断够不够 → 扣减」这三步之间如果被别人插进来扣一刀，两边都会读到「还剩 1 件」，
结果卖出去 2 件（超卖）。行锁让这段时间里这一行只能被一个事务改。

**建单是一个事务**：扣库存和写订单必须一起成功。写订单失败要 `rollback`，
否则就是「平白少了一堆货」。

### 购物车的业务规则（都在 `cart_service.py`）

加购按你写的四步走，每一步都对应一个具体拒绝理由：

| 步骤 | 判断 | 违反时 |
| --- | --- | --- |
| 1 | 商品在不在（`goods` 行存在） | 404 |
| 2 | 商品是否上架、所属分类是否启用 | 400 `「xxx」已下架` / `所属分类已停用` |
| 3 | 规格对不对（`sku_id` 属于这个商品） | 400 `规格不属于这个商品` |
| 4 | 库存够不够（累计数量 ≤ 库存） | 400 `库存只剩 N 件` |

第 4 步判的是**累加之后**的总数：购物车已有 3 件、库存 5 件，再点一次 +1 要按 4 判，
只看本次的 1 件会让购物车跑到库存之上。

列表页的失效判断分四种，`invalid_reason` 直接给前端显示：商品已删 / 已下架 /
分类停用 / 库存不足。失效行**不删**，标灰留着让用户自己决定。

### 收货地址的业务规则（都在 `address_service.py`）

| 规则 | 拒绝时 |
| --- | --- |
| 手机号必须是 `1` 开头 11 位 | 422 |
| 省 id 必须存在且启用 | 400 `所选省份不存在或已停用` |
| 市 / 区必须真的挂在上一级下面 | 400 `所选城市不属于该省份` |
| 必须选到最末一级（下面还有启用下级就拒） | 400 `请选择到区/县` |
| 最多 20 条 | 400 `最多只能保存 20 个收货地址` |
| 第一个地址自动设为默认 | 静默 |
| 改别人的地址 | **404**（不是 403） |
| 删默认地址后自动补一个默认 | 静默 |

**越权一律 404 不回 403**：403 等于承认「这条数据存在，只是不是你的」，
把别人的地址 id 拿来一个个试就能摸出全站有多少地址。

### 前台下单与支付的规则（都在 `order_service.py`）

| 规则 | 说明 |
| --- | --- |
| 金额只由后端算 | 前端传什么都不看，明细价格取 `sku.price` 快照 |
| 下单即扣库存 | 不等付款。不占库存的话「加入购物车 10 件、慢慢付款」就能超卖 |
| `pending_pay` 也占库存 | `STOCK_OCCUPIED` 包含待付款，取消/超时才还回去 |
| 指定 `cart_ids` 时**任一行失效就整体拒绝** | 悄悄少下几件比直接报错更糟糕 |
| 只有 `pending_pay` 能取消 | 已付款的要走退款 |
| 只有 `pending_receive` 能确认收货 | 没发货就收货等于跳过物流 |
| 支付用行锁 | `SELECT ... FOR UPDATE` 锁用户行，「查余额 → 判断 → 扣款」必须原子 |
| 余额不足 | 400 `余额不足：还差 X.XX 元，请先充值` |

状态机在前台这一侧多了一个入口：

```
购物车 ──结算──> pending_pay ──支付──> pending_ship ──发货──> pending_receive ──收货──> completed
                    │                     │                      │
                    └──取消──> cancelled   └──退款──> refunded    └──退款──> refunded
```

**`response_model` 会偷偷过滤字段**。支付接口要回带最新余额，
`balance_after` 如果没显式写进 schema，FastAPI 会静默丢掉它 —— 前端拿到的 JSON 里根本没有这个键。
所以单独定义了 `class PayResult(OrderDetail): balance_after: float`。

### 前台怎么展示商品

首页、列表页、收藏页共用 `components/GoodsCard.jsx`，数据全走 `GET /goods`：

```jsx
<GoodsCard goods={g} />   // 封面 / 名称 / min_price / 已售数
```

价格固定显示 `min_price`（多规格取最低价），**后面不跟「起」**——效果图里就是一个数，
带「起」卡片会显得啰嗦，想看全价进详情页。已售数取 `total_sales`（该 SPU 下所有 SKU 累加）。
卡片不显示分类路径和规格数：一屏十几张卡，加这两项会把名称挤成两行。

### 上传

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| POST | `/upload/avatar` | 公开 | 头像，5MB，`yd_ai_shop/avatars/` |
| POST | `/upload/banner` | 管理员 | 轮播图，8MB，`yd_ai_shop/banners/` |
| POST | `/upload/category` | 管理员 | 分类图标，3MB，`yd_ai_shop/categories/` |
| POST | `/upload/goods` | 管理员 | 商品封面 / SKU 图，8MB，`yd_ai_shop/goods/` |

### 轮播图的业务规则（都在 `banner_service.py`）

| 规则 | 拒绝时 |
| --- | --- |
| 标题去空格后不能为空 | 400 |
| 图片地址必须 `http://`、`https://` 或 `/` 开头 | 400 |
| 跳转地址同上，且拒绝 `javascript:`、`//evil.com` | 400 |
| 展示位只能是 `home` / `category` | 400 |
| `end_at` 必须晚于 `start_at` | 400 |
| 必填字段在 update 里传 `null` | 400 |
| 上移已在首位 / 下移已在末位 | 400 |

上移/下移的实现方式是**先把同展示位的 sort 重排成 0..n-1，再交换相邻两行**。
这样运营手工填过一堆相同 sort 值也不会出现"点了没反应"。

### 前台怎么展示轮播图

首页的轮播是 `components/HeroCarousel.jsx`，数据来自 `GET /banners?position=home`。
游客（不带 token）打开就能看到：

```jsx
const banners = await ShopApi.banners("home", 10);
<HeroCarousel items={banners} />
```

**这里刻意没用 antd 的 `Carousel`**。slick 的做法是把 N 张图横排进一个
`width = N × 980px` 的 `.slick-track`，再用 `translate3d` 平移。图片一多（15 张 banner 就是
14700px）这块超宽合成层在本机不参与光栅化，整块渲染成纯黑 —— 而 DOM、网络、CDN 全部正常
（`naturalWidth=1600`、HTTP 200、单独一个 `<img>` 能正常绘制），排查时非常容易被带偏。

现在的实现是**所有 slide 绝对定位堆叠 + 切换 opacity**：没有长轨道、没有 translate3d，
宽度永远等于容器宽度。自带的能力：自动播放、左右箭头、底部圆点、鼠标移入暂停、
首尾循环（`((i % n) + n) % n` 处理负数）。站内链接同窗口跳转，站外链接开新标签。

后台 `/admin/banners` 顶部还有一块「前台实时预览」，只放「开关开 + 在时间窗内」的记录，
和前台看到的保持一致（那边是独立工程，组件没法直接复用，用的是 antd 的 `Carousel`）。

### 同一个资源，两条路由，不是重复代码

轮播图有「管理」和「展示」两个视角，权限完全不同，所以拆成两组而不是一组：

| 视角 | 路由 | 鉴权 | 返回什么 |
| --- | --- | --- | --- |
| 运营改数据 | `/admin/banners/*` | `require_admin` | 全部记录，含停用的、未到期的、已过期的 |
| 用户看图 | `/banners` | **无** | 只返回「开关开 + 在时间窗内」的，按 sort 升序，最多 20 张 |

两条路由共用同一个 `banner_service`，业务规则只有一份，但**代码分住两个目录**：

```python
# app/router/admin/banners.py     —— 前缀自带 /admin，目录本身就是权限声明
router = APIRouter(prefix="/admin/banners", tags=["管理端·轮播图"])

# app/router/comment/banners.py   —— 前缀是 /banners，没有 require_admin
router = APIRouter(prefix="/banners", tags=["轮播图（前台）"])
```

为什么不复用 `/admin/banners` 加个 `?public=1`：那样前端必须知道「什么参数能绕过鉴权」，
而鉴权是在路由依赖里统一挂的，加开关等于在鉴权上开洞。

### router/ 按权限分三个目录

改造前是「一个资源一个文件，文件里放 `router` + `public_router` 两个实例」，
权限边界只写在 `APIRouter(prefix=...)` 那一行里 —— 想确认一个接口要什么权限，得读代码。
现在改成**目录即权限**，看路径就知道该去哪个目录找，看目录就知道这个文件里有没有鉴权：

| 目录 | 放什么 | 判断标准 | 例子 |
| --- | --- | --- | --- |
| `admin/` | 管理端接口 | **每个端点都过 `Depends(require_admin)`** | `/admin/orders/*` |
| `comment/` | 通用接口 | 权限跟「是不是管理员」无关：游客能调，或者谁都调、只返回自己的数据 | `/auth/login`、`GET /goods`、`/auth/me` |
| 根目录 `users.py` | 普通用户接口 | **必须是「本人」**，路径里没有 id，服务端用 `current.id` | `/users/me/update` |

`comment` 是 common（通用）的意思，不是"注释"。它收两类东西：完全公开的
（`/banners`、`/goods`、`/upload/avatar`），和要登录但不分角色的（`/auth/me` ——
后台和前台都拿它校准登录态）。

**同一个资源在两边各有一个文件，这是故意的**：`admin/goods.py` 和 `comment/goods.py`
共用 `goods_service`，差别只有两处 —— 一个挂 `require_admin`，一个在 service 里走
`only_on_sale=True`。它们不是重复代码，是两个视角。

**唯一的 URL 例外**：`admin/upload.py` 的前缀是 `/upload` 而不是 `/admin/upload`。
两个前端和 437 项回归都写死了 `/upload/banner` 这组路径，为了 URL 好看去改要同步动三处、
零收益，所以保持原样 —— 权限照样由每个端点的 `require_admin` 守住，只是 URL 没搬。
README 里凡是提到这个例外的地方都写明了原因，看见 `/upload/*` 出现在 admin/ 下别以为是放错了。

加新资源时不用改 `main.py`，只要在对应目录写好文件，再加进那个目录 `__init__.py` 的
`routers` 列表即可（`main.py` 只有一句 `for _router in ALL_ROUTERS: app.include_router(_router)`）。

### 为什么按前缀分组

`/admin/users/*` 一眼就能看出「这是管理员才能碰的」，而 `/users/me/*` 路径里没有 id ——
前端连传别人 id 的机会都没有，越权参数在协议层面就不存在。

这样分组之后，权限判断从「每个接口里写 if」变成「按前缀过滤」：
网关限流、操作审计、来源 IP 白名单都可以直接匹配 `/admin/*` 一条规则，
以后加「客服」「运营」这类角色，也是按前缀授权，不用逐个接口改。

### 权限规则

- 普通用户：只能读 `/users/me`、改 `/users/me/update`，且限于 `password / phone / nickname / avatar_url`；改余额、角色、冻结状态一律 403。所有 `/admin/*` 接口一律 403。
- 管理员：`/admin/*` 全通，可改任何人的全部字段。
- 自保机制：管理员不能冻结自己、不能把自己降级、不能删除自己，系统也至少保留一个管理员。
- 冻结即时生效：token 没过期也挡得住（每次请求都会查库校验 `is_enabled`）。

## 看板（运营工作台）

后台首页 `/admin/` 就是看板，只调一个接口 `GET /admin/dashboard`。

### 五个指标

| 卡片 | 口径 | 副标题 |
| --- | --- | --- |
| 今日 GMV | 今天 00:00 起的成交额，不含退款/取消 | 较昨日涨跌（基期为 0 时说「昨日 0 元」） |
| 累计 GMV | 全时段成交额，同一口径 | 有效订单笔数 |
| 今日订单 | 今天的订单数，不含退款/取消 | 较昨日涨跌 |
| 累计订单 | 全时段订单数，不含退款/取消 | — |
| 用户数 | **只算 role=user**（管理员是店员不是客户） | 今日新增 |

### 统计口径（都在 `dashboard_service.py`）

| 问题 | 决定 | 为什么 |
| --- | --- | --- |
| 退款/取消算不算成交 | **不算**（正向白名单 `pending_ship / pending_receive / completed`） | 钱没进账。写「排除 refunded/cancelled」的排除法在新增状态时会自动算进去，白名单不会 |
| 一天的边界 | `>= 今天 00:00 AND < 明天 00:00` 半开区间 | 能走 `created_at` 索引；`date(created_at)=今天` 要给每行算日期，用不上索引。半开区间还能避免 23:59:59.999 被漏掉或算进两天 |
| 没有成交的那天 | **补 0**，7 个点一个不少 | SQL 分组只返回有订单的天，直接画图横轴会少几天、柱子挤在一起，看起来像天天都卖得好 |
| 趋势最后一天 | 必须等于「今日 GMV」 | 两处口径不一致时，卡片和图表的数字会打架，用户会怀疑整块数据 |
| 用户数 | 只算普通用户 | 否则指标会随「我们又招了个运营」跳动 |
| 金额 | 库里 `SUM` + `Decimal`，出接口才转 float | 浮点做 SUM 会攒出 0.01 的误差，对账能被这点误差磨一天 |
| 待办 | 只列「不做会有后果」的：待发货 / 待收货 / 库存告急（≤5 件） | 混进「今日新增用户」这类纯信息指标，真正要处理的那几条会被淹没 |

待办条目带 `href`，点进去是 `/admin/orders.html?status=pending_ship` ——
订单页读 URL 参数回填筛选（顺序很重要：状态下拉是异步拉的，option 还不存在时给
select 赋值会被吞掉，所以回填必须放在 `loadOptions()` 之后）。

### 为什么看板只有一个接口

页面一进来就要这五块数据。拆成 5 个请求等于同时开 5 条连接、5 次鉴权，
任意一个失败页面就是「半个看板」；更麻烦的是各接口取数时刻不同，会出现
「卡片写 6 单、图表加起来 5 单」。一次返回则来自同一个数据库会话。

### 图表为什么是手写的

7 根柱子，引一个图表库要多 200KB 且要处理它的主题配色。这里用 div + CSS：
网格线、Y 轴刻度、柱子共用同一套 `top/bottom` 百分比，所以永远对齐；
刻度用 `niceStep()` 把最大值抬到 1/2/2.5/3/4/5/8/10 这类好看的数，
不然会出现 `137.42` 这种读不出量级的刻度。

### 指标数字为什么逐位滚动

五个指标的数字做成「里程表」：每一位是一列 `0-9`（两轮共 20 格），
靠 `translateY(calc(var(--pos) * -1.15em))` 滚到目标数字，逗号和小数点是固定字符。

几条踩过的规则：

| 问题 | 做法 | 为什么 |
| --- | --- | --- |
| 格子高度 | `.odo-col` 与 `.odo-reel > i` 都用 `1.15em` | 两者不一致时，滚到位后数字会骑在格线上，看着像错位 |
| 起点取哪个数 | 按**右对齐**取上一轮的数字 | 9 → 15 要滚成「进位」，不是从 `09` 涨到 `15` |
| 目标比起点小 | 目标位 `+10` 再多转一圈 | 个位 9 → 5 直接往回滚是倒着走，里程表不会回头 |
| 刷新时 | 从旧值滚到新值 | 每次都归零再涨一遍，点刷新数字会先闪一下 |
| 逐位延迟 | 卡内**从右往左**递增（低位先动） | 按整页统一编号的话，最后一张卡要等前面十几位全起步才开始动 |
| 何时改目标值 | **双 `requestAnimationFrame`** | 新建元素没有旧样式不会过渡，必须等「停在起点」算进样式后再改；单个 rAF 时两处改动可能被合并成一次样式计算，数字直接跳到位 |

`--pos` 用 CSS 变量而不是直接写 `transform`：位移量跟字号绑定（`1.15em`），
改卡片字号时不用同步改 JS 里的像素值。

### 演示数据
整套演示数据由三个脚本产出，可以反复重跑（不会重复堆数据）：

```bash
cd backend

# 1. 图片：去水印 + 统一尺寸 + 上传七牛，产出 .backup/img_out/urls.json
#    素材在 .backup/img_gen/，是 AI 生成的商品图 / 横幅 / 分类图标
python scripts/prep_and_upload.py

# 2. 省市区：全国 567 条（34 省 + 91 市 + 442 区县），真实行政区划
python scripts/seed_regions.py

# 3. 业务数据：顾客 / 分类 / 轮播图 / 商品与 SKU / 订单 / 图书
python scripts/seed_shop.py
```

`seed_shop.py` 会先清空业务表（**不动 users 与 regions**）再重灌，所以跑几遍结果都一样。

几个刻意的设计：

- **全部走 service 层**，不直接 INSERT。商品必须挂二级分类、SKU 的规格名/规格值必须来自该分类的
  `filter_attrs`、订单要扣库存抄快照 —— 这些规则都在 service 里，绕过它灌出来的数据在后台一编辑就报错。
- **订单时间倒填到近 30 天**，`order_no` 里的日期一起改（否则 9 月下的单带着 10 月的单号，一眼假）。
  看板的「今日 GMV / 近 7 日趋势 / 待办」因此都有内容。
- **用户、商品、分类、轮播图的创建时间也散开到过去**，只在今天留 2 个用户、2 个商品，
  否则看板「今日新增」会凭空多出十几个，商品列表也一排「今天创建」。
- **销量垫了历史基数**（`SALES_BASE`）：库里只有近 30 天的 24 笔订单，光靠它们商品列表销量全是 0/1。
  看板的热销榜另有口径（只算近 N 日订单），两边不冲突。
- **留了 4 个 SKU 库存 ≤5 件**，看板「库存告急」才有东西可点；**留了待上线 / 已过期 / 已关停各 1 条轮播图**，
  三种上线状态在后台都能看到。

配送地址、收货人、手机号都按城市对得上（合肥的用户不会寄到哈尔滨）。

## 七牛云注意事项

- 测试域名 **只支持 http**，用 https 会报 `SSL: no alternative certificate subject name matches`。
- `.env` 里 `QINIU_DOMAIN` 不用写协议头，代码会按 `QINIU_SCHEME`（默认 `http`）拼。
- 图片入库只存 URL，二进制不进数据库。

## 回归测试

```bash
# 服务需先启动
/opt/miniconda3/envs/AI_study/bin/python backend/tests/test_api.py
```

覆盖 437 项：
- 用户：鉴权拦截、管理端/自助端权限隔离、注册校验、权限矩阵、冻结时效、自保规则、分页搜索、头像真实上传与公网访问
- 看板：权限（未登录 401 / 普通用户 403）、返回六块结构、today 带昨日基期、用户数只算普通用户、
  趋势默认 7 点且日期连续、**趋势最后一天必须等于今日 GMV**、空白天补 0、days=14/30 长度、
  days=0 与 31 被拒 422、待办三项齐全且带跳转链接、
  **GMV 口径实测**（建单后今日/累计 GMV 与待办同步涨，退款后全部回落，取消的订单同样不算成交）
- 轮播图：权限、字段校验（缺图/空标题/`javascript:`/未知展示位/时间窗反了）、sort 自动追加、上移下移与边界、
  停用与定时未开始对前台接口的过滤、`null` 清空跳转与开始时间、真实上传与目录前缀
- 分类：权限、两级限制（挂三级被拒）、同父重名 / 大小写重名、不同父级同名允许、一级配筛选被拒、
  筛选属性清洗（空格/重复/空串）、sort 追加、有子级不能删、二级提升为一级清属性、
  前台树对停用一级/停用二级的过滤粒度、分类图标真实上传与目录前缀
- 商品：权限、只能挂二级分类、规格名/规格值必须来自分类属性、组合重复（含键顺序不同）、
  无规格分类的单 SKU 限制、价格为 0 被拒、封面 `javascript:` 被拒、价格库存销量的聚合口径、
  列表按一二三级分类筛选（一级展开到子类）、SKU 按 spec_key 全量对账（改价 id 不变 / 加删组合 / 空列表被拒）、
  **改价后历史销量不被清零**、上下架与分类停用对前台可见性的影响、分类下有商品时不能删、删除连带删 SKU
- 订单：权限（未登录 401 / 普通用户 403）、建单校验（空明细、商品不存在、SKU 不属于商品、多规格不指定 SKU、
  库存不足、收货人全空格）、**金额按后端现价重算并忽略前端传的 amount**、订单号格式、明细快照（名字/规格/单价/小计）、
  下单扣库存加销量、同一 SKU 多行合并、列表按订单号/收货人搜、按状态筛（非法状态 422）、
  改收货信息与「发货后不能再改」、状态机全路径（重复发货 / 已完成退款 / 已完成取消都被拒）、
  退款与取消归还库存、**已退款订单再删不二次归还**、商品改名改价后订单仍是旧快照、
  商品被删后订单仍完整可读、删单连带删明细
- 区划：权限（未登录 401 / 普通用户 403）、三级建树（省 → 市 → 区）、**直辖市的区直接挂省级**、
  省级传上级 / 市级无上级 / 市下挂市 / 区下挂区全部被拒、同上级重名与不同上级同名、
  区划代码重复 / 非数字被拒 / 空代码多条不冲突、名字全空格被拒、
  平铺分页按名称与代码搜索、按层级+上级筛选、非法层级 422、
  改上级 / 改层级（有下级时不许改到同级）/ 改名后上级不变、代码「排除自己」不算重复、
  停用市级整枝从前台消失、停用省级整枝消失、恢复后重现、
  有下级不能删 / 删空节点 / 删不存在 404、测试数据清理后示例数据仍完整
- 静态托管：`/` 返回前台壳、`/admin/` 返回后台壳、两边的构建产物 js 都取得到、旧页面 `/home.html` 已下线 404、
  `/admin` 目录不吃 `/admin/dashboard`、`/admin/users`、`/admin/banners`、`/admin/categories`、`/admin/goods`、`/admin/orders`、`/admin/regions` 接口
- 购物车：未登录 401、加购四步（商品不存在 404 / 已下架 / 规格不属于商品 / 库存不足）、
  同规格重复加购累加数量、单次加购就超库存被拒、改数量（0 与负数被拒、超库存被拒）、
  删除别人的购物车行 404、清空、失效行标记 `is_valid=false` 且带原因、角标只数有效行
- 收货地址：未登录 401、手机号格式、省 id 不存在 / 已停用、市不属于该省、没选到末级、
  第一个地址自动默认、**设默认时旧默认自动取消（一人一默认）**、改别人的地址 404、
  删默认地址后自动补位、超过 20 条被拒、地址列表带省市中文名
- 收藏：未登录 401、重复收藏幂等、取消没收藏过的也成功、收藏已下架商品被拒、
  商品后来下架则列表保留但 `is_valid=false`、`check` 接口、清空
- 结算与支付：未登录 401、跨用户结算别人的购物车 400、指定 `cart_ids` 含失效行时整体拒绝、
  不传 `cart_ids` 结算全部有效行、下单后状态是 `pending_pay`、**下单即扣库存**、
  取消后库存还回去、余额不足被拒且提示差额、支付后状态变 `pending_ship` 且 **`balance_after` 在响应里**、
  支付后记 `paid_at`、重复支付被拒、待发货的订单不能取消、未发货不能确认收货、确认收货后变 `completed`
- 会员中心：`/users/me/summary` 四个数 + 待办口径、充值加余额、充值上限、
  改密码必须验原密码（错原密码 400）、`/users/me/update` 传 `password` 被拒
- 未登录访问以上五组资源统一 401（不是 403），测试结束清理临时数据

## 已知取舍

- 看板**实时查库，没有缓存也没有预聚合表**。当前量级（几千单）一次聚合不到 10ms，
  加缓存反而会让人怀疑「刷新了怎么数没动」。等到几十万单时，正确做法是按天落一张
  `daily_stats` 汇总表，由下单/退款时增量更新，而不是给这个接口加 Redis 缓存。
- 看板的**库存告急阈值写死 5 件**（`dashboard_service.LOW_STOCK_THRESHOLD`）。
  不同类目合理的补货线差很多（咖啡机剩 5 台该催了，袜子剩 5 双基本等于断货），
  真要做应该挂在分类上；现在只是一个通用提醒。
- 看板的「待办」**最多 3 条**（`MAX_TODO`）。它不是待办清单，而是「今天必须处理的几件事」；
  条目一多就会被当成背景噪音，反而没人看。
- 看板**没有「按渠道/分类拆分」**，趋势只有一条总额线。多一条线就要处理「点哪个图例、
  时间对齐、颜色区分」一堆事情，本轮先把主线做对。
- `/admin/` 现在是看板，用户管理搬到了 `/admin/#/users`。旧书签 `/admin/` 会落到看板而不是用户列表 ——
  这是有意的（后台首页应该是经营概览），`/admin.html` 那层 307 跳转仍然有效。
- `/upload/avatar` 不强制登录（注册页还没登录就要传头像）。生产环境建议改成七牛直传 + 作用域受限的上传凭证。
- CORS 目前放开为 `*`，方便前端单独起服务调试，上线要收紧。
- 图片超过 5MB、类型不在 jpg/png/gif/webp 内的会被拒绝。
- `GET /auth/me` 和 `GET /users/me` 返回同一份数据：前者用于前端启动时验证 token 是否还有效（登录态引导），后者用于个人中心读「我的资源」。两者都只是 `return current`，不含任何规则，所以不存在逻辑漂移；如果嫌重复，删掉 `/auth/me` 改调 `/users/me` 也可以。
- `router/comment/books.py` 保留原样没拆 service —— 它每个接口只有一行 CRUD 加一个 404 判断，抽出去只是把代码挪个位置，没有规则可复用。等图书模块长出业务规则（库存、借阅、上下架）再拆。
- 轮播图**删除时不删七牛上的图**：同一张图可能被多条记录复用，误删不可恢复。要省存储就定期跑脚本比对 key 集合。
- 分类**只支持两级**，且删除不级联。这两条都是故意的：三级导航用户点不进去，级联删一整棵子树又没回收站。
  商品模块上来后，「删除分类」已经加了「该分类下还有 N 个商品」的检查。
- 商品的 `sales` **接口不开放修改**：它是下单产生的历史数据，后台随手改会让统计口径作废。
  演示数据的销量是 `scripts/seed_shop.py` 直连数据库垫的历史基数（`SALES_BASE`），
  生产环境不应该有这种操作。
- 商品的 `sort` 是**全局权重**，不像分类/轮播图那样"自动追加到末尾"：
  商品列表和前台推荐都是跨分类混排的，分类内序号没有意义。默认 0，同权重按新到旧，
  所以新发的商品排最前；想置底填 999。
- 订单**没有单独开前台接口**：本轮只做 `/admin/orders`（后台补录）。用户端「我的订单」要另开 `/orders/me`，
  用 token 认人，并且只能看自己的单。
- 订单**只能改收货信息**，商品/单价/金额建单后一律不可改。它们已经写进明细快照，
  改了就变成「同一张订单两种说法」；要改只能作废重开。
- 订单的 `completed` 是终态，**不能退款**。已签收的退款属于售后（退货入库、可能算折旧），
  真要做，应该单开售后单，而不是在订单上点一下。
- 后台补录订单时**允许挂已下架商品**：下架只是前台不可见，历史成交仍然成立；
  真正拦的是「库存不够」和「SKU 不属于这个商品」。
- 区划**只有三级**（省 / 市 / 区），不含街道和社区。再往下对收货地址没有意义，
  数据量却会从三千条涨到六十万条。真要支持街道，`MAX_LEVEL` 和层级校验要一起改。
- 区划的 `code`（行政区划代码）**允许为空**：一些开发区/新区没有标准 6 位代码，卡死会让运营建不了。
  填了就必须唯一，因为它是对接物流、发票、统计时的天然主键。
- 示例数据灌了 **34 个省级 + 91 个市 + 442 个区县，共 567 条**（直辖市到区、台港澳到市级）。
  真实项目应该整包导入 GB/T 2260 全量数据（约 3200 条），页面本身是按任意规模设计的 ——
  一次拉整棵树在前端过滤，几千条在现代浏览器里毫无压力。
  数据量大时页面会很长，右上角「全部收起」可一键折到只留省级，搜索框按名称或代码过滤。
- 区划列表页的搜索也是**前端过滤**（一次拉整棵树），理由和分类一样：保住树形，
  否则后端分页会把区筛成一片没有父行的散行。
- 分类列表页的搜索和状态筛选是**前端过滤**（一次拉整棵树），不是后端分页查询。
  分类量级就几十个，前端过滤反而能保住树形结构 —— 后端分页会把子类筛成一片没有父行的散行。
- 展示位是白名单（`home` / `category`），加新位置要改 `banner_service.POSITIONS` —— 这是故意的，
  否则运营把 `home` 拼成 `homo` 那张图会"凭空消失"，排查起来很费时间。
- `start_at` / `end_at` 存的是**无时区本地时间**，判断用的是 `datetime.now()`。
  当前数据库服务器和应用都在 UTC+8，一致；以后把服务部署到别的时区，这里要一起改成 UTC。


## 前端工程约定（React 化之后）

### 为什么用 HashRouter，这条不能改

页面路由和接口路径是**同一批字符串**：`/admin/users`、`/goods/12`、`/regions/tree`、`/orders`。
用 BrowserRouter 时直接访问或刷新这些地址，请求先到 FastAPI，返回的是 JSON 而不是页面 ——
看起来就是"刷新白屏"。HashRouter 下浏览器只请求 `/`、`/admin/`，路由都在 `#` 后面，永远不会撞。

代价是 URL 里多个 `#`，以及后端不需要（也不能）配 SPA fallback。

### 两个前端的请求层是两份拷贝

`frontend_admin/src/api/client.js` 和 `frontend_web/src/api/client.js` 内容相同。

试过抽到项目根的 `shared/` 让两边用 `@shared` 别名共用，构建直接失败：

```
Rolldown failed to resolve import "axios" from ".../shared/api/client.js"
```

原因很朴素 —— `shared/` 在 vite root 之外，那里没有 `node_modules`，`import axios from "axios"`
这种裸模块名解析不到（Node 的解析算法是从文件所在目录往上找 `node_modules`）。
真要共享，得把依赖提到仓库根做 npm workspace（根 `package.json` + `workspaces`），
对两个体量不大的前端来说，多出来的复杂度不值。

所以：**改一份就改另一份**。两边文件顶部都写了这句提醒。
那个尝试留下的 `shared/` 空壳已经删了 —— 结论记在这儿就够了，不用在项目里留墓碑。

### 页面与接口的分工

| 位置 | 管什么 |
| --- | --- |
| `src/api/index.js` | 接口清单。后台是 `Admin*`（全部要管理员），前台是 `AuthApi / MeApi / ShopApi`（免登录或只操作自己） |
| `src/api/client.js` | axios 实例：注入 token、401 清态跳登录、把后端错误体翻成一句中文 |
| `src/auth/AuthContext.jsx` | 登录态唯一来源；启动时调 `/auth/me` 校准（token 没过期但账号被冻结时不能只信本地缓存） |
| `src/pages/*` | 一个文件一个页面，自己管自己的 loading / 错误 / 分页 |

后台的 `RequireAdmin` 多一道 `role !== "admin"` 的检查；前台没有这道 ——
管理员也能逛商城，要不要拦某个页面是页面自己的事。

### 主题

两个工程各有一份 `theme.js`，token 对齐原来的 CSS 变量（主色 `#ff6b35`、控件高 34）。
从原生版切过来是"同一套设计换了组件库"，不是换了个系统 —— 截图对比时视觉上应该几乎一致。

