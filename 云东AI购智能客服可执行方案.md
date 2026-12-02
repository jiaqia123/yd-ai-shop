# 云东AI购智能客服可执行方案

> 版本：V1.2 · 2026-10-22
> 状态：**已实施并验收**。首期五个阶段落地后按需求改为**多智能体**，回归 483 项全绿；差异见第 13 节。
> 技术路线：LangGraph（路由 + 8 个专职节点，其中 3 个带工具循环）+ Milvus RAG（客服话术）+ 通义 `qwen-plus` + 现有 FastAPI / PostgreSQL / React。
> 首期交付：前台在线客服浮层（AI 应答、可转人工）+ 后台坐席工作台（管理员接管）+ 话术知识库。

## 1. 目标与范围

**做**：

- 前台全站右下角「客服」按钮打开在线客服浮层（替换现有 `FloatingAssist.jsx` 里的占位 Modal）。
- AI 用**客服话术知识库**回答政策/流程类问题（退货、退款、运费、发票、尺码、保修等），回答带出处。
- 能查**当前用户自己的订单**（"我的快递到哪了"），直接引用订单号与状态，不靠模型编。
- 用户说「人工」或点按钮 → 转人工，进入排队；管理员在后台接入后双向对话。
- 后台新增两个页面：**坐席工作台**、**知识库管理**。

**不做**（本期）：多坐席分配/工单流转、客服质检、图片/文件消息、主动外呼、跨天会话恢复、AI 自动退款。

**关键边界**：AI 只读不写。查订单可以，改地址、退款、取消订单一律引导用户自助或转人工 —— 客服话术里写的规则，程序里不能真执行。

## 2. 现状核对（已实测，不是假设）

| 项 | 结论 | 用法 |
| --- | --- | --- |
| Milvus | `milvus-standalone v2.5.4` 已跑，19530 可连，现有 `text_demo` 集合 | 新建独立集合 `yd_cs_kb`，不动 `text_demo` |
| pymilvus | `3.0.2`，ORM 风格 API 已废弃告警 | 统一用 `MilvusClient` |
| 向量化 | `text-embedding-v4` / `-v3` 经业务空间域名均 200，`dimensions=1024` | 用 v4，1024 维 |
| 依赖 | `pymilvus` `langgraph` `dashscope` `jieba` 都在 | **本期不需要装新包** |
| 会话模型 | `ai_guide` schema 已有 `ai_guide_sessions / ai_guide_operations` | 客服**另建 `cs` schema**，不混用（导购字段语义完全不同） |
| 检查点 | `guide_agent_service.open_checkpointer()` 已支持 postgres→sqlite→memory 降级 | 客服图直接复用这个函数 |
| 客服按钮 | `FloatingAssist.jsx` 已有按钮 + `VITE_CUSTOMER_SERVICE_URL` 占位 | 保留按钮，把 Modal 换成抽屉面板 |
| 订单查询 | `order_service.list_mine / get_mine / count_by_status` 可直接调 | 客服工具只读复用，不改订单服务 |

> 注意：`kb_service.py` 是**导购的 BM25 商品卖点检索**，与客服话术是两套东西，不要合并。客服走 Milvus 语义检索。

## 3. 架构

```
用户 ──► 客服浮层 ──► POST /api/cs/sessions/{id}/messages
                              │
                              ▼
                    ┌─────────────────────┐
                    │ route（LLM 意图路由）│  无工具循环，只分类 + 改写问句
                    └──────────┬──────────┘
      ┌──────────┬──────────┬──┴───────┬──────────┬──────────┬─────────┐
      ▼          ▼          ▼          ▼          ▼          ▼         ▼
   policy     order     goods_faq   account  after_sales  clarify  chitchat / human
  固定检索   固定查库   ReAct 工具   ReAct 工具  ReAct 工具  单次 LLM   单次 LLM / 工单
      └──────────┴──────────┴──────────┴──────────┴──────────┴─────────┘
                              │
                              ▼
                     消息落库 cs_messages（meta 记 intent / agent / citations / tools_used）
                              │
              ┌───────────────┴───────────────┐
              ▼                               ▼
      前台 2s 轮询增量                管理员后台轮询队列 + 工单摘要
```

八个节点一一对应八种意图，**没有「统一 answer 节点」**：每个智能体自己负责组织最终回复，
否则路由完还要再走一次通用生成，等于把智能体已经拿到的结论重新猜一遍。

### 节点职责

