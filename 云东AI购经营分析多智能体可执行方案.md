# 经营分析中心 · LangGraph Supervisor 多智能体（可执行方案 V1.0）

后台新增「经营分析」页：选时间区间 → 点「生成分析」→ 一个规则主管把任务切成三路并行，
三个专业分析师各自用一次 LLM 解读已查好的指标，核验员按规则挑错，失败的重试一次，
最后汇总成一份带数字的报告并落库，可回看历史。

## 0. 边界（先说清楚不做什么）

| 做 | 不做 |
| --- | --- |
| 固定查询 + 专业角色解读，输出结论/建议/风险 | 不让模型自己写 SQL、自己选工具、自己补查数据 |
| 三路并行 fan-out，失败角色定向重试一次 | 不做「reporter 要求 analyst 返工」的多轮协商 |
| 报告落库，支持历史回看 | 不做流式输出、不做多轮追问（要对话走客服那条线） |
| 复用看板既有口径常量 | 不改 `/admin/dashboard` 与 `dashboard_service.overview` |

数据诚实性：项目**没有埋点表**（无 PV/UV），漏斗只做「加购 → 下单 → 支付 → 完成」四段，
不虚构浏览数据。这一点必须在报告页脚注明，否则运营会把它当全链路漏斗看。

## 1. 节点职责（严格按需求表）

| 图节点名 | 中文 | 智能体代码 | 自主决定什么 |
| --- | --- | --- | --- |
| `supervisor` | 分析任务主管 | 否，规则 | 无模型决策。首次派发 sales/funnel/goods 三路；重试时只派 `retry_targets` |
| `analyst_sales` | 销售分析师 | 部分，角色 + 单次 LLM | 依据固定销售指标决定结论与关注点；不能选工具、不能补查 |
| `analyst_funnel` | 漏斗分析师 | 部分，角色 + 单次 LLM | 依据固定漏斗指标判断主要流失环节；不能选工具、不能补查 |
| `analyst_goods` | 商品分析师 | 部分，角色 + 单次 LLM | 依据固定商品/销量/库存数据生成发现；不能选工具、不能补查 |
| `critic` | 数据核验员 | 否，规则 | 按固定规则查缺失：三份是否齐全、是否标 error、关键字段是否为空 |
| `retry` | 失败重试节点 | 否，规则 | 只把失败角色标回 `retry_targets`，`retry_count + 1`，最多一次 |
| `reporter` | 综合报告生成器 | 部分，汇总 + 单次 LLM | 决定如何综合、写结论/建议/风险；不能要求其他角色补查或返工 |

## 2. 图结构（三路并行 + 汇聚）

```python
g = StateGraph(AnalysisState)
g.add_node("supervisor", supervisor_node)
g.add_node("analyst_sales", sales_node)      # 三个 analyst 结构相同，只是指标与提示词不同
g.add_node("analyst_funnel", funnel_node)
g.add_node("analyst_goods", goods_node)
g.add_node("critic", critic_node)
g.add_node("retry", retry_node)
g.add_node("reporter", reporter_node)

g.add_edge(START, "supervisor")
g.add_conditional_edges("supervisor", _dispatch,
                        ["analyst_sales", "analyst_funnel", "analyst_goods", "reporter"])
for n in ANALYSTS:
    g.add_edge(n, "critic")                  # 三路汇聚：critic 等齐才跑
g.add_conditional_edges("critic", _after_critic, ["retry", "reporter"])
g.add_edge("retry", "supervisor")            # 回主管，只重派失败角色
g.add_edge("reporter", END)
```

两条实现硬约束：

1. `_dispatch` **返回列表**（如 `["analyst_sales","analyst_funnel","analyst_goods"]`），
   LangGraph 才会在同一 superstep 并行执行；返回单个字符串就退化成串行。
2. 三个 analyst **各写自己的 state key**（`sales` / `funnel` / `goods`），
   并行写不同 key 不需要 reducer；若都写 `reports` 一个 dict，后写的会覆盖前一个。
   唯一需要累加的是 `retry_count`，用 `Annotated[int, operator.add]`。

## 3. 数据层：三个固定查询（模型只解读，不查询）

新增 `backend/app/service/analysis_metrics.py`，纯 SQL、无 LLM、不进 fastapi：

| 函数 | 返回 |
| --- | --- |
| `sales_metrics(db, start, end)` | GMV、单量、客单价、上期同长度环比、退款单数/金额、逐日趋势（缺日补 0） |
| `funnel_metrics(db, start, end)` | 加购人数（cart）、下单人数（orders.created_at）、支付成功人数（paid_at）、完成订单数；三段转化率 + 最大流失段（**代码算**） |
| `goods_metrics(db, start, end)` | 热销 Top10（按 `OrderItem.name` 快照）、滞销（在售且窗口内 0 销量）、库存告急 SKU（≤5）、分类销售占比 |

