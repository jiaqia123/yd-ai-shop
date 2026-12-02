"""经营分析运行记录 `biz_analysis_runs`

一次「生成分析」= 一行。存下三份角色结论 + 综合报告 + 当时用的指标快照。

为什么指标快照要落库，而不是只存报告：
    报告里写着"近 30 天成交 ¥29,387"。三个月后再看这条记录，订单表早变了，
    重新查一遍算不出同样的数。快照让这份报告永远自证 —— 当时看到的就是这些数。

为什么状态落库、不放进程内存：
    分析是后台线程跑的，POST 建任务和 GET 查结果可能落在不同 worker。
    存内存的话，用户点开历史会看到 404，或者一直"分析中"。

为什么用 JSONB 存三份结论而不是拆三张表：
    它们是一次运行的附产物，没有独立生命周期、不会被别处引用、也不按角色查询。
    拆表要写三个 join，换来的只是结构更"正规"。要按角色做统计分析时再迁。
"""
from datetime import datetime
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB

from app.db.postgres import Base


def new_run_id() -> str:
    """运行 id 用 uuid4（去掉横线取 32 位，正好放满 String(32)）。
    不用自增 id 对外：那会泄漏"一共分析过多少次"。"""
    return uuid4().hex


class BizAnalysisRun(Base):
    """经营分析的一次运行

    状态机（单向，不回头）：
        queued ──线程取到──▶ running ──图跑完──▶ succeeded
                                    └──异常──▶ failed

    字段说明：
        stage         当前跑到哪个节点（supervisor/analyst_sales/.../reporter）
        events_json   进度事件流 [{node, role, status, ...}]，前端角色卡靠它点亮
        reports_json  三个分析师各自的 {headline, findings, suggestions, risks}
        failed_targets 核验员判定失败的角色（重试后仍失败就留在这里）
        retry_count   用掉的重试次数（0 或 1）
        degraded      是否走了规则降级（没模型/模型不可用）
    """

    __tablename__ = "biz_analysis_runs"

    id = Column(String(32), primary_key=True, default=new_run_id)
    days = Column(Integer, nullable=False, default=7, server_default="7")
    start_at = Column(Date, nullable=False)
    end_at = Column(Date, nullable=False)
    status = Column(String(20), nullable=False, default="queued", server_default="queued", index=True)
    stage = Column(String(30), nullable=False, default="queued", server_default="queued")
    # auto = 有模型就用模型；rule = 强制规则结论（省额度 / 模型不可用时的快速模式）
    engine = Column(String(10), nullable=False, default="auto", server_default="auto")
    note = Column(String(200), nullable=True)

    report_md = Column(Text, nullable=True)
    metrics_json = Column(JSONB, nullable=True)
    reports_json = Column(JSONB, nullable=True)
    events_json = Column(JSONB, nullable=True)
    failed_targets = Column(JSONB, nullable=True)
    retry_count = Column(Integer, nullable=False, default=0, server_default="0")
    degraded = Column(Boolean, nullable=False, default=False, server_default="false")

    duration_ms = Column(Integer, nullable=True)
    admin_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    error = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, server_default=func.now(), index=True)
    finished_at = Column(DateTime, nullable=True)

    # 历史列表按时间倒序翻页，这条索引一次覆盖（status 另有单列索引给"有没有在跑"用）
    __table_args__ = (Index("ix_biz_analysis_status_created", "status", "created_at"),)

    def touch_finished(self) -> None:
        self.finished_at = datetime.now()