| 节点 | 有智能体代码 | 工具 / 数据 | 谁决定 |
| --- | --- | --- | --- |
| `route` | 部分：LLM 分类 | 无 | 选哪个节点 + 改写检索问句 |
| `goods_faq` | 是（ReAct） | `search_goods` / `goods_detail` / `search_faq` | 搜什么词、要不要看详情、要不要再搜 |
| `account` | 是（ReAct） | `my_profile` / `my_addresses` / `search_faq` | 查哪项、要不要补查 |
| `after_sales` | 是（ReAct） | `my_orders` / `order_detail` / `search_faq` | 先看哪单、要不要看明细、什么时候收尾 |
| `order` | 否：固定查询 + 单次 LLM | 代码预查订单事实 | 只决定怎么组织语言 |
| `policy_faq` | 否：固定检索 + 单次 LLM | 代码预检索 top4 | 只决定怎么组织语言 |
| `clarify` | 否：单次 LLM | 无 | 决定怎么追问 |
| `chitchat` | 否：单次 LLM | 无 | 决定闲聊措辞 |
| `human` | 模型只写摘要 | 代码转人工 + 建工单 | 摘要内容；转人工由代码执行 |

### 工具的安全边界（`app/service/cs_tools.py`）

工具用**闭包**绑定当前 `user_id`，函数签名里没有 `user_id` 这个参数 ——
模型无法通过编造一个 id 去查别人的订单，越权在类型层面就不成立。
工具内部自己开 `SessionLocal`，异常一律降级成一句中文提示（工具挂了不该让整轮对话崩）。

### 意图分类（`route` 节点）

`qwen-plus` + `with_structured_output`，八种意图：
`policy / order / after_sales / product / account / chitchat / human / clarify`。
判定优先级 `human > after_sales > order > account > policy > product > chitchat > clarify`：
同一句既像订单又像售后时，看用户是「要查」还是「要解决」——
「我买的鞋到哪了」是 order，「我买的鞋一直不发货，帮我催一下」是 after_sales。

模型报错时退回关键词规则，宁可分类粗一点也不要 500。

### 兜底策略

- 检索最高分 `< 0.35` → 「这个问题我拿不准」+ 建议转人工，不硬编答案。
- 连续 **2 轮** 未命中 → 自动转人工并建工单。
- ReAct 节点**一次都没调工具** → 带「必须先查工具」的提示重跑一次；仍不调就照发，不死循环。
- 模型调用异常 → 回固定话术 + 转人工（不抛 500，客服场景不能白屏）。

## 4. Milvus 设计

**集合 `yd_cs_kb`**（`MilvusClient.create_collection`，别名 `default`）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | VARCHAR(64) PK | `md5(doc + "#" + section)`，天然幂等 |
| `doc` | VARCHAR(128) | 文件名，如 `退换货政策.md` |
| `section` | VARCHAR(256) | 小节标题，如 `七天无理由` |
| `content` | VARCHAR(2048) | chunk 正文（含标题前缀） |
| `tags` | VARCHAR(256) | 逗号分隔，粗筛用（`退货,运费`） |
| `vector` | FLOAT_VECTOR(1024) | `text-embedding-v4` |

- 索引：`HNSW`，`metric_type=COSINE`，`M=16`，`efConstruction=200`，`ef=64`。
- 检索：`topK=4`，返回 `distance`（COSINE 相似度，越高越像）。
- 写入：先 `upsert` 再按 `id` 去重；`--rebuild` 时 `drop_collection` 重建。

**切分规则**（`scripts/ingest_cs_kb.py`）

1. 按 `##` / `###` 标题切，每节一个 chunk；标题层级并入正文前缀（`{doc}｜{section}`），显著提升召回。
2. 单节超 500 字按句号二次切，相邻 chunk 重叠 80 字。
3. 少于 20 字的节丢弃（多半是目录残留）。
4. 嵌入批量 10 条/请求（DashScope 单次上限），失败重试 2 次。

**知识库文档**（`backend/data/documents/*.md`，首批 8 篇）

| 文件 | 覆盖问题 |
| --- | --- |
| `退换货政策.md` | 七天无理由、拆封影响、退货运费谁承担、换货流程 |
| `退款到账时效.md` | 退款路径、各支付方式到账时间、原路退回 |
| `配送与运费.md` | 包邮门槛、偏远地区、发货时效、物流查询 |
| `发票与开票.md` | 支持类型、开票时间、改开红冲 |
| `尺码与选型.md` | 鞋服尺码对照、偏大偏小、如何量 |
| `商品保养与保修.md` | 洗护、电器保修期、非保修情形 |
| `账户与优惠券.md` | 注册登录、密码找回、优惠券规则与叠加 |
| `客服服务说明.md` | 服务时间 9:00–21:00、热线、转人工规则、投诉渠道 |

