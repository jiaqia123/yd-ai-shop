"""经营分析接口（/admin/analysis）

三个端点，全部 require_admin —— 经营数据连店员都不该随便看，只有运营负责人。

    POST /admin/analysis/runs          建任务，立刻返回 run_id（分析在后台线程跑）
    GET  /admin/analysis/runs          历史列表（不含报告正文）
    GET  /admin/analysis/runs/latest   最近一次成功的分析（页面首次进入直接回填）
    GET  /admin/analysis/runs/{id}     单次详情：进度事件 + 三份角色结论 + 报告

`/latest` 必须声明在 `/{run_id}` 之前：FastAPI 按声明顺序匹配，
放后面的话 "latest" 会被当成 run_id 去查库，永远 404。
"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.deps import require_admin
from app.models.users import User
from app.schemas.analysis import AnalysisRunIn, AnalysisRunOut, AnalysisRunPage, AnalysisRunBrief
from app.service import analysis_service

router = APIRouter(prefix="/admin/analysis", tags=["管理端·经营分析"])


@router.post("/runs", response_model=AnalysisRunBrief, status_code=201,
             summary="发起一次经营分析")
def create_run(
    payload: AnalysisRunIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """`days` 与 `start/end` 二选一。返回体是任务的当前快照（status=queued），
    真正的报告要轮询 `/runs/{id}` 拿。"""
    return analysis_service.create(
        db, admin, days=payload.days, start=payload.start, end=payload.end,
        note=payload.note, engine=payload.engine)


@router.get("/runs", response_model=AnalysisRunPage, summary="分析历史")
def list_runs(
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=50),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    return analysis_service.list_runs(db, page=page, limit=limit)


@router.get("/runs/latest", response_model=AnalysisRunOut | None, summary="最近一次成功的分析")
def latest_run(
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    return analysis_service.latest(db)


@router.get("/runs/{run_id}", response_model=AnalysisRunOut, summary="单次分析详情")
def run_detail(
    run_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    return analysis_service.detail(db, run_id)