复用而不复制：`dashboard_service.VALID_STATUS`、`LOW_STOCK_THRESHOLD`；
金额一律在库里 `SUM` Decimal，出参再转 float（与看板一致，避免 0.01 误差）。

## 4. 状态

```python
class AnalysisState(TypedDict, total=False):
    start: date; end: date; days: int; note: str
    metrics: dict                 # 三个固定查询的结果，进图前一次性查好
    retry_targets: list[str]      # supervisor 据此决定派谁
    retry_count: Annotated[int, operator.add]
    sales: dict; funnel: dict; goods: dict   # 三个 analyst 各自的产出，互不覆盖
    failed_targets: list[str]     # critic 写入
    report: str                   # reporter 写 Markdown
    stage: str                    # 供前端显示「正在跑漏斗分析师」
```

## 5. 接口（全部 `require_admin`，放 `router/admin/analysis.py`）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/admin/analysis/runs` | body `{days?:int, start?, end?, note?}` → `201 {run_id, status:"queued"}` |
| GET | `/admin/analysis/runs/{run_id}` | 状态 + `stage` + 三份角色结论 + `report` |
| GET | `/admin/analysis/runs` | 历史列表（分页，倒序） |

**必须异步**：4 次 LLM（3 并行 + 1 汇总）约 20–60s，同步接口会撞网关超时。
用 `threading.Thread` + 线程内独立 `SessionLocal`，状态落库不落内存 ——
多 worker 下 POST 和 GET 可能落在不同进程，存内存会读到 404。

`status`: `queued → running → succeeded / failed`；`stage` 写当前节点名，前端进度条/角色卡直接用它。

## 6. 落库

`backend/app/models/analysis.py` → 表 `biz_analysis_runs`：

```
id, days, start_at, end_at, status, stage, note,
report_md, metrics_json, reports_json,    # 报告 + 三份角色结论 + 原始指标快照
failed_targets, retry_count, duration_ms,
admin_id, error, created_at
```

启动时 `create_all` 会自动建（与客服 `cs_*` 一致，另附 `scripts/migrate_analysis.py` 兜底）。

## 7. 前端（frontend_admin）

| 改动 | 文件 |
| --- | --- |
| 新页面 | `src/pages/Analysis.jsx` + `analysis.css` |
| 路由 | `App.jsx` 加 `/analysis` |
| 菜单 | `layout/AdminLayout.jsx` NAV 加「经营分析」（`LineChartOutlined`） |
| 接口 | `src/api/index.js` 加 `AnalysisApi.{create, detail, list}` |

页面结构：顶部 RangePicker（7/30/自定义）+ 备注输入 + 生成按钮；
中部四张角色卡（主管/销售/漏斗/商品），卡上显示 `stage` 与一句话结论；
底部报告区用 `white-space: pre-wrap` 直接渲染 Markdown 文本 —— **不新增 markdown 依赖**；
右侧历史 run 列表，点一条回填报告。轮询 1.5s，进终态停止。

## 8. 降级与失败

| 场景 | 行为 |
| --- | --- |
| 无 `DASHSCOPE_API_KEY` 或 `ANALYSIS_LLM=off` | 每个 analyst 调 `_rule_report()`：用指标直接拼结论句 → 回归测试不连外网也能跑 |
| 单个 analyst LLM 异常 | 该角色记 `error`，`critic` 判失败 → `retry` 重跑一次 → 仍失败则 reporter 在报告里注明「销售分析缺失」 |
| 指标查询报错 | 该角色 `error="数据查询失败: ..."`，不让整轮 500 |
| 整图异常 | `run.status=failed` + `error`，页面给「重新生成」按钮 |
| 数据为空（新库） | 报告照出，结论写「该区间无成交」，不许编造趋势 |

## 9. 测试（`backend/tests/test_api.py` 追加）

1. 未登录 POST → 401；普通用户 → 403。
2. `ANALYSIS_LLM=off` 建 run → 轮询到 `succeeded`，`report_md` 含「销售」「漏斗」「商品」三节。
3. `reports_json` 三个 key 齐全，`failed_targets` 为空。
4. 造一个 `retry_targets` 场景（monkeypatch 让 funnel 首次抛错）→ `retry_count == 1` 且最终成功。
5. 历史列表按时间倒序、分页正常。
6. 区间非法（start > end / days 越界）→ 400/422。