> 文档是纯 markdown，运营可直接改；改完跑一次 ingest 即可生效，无需发版。

## 5. 数据表（`cs` schema）

```sql
cs_sessions   id(uuid) user_id(null) guest_hash status assignee_id
              last_msg_at unread_user unread_admin miss_streak transfer_reason closed_at created_at
cs_messages   id(bigserial) session_id role content meta(jsonb) created_at
cs_tickets    id(uuid) session_id summary intent status created_at closed_at
```

- `status`：`ai` | `waiting` | `human` | `closed`
- `role`：`user` | `assistant` | `agent`（人工） | `system`
- `meta`：`{intent, agent, agent_label, citations:[{doc,section,score}], tools_used:[...], suggest_handoff}`
- 工单由**代码**在转人工时创建；同一会话只有一张 `open` 工单，会话结束时一起关闭。
- 索引：`(session_id, id)`、`(status, last_msg_at)`

**会话复用规则**：同一身份（登录用户按 `user_id`，游客按 cookie `yd_cs_guest`）存在未 `closed` 会话就复用，否则新建。点「新咨询」前必须先结束当前会话 —— 与参考截图行为一致。

**状态机**

```
ai ──用户点转人工 / 说"人工" / 连续2轮未命中──► waiting
waiting ──管理员点「接入」──► human
human ──用户或管理员点「结束」──► closed
closed ──用户点「新咨询」──► 新建 ai 会话
```

**硬规则：`waiting` 与 `human` 状态下 AI 不再自动回复。** 否则排队时 AI 抢答，坐席接入后还会继续插嘴。

## 6. 接口

**前台**（`app/router/comment/cs.py`，游客可用，复用 `ai_guide.verify_origin`）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/cs/sessions` | 建/复用会话，返回 `{session_id, status, messages[]}` |
| GET | `/api/cs/sessions/{id}` | 全量（消息 + 状态 + 接待人 + 是否在线） |
| POST | `/api/cs/sessions/{id}/messages` | 发消息，返回 `{messages[], status, intent, citations[]}` |
| GET | `/api/cs/sessions/{id}/poll?after=<id>` | 增量轮询（2s） |
| POST | `/api/cs/sessions/{id}/handoff` | 主动转人工 |
| POST | `/api/cs/sessions/{id}/close` | 结束会话 |

**后台**（`app/router/admin/cs.py`，`require_admin`）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/admin/cs/sessions?status=waiting` | 队列 / 已接入 / 已结束（分页 + 关键词） |
| GET | `/admin/cs/sessions/{id}` | 会话详情（用户信息 + 订单摘要 + 意图轨迹） |
| POST | `/admin/cs/sessions/{id}/claim` | 接入（`waiting → human`，写 `assignee_id`） |
| POST | `/admin/cs/sessions/{id}/messages` | 坐席回复 |
| POST | `/admin/cs/sessions/{id}/close` | 结束 |
| GET | `/admin/cs/kb/docs` | 文档列表 + chunk 数 + 更新时间 |
| POST | `/admin/cs/kb/ingest` | 重建索引（后台任务，返回统计） |
| POST | `/admin/cs/kb/search` | 检索测试（输入问题，看 top4 与分数） |

## 7. 前端

### 前台：`CustomerService.jsx`（抽屉）

- 右侧 `Drawer` 宽 400，`FloatingAssist` 里那个 Modal 直接换掉。
- 头部：`在线客服 · <状态>`，未读红点。
- 进面板先渲染**最近订单卡**（最多 2 张，`待付款/待发货` 标签 + 金额 + 「去支付/查看订单」），与截图一致 —— 客服场景十有八九是问订单，先给上下文省一轮问答。
- 气泡：用户红底右对齐，AI 浅底左对齐，人工消息带「人工客服」标签。
- 底部：输入框 + 发送；`waiting` 时禁用输入并显示「已转接人工客服，请稍候…您可以继续留言」；`closed` 时输入框换成红色「新咨询」按钮。
- 页脚：「服务时间 9:00–21:00 · 热线 400-000-8888」。
- 轮询 2s，页面隐藏（`document.hidden`）时暂停，可见时立即补拉一次。
- 点击「人工」后气泡显示「已为您转接人工客服…」，不重新建会话。

