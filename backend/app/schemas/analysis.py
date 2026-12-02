"""经营分析的数据结构

一次运行返回的东西分三块，前端也是分三块显示的：
    status/stage/events  进度（角色卡点亮用）
    reports              三个分析师各自的结论
    report_md            综合报告（Markdown 文本，前端按 pre-wrap 渲染）

为什么报告不拆成结构化字段（结论/发现/建议/风险的段落数组）：
    它是给人读的整篇文档，段落之间靠上下文连着。拆成字段再拼回去，
    前端只是多写一层循环，读起来也不会更像文章。要定位到某段就用 Markdown 标题。
"""
from datetime import date as Date
from datetime import datetime
from typing import Literal

from pydantic import Field

from app.schemas.ai_guide import StrictModel

STATUS_VALUES = ("queued", "running", "succeeded", "failed")


class AnalysisRunIn(StrictModel):
    """建一次分析。

    days 与 (start, end) 二选一：只给 days 就是「近 N 天」，
    给日期就按区间。两个都给会被 service 拒掉（区间到底听谁的要说清）。
    """

    days: int | None = Field(default=7, ge=1, le=90)
    start: Date | None = Field(default=None, description="开始日期（含）")
    end: Date | None = Field(default=None, description="结束日期（含）")
    note: str | None = Field(default=None, max_length=200, description="给分析师的一句话背景")
    # rule = 不调模型，用指标拼结论。回归测试靠它跑得动，运营也能拿它省额度
    engine: Literal["auto", "rule"] = Field(default="auto", description="auto=模型分析，rule=规则快速版")


class AnalystCard(StrictModel):
    headline: str = ""
    findings: list[str] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    error: str | None = None


class AnalysisRunBrief(StrictModel):
    """列表用。不带报告正文 —— 20 条报告正文能把列表响应撑到几百 KB"""

    id: str
    status: str
    stage: str
    days: int
    start_at: Date
    end_at: Date
    note: str | None = None
    engine: str = "auto"
    degraded: bool = False
    retry_count: int = 0
    duration_ms: int | None = None
    error: str | None = None
    created_at: datetime
    finished_at: datetime | None = None


class AnalysisRunOut(AnalysisRunBrief):
    """详情用。reports 用宽松的 dict —— 里面是模型输出，字段可能缺项，
    用 AnalystCard 严格校验会让一次正常的降级变成 500。"""

    report_md: str | None = None
    reports: dict = Field(default_factory=dict)
    events: list[dict] = Field(default_factory=list)
    failed_targets: list[str] = Field(default_factory=list)
    metrics: dict | None = None


class AnalysisRunPage(StrictModel):
    total: int
    page: int
    limit: int
    items: list[AnalysisRunBrief]