## 10. 实施顺序

- [x] 1. `analysis_metrics.py` 三个查询 + 直接连库断言口径（复用看板常量）
- [x] 2. `analysis_prompts.py`（sales/funnel/goods/reporter 四份）+ `analysis_agent_service.py` 图 + `_rule_report` 降级
- [x] 3. `models/analysis.py`、`schemas/analysis.py`、`analysis_service.py`（建 run / 后台线程 / 轮询 / 历史）、`router/admin/analysis.py` 并在 `admin/__init__.py` 注册
- [x] 4. 前端页面 + 菜单 + 路由 + `AnalysisApi`，`npm run build`
- [x] 5. 回归全绿（503 项 + 图单测 15 项）、README 增加「经营分析中心」章节

## 11. 与客服多智能体的区别（别混成一套设计）

| | 客服（`cs_agent_service`） | 经营分析（本方案） |
| --- | --- | --- |
| 主管 | LLM 分类，一个请求只走一条分支 | 规则派发，一个请求走三条并行分支 |
| 自主权 | 商品/账户/售后会自己循环调工具 | 全部不调工具，数据由代码先查好 |
| 质量兜底 | 未调工具重跑一次 | 核验员规则校验 + 失败角色定向重试 |
| 产物 | 一条聊天回复 | 一份落库报告 |

## 12. 风险

- **并行 fan-out 支持**：需 langgraph ≥ 0.2（项目已 1.x，满足）。
- **后台线程**：uvicorn 单进程可靠；多 worker 下靠「状态落库」而不是进程内 dict。
- **演示数据太薄**：测试库订单少，报告容易全是「无成交」，先在环境里跑 `scripts/seed_dashboard_demo.py`。
- **成本**：一轮 4 次 `qwen-plus`，约 3k token 量级；报告不缓存，同区间重复生成会重复花钱（可后加区间级缓存）。

## 13. 实施记录（2026-10-22）

已按本方案落地，与方案有两处**有意偏离**，都是为了数据诚实：

1. **漏斗改成订单履约链路**（下单 → 支付 → 成交 → 完成）。
   原计划的「加购 → 下单」不可用：`cart` 行在下单成功时就被删掉（`order_service.create_pending_in_transaction`），
   于是「加购人数」会小于「下单人数」，漏斗倒挂。加购/收藏降级为`intent` 意向指标，不参与转化率。
2. **支付段取「paid_at 非空 或 状态已过付款关」的并集**。
   只按 `paid_at` 数在演示数据上会得到「支付 7 单 < 成交 26 单」—— 那些单是直接置成待发货的。
   业务上状态进到待发货及以后一定已付过款，取并集才是同一 cohort 的真实支付量。

新增的两样东西（方案里没有）：

- **`engine` 字段 / 「快速模式」开关**：`rule` 时不调模型，直接由指标拼结论。
  它同时解决了两件事 —— 运营想省额度，以及回归测试不能连外网。
- **`events_json` 进度事件流**：一轮 8~10 条（`{node, role, status}`），前端角色卡靠它点亮。
  没有它，40 秒的等待就只有一个转圈。

落地后的文件清单：

```
backend/app/service/analysis_metrics.py        三个固定查询 + 区间解析（无 LLM）
backend/app/service/analysis_agent_service.py  LangGraph 图：7 节点、规则降级、进度回调
backend/app/service/analysis_service.py        任务生命周期：建 run / 后台线程 / 轮询 / 历史
backend/app/utils/analysis_prompts.py          4 份提示词（三分析师 + 汇总）
backend/app/models/analysis.py                 biz_analysis_runs（20 列，public schema）
backend/app/schemas/analysis.py                请求/详情/列表结构
backend/app/router/admin/analysis.py           3 个端点（+ /latest），全部 require_admin
backend/scripts/migrate_analysis.py            幂等建表
backend/tests/test_analysis_graph.py           图的 15 项离线断言（并行/重试/缺项）
frontend_admin/src/pages/Analysis.jsx(+css)    页面：角色卡 / 报告 / 历史 / 快速模式
```

验证结果：

| 项 | 结果 |
| --- | --- |
| 接口回归 `tests/test_api.py` | **503 项全绿**（新增 20 项） |
| 图单测 `tests/test_analysis_graph.py` | **15/15 通过** |
| 真实模型一轮（qwen-plus） | 成功，41 秒，三份结论 + 报告全部结构化返回，无降级 |
| 规则模式一轮 | 2.8 秒，报告结构完整 |
| 页面 | 无头 Chrome 截图核对：四张角色卡、事件胶囊、报告表格、历史列表均正常 |