### 后台：两个新页面

- `/#/service` **坐席工作台**：左侧「待接入 N / 已接入 N」两段列表（显示用户名 + 最后一句 + 等待时长，超 3 分钟标红），右侧对话流 + 顶部会话摘要（用户、订单号、AI 意图轨迹）+ 右上「结束会话」二次确认。
- `/#/knowledge` **知识库管理**：文档表格（文件名 / 章节数 / chunk 数 / 更新时间）+「重建索引」按钮（进度 + 结果统计）+「检索测试」（输入问题看命中小节与相似度，低于阈值标黄）。

## 8. 新增与修改文件

**新增**

```
backend/data/documents/*.md                     8 篇客服话术（运营可改）
backend/app/models/customer_service.py          CsSession / CsMessage / CsTicket
backend/app/schemas/customer_service.py         CsMessageIn / CsSessionOut
backend/app/service/cs_kb_service.py            Milvus 建集合/写入/检索（不 import fastapi）
backend/app/service/cs_agent_service.py         多智能体图：route + 8 个节点
backend/app/service/cs_tools.py                 三个 ReAct 智能体的工具（闭包绑 user_id）
backend/app/service/cs_service.py               会话生命周期、状态机、消息落库
backend/app/router/comment/cs.py                前台 6 个接口
backend/app/router/admin/cs.py                  后台 6 个接口
backend/scripts/ingest_cs_kb.py                 文档 → chunk → 向量 → Milvus（支持 --rebuild）
backend/scripts/migrate_cs.py                   建 cs schema 与三张表
frontend_web/src/api/customer-service.js        前台接口封装
frontend_web/src/components/customer-service/*  抽屉 + 气泡 + 订单卡 + 样式
frontend_admin/src/pages/ServiceDesk.jsx        坐席工作台
frontend_admin/src/pages/Knowledge.jsx          知识库管理
```

**修改**

```
backend/app/router/comment/__init__.py   注册 cs.router
backend/app/router/admin/__init__.py     注册 cs.router
frontend_web/src/components/FloatingAssist.jsx   Modal → 抽屉
frontend_admin/src/App.jsx               加 /service、/knowledge 路由
frontend_admin/src/layout/AdminLayout.jsx        菜单加「坐席工作台」「知识库」
backend/tests/test_api.py                末尾追加客服用例（不动现有 439 项，后扩到 483 项全绿）
README.md                                补客服模块章节
```

## 9. 实施顺序

| 阶段 | 内容 | 可独立验证 |
| --- | --- | --- |
| 一 | 8 篇话术文档 + `ingest_cs_kb.py` + Milvus 建集合 | 跑 8 个典型问题，`top1` 命中正确小节 |
| 二 | `cs` 表迁移 + `cs_service` 状态机 + 6+6 接口（暂用直答，不接 prompt） | curl 走通建会话→发消息→转人工→接入→结束 |
| 三 | LangGraph 客服图（route/kb/order/handoff/answer）+ 接进发消息接口 | 三类意图不串台；查订单出真实订单号 |
| 四 | 前台抽屉 + 后台两个页面 | 真浏览器两端双开，走完「问政策 → 转人工 → 接管 → 结束 → 新咨询」 |
| 五 | `test_api.py` 补用例 + 全量回归 | 439 + 新增 全绿 |

## 10. 验收清单

- [ ] 8 个话术问题（退货、运费、退款到账、发票、尺码、保修、优惠券、投诉）首条命中正确小节，相似度 ≥ 0.35
- [ ] 「我的快递到哪了」只引用**当前用户自己**的订单，换账号查不到别人订单
- [ ] 「你好」「谢谢」不触发检索，直接回；不出现伪造的「根据《xx 文档》」
- [ ] 说「人工」→ `waiting`；此后 AI 不再回复；后台点接入 → `human`；双方消息 2s 内可见
- [ ] `closed` 后输入框变「新咨询」，点击生成新会话且历史不串
- [ ] 停掉 Milvus / 断开模型，客服仍能回固定话术 + 转人工按钮，页面不白屏
- [ ] `python -u tests/test_api.py` 全绿；两个前端 `npm run build` 通过

## 11. 风险与取舍

| 点 | 取舍 | 何时改 |
| --- | --- | --- |
| 轮询 2s 而非 WebSocket | 单机客服量级够用，省一套连接管理 | 坐席 > 5 人或要「正在输入」时改 WS（只换传输层，状态机不动） |
| 人工=管理员接管 | 本期无坐席角色 | 需要多人排班时给 `users` 加 `agent` 角色 + 分配表 |
| 话术不进 PostgreSQL | 文档改完重跑 ingest 即生效，无需发版 | 需要后台在线编辑时再做 `cs_kb_docs` 表 |
| 商品价格不写进 KB | 价格天天变，写进文档必然过期 | 价格类问题一律走 `order`/`product` 查库 |
| 游客按 cookie 认身份 | 复用导购现成做法 | 需要跨设备续聊时提「登录后历史合并」 |

## 12. 已确认的三件事

1. 客服面板**全站悬浮**（`FloatingAssist` 挂在 `WebLayout` 上，每一页都有）。
2. 服务时间 `9:00–21:00`；**非营业时间转人工只留言排队**，文案换成「已收到您的留言，我们会在下一个服务时段按顺序回复」。
3. 坐席**只有 `admin` 一个账号**，不引入 agent 角色，因此也不存在会话分配。

## 13. 实施记录（与原方案的差异）

| 原方案 | 实际做法 | 原因 |
| --- | --- | --- |
| 复用 `open_checkpointer()` 给客服图加检查点 | **不用检查点**，历史读 `cs_messages`、跨轮状态存 `cs_sessions.miss_streak` | 对话历史界面也要用，图里再存一份必然对不齐；"连续几轮没命中"就是一个整数，落库后重启不丢、运营也能直接看到 |
| `cs` schema 靠 `migrate_cs.py` 建 | 启动时 `CREATE SCHEMA IF NOT EXISTS` + `create_all`，脚本保留 | 与项目「启动即建表」的既有约定一致，新环境少一步手工 |
| 意图分类含 `product` 走话术检索 | 改为 `goods_faq` 智能体：搜商品 / 看详情 / 查话术，自己决定 | 单靠话术答不了「这双鞋多少钱、有没有 42 码」——商品问题必须查库 |
| 一个 `answer` 节点统一生成 | 取消，每个节点自己产出最终回复 | 各节点拿到的结构化事实（订单、商品、话术）差别太大，统一生成等于让它重猜一遍 |
| 转人工后又聊起来 | `waiting`/`human` 期间 AI 完全静默，只落库 | 否则排队时 AI 抢答、坐席接入后还插嘴 |

**实测数据**：8 篇话术 → 43 个片段；11 个典型问题首条命中率 11/11（相似度 0.67–0.83）；无关问题 0.18–0.37，基本落在 0.35 阈值以下。


### 13.1 第二轮：单智能体 → 多智能体（需求变更）

| 变化 | 做法 | 口径 |
| --- | --- | --- |
| 路由 5 类 → 8 类 | `policy / order / after_sales / product / account / chitchat / human / clarify` | 优先级 `human > after_sales > order > account > policy > product > chitchat > clarify` |
| 三个「会调工具」的智能体 | `goods_faq` / `account` / `after_sales`，`create_react_agent` + 闭包工具，最多 4 轮工具 | 工具签名里没有 `user_id`，越权在类型层面不成立 |
| 转人工建工单 | 新增 `cs_tickets`；模型只写 `summary`，写不出来代码按「原因 + 最后一句用户消息」兜底 | 转人工与建单 100% 由代码执行，模型不碰状态 |
| 工具兜底 | 一次都没调工具就带提示重跑一次，仍不调照发 | 售后节点凭常识说「七天无理由」是事故，但死循环更糟 |

**实测（逐个节点打真实模型）**

| 输入 | 路由 | 用到的工具 | 耗时 |
| --- | --- | --- | --- |
| 退货运费谁承担 | policy | —（Milvus top4） | 3.7s |
| 我的快递到哪了 | order | —（代码预查） | 5.0s |
| 我想买一双跑鞋，有推荐吗 | product → goods_faq | `search_goods` | 3.6s |
| 我账户余额还有多少 | account | `my_profile` | 2.4s |
| 我买的外套破了，想退货怎么弄 | after_sales | `my_orders` | 3.8s |
| 你好 | chitchat | — | 1.2s |
| 这个怎么办 | clarify | — | 1.7s |
| 转人工 | human | —（代码建工单） | 1.6s |

回归：`tests/test_api.py` 483 项全绿（客服 44 项，含八个节点分流与工单断言）。
