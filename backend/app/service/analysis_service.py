"""经营分析的任务生命周期：建任务、后台跑图、轮询结果、历史列表

为什么是「建任务 + 轮询」而不是一个同步接口：
    一次分析 = 3 次并行 LLM + 1 次汇总，正常 20~40 秒，慢的时候能到一分多钟。
    同步接口在 nginx/网关的 30s 超时下必然断，用户看到的是「失败」而报告其实已经跑完了。
    做成任务后，页面能显示每个角色跑到哪一步，关掉页面再回来也能接着看。

为什么状态写库、不用进程内 dict：
    POST 和 GET 可能落在不同 worker 进程。存内存的后果是"明明在跑，点开却 404"。
    写库的代价是每次进度回调一次 UPDATE（一轮 8~10 次），可以忽略。

为什么限制同时最多 2 个在跑：
    这是单人后台，正常不会并发。但不限制的话，用户连点五次就是五个线程、
    二十次模型调用同时打出去，既烧钱又会让每个请求都变慢。
"""
import logging
import threading
import time
from datetime import datetime

from sqlalchemy import func

from app.db.postgres import SessionLocal
from app.models.analysis import BizAnalysisRun, new_run_id
from app.service import analysis_agent_service, analysis_metrics
from app.service.exceptions import BadRequestError, NotFoundError

logger = logging.getLogger(__name__)

STATUS_QUEUED = "queued"
STATUS_RUNNING = "running"
STATUS_SUCCEEDED = "succeeded"
STATUS_FAILED = "failed"

STATUS_LABEL = {
    STATUS_QUEUED: "排队中",
    STATUS_RUNNING: "分析中",
    STATUS_SUCCEEDED: "已完成",
    STATUS_FAILED: "失败",
}

MAX_CONCURRENT = 2          # 同时最多两个任务（含排队）
DEFAULT_LIMIT = 20


# ---------------------------------------------------------------- 序列化

def _brief(run: BizAnalysisRun) -> dict:
    return {
        "id": run.id,
        "status": run.status,
        "stage": run.stage,
        "days": run.days,
        "start_at": run.start_at,
        "end_at": run.end_at,
        "note": run.note,
        "engine": run.engine or "auto",
        "degraded": bool(run.degraded),
        "retry_count": int(run.retry_count or 0),
        "duration_ms": run.duration_ms,
        "error": run.error,
        "created_at": run.created_at,
        "finished_at": run.finished_at,
    }


def _detail(run: BizAnalysisRun) -> dict:
    data = _brief(run)
    data.update({
        "report_md": run.report_md,
        "reports": run.reports_json or {},
        "events": run.events_json or [],
        "failed_targets": run.failed_targets or [],
        "metrics": run.metrics_json,
    })
    return data


# ---------------------------------------------------------------- 建任务

def create(db, admin, days: int | None = 7, start=None, end=None, note: str | None = None,
           engine: str = "auto") -> dict:
    """建一条运行记录并把线程拉起来。接口立刻返回 run_id，报告靠轮询拿"""
    try:
        range_start, range_end = analysis_metrics.resolve_range(days, start, end)
    except ValueError as exc:
        raise BadRequestError(str(exc)) from exc

    busy = int(
        db.query(func.count(BizAnalysisRun.id))
        .filter(BizAnalysisRun.status.in_((STATUS_QUEUED, STATUS_RUNNING)))
        .scalar() or 0
    )
    if busy >= MAX_CONCURRENT:
        raise BadRequestError("已有分析在跑，等它结束再开新的（一轮大约半分钟）。")

    engine = "rule" if engine == "rule" else "auto"
    run = BizAnalysisRun(
        id=new_run_id(),
        days=(range_end - range_start).days + 1,
        start_at=range_start,
        end_at=range_end,
        status=STATUS_QUEUED,
        stage=STATUS_QUEUED,
        engine=engine,
        note=(note or "").strip()[:200] or None,
        admin_id=getattr(admin, "id", None),
        reports_json={},
        events_json=[],
        retry_count=0,
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    _spawn(run.id, engine)
    logger.info("经营分析任务已创建 %s（%s ~ %s，engine=%s）",
                run.id, range_start, range_end, engine)
    return _brief(run)


def _spawn(run_id: str, engine: str = "auto") -> None:
    """daemon 线程：进程退出时不必等它跑完（半个报告没意义）"""
    threading.Thread(target=_execute, args=(run_id, engine),
                     name=f"biz-analysis-{run_id[:8]}", daemon=True).start()


# ---------------------------------------------------------------- 后台执行

def _patch(run_id: str, **fields) -> None:
    """用 UPDATE 而不是改 ORM 对象：进度回调与收尾在不同会话里，
    改对象容易把别人刚写的字段覆盖回旧值"""
    session = SessionLocal()
    try:
        session.query(BizAnalysisRun).filter(BizAnalysisRun.id == run_id).update(fields)
        session.commit()
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        logger.warning("经营分析进度写库失败（%s: %s）", type(exc).__name__, exc)
    finally:
        session.close()


def _execute(run_id: str, engine: str = "auto") -> None:
    started = time.monotonic()
    session = SessionLocal()
    try:
        run = session.get(BizAnalysisRun, run_id)
        if run is None:
            logger.warning("经营分析任务 %s 不存在，线程退出", run_id)
            return

        _patch(run_id, status=STATUS_RUNNING, stage="supervisor", events_json=[])

        # 指标一次性查完并落库：后面模型挂了，也能看到"当时的数据长什么样"
        metrics = analysis_metrics.collect(session, run.start_at, run.end_at)
        _patch(run_id, metrics_json=metrics)

        events: list[dict] = []

        def emit(event: dict) -> None:
            # 事件流是"角色卡点亮"的唯一依据：谁在跑、谁跑完了、谁失败了
            events.append(dict(event))
            _patch(run_id, stage=event.get("node") or "running", events_json=list(events))

        result = analysis_agent_service.run(
            metrics, run.start_at, run.end_at, note=run.note or "", emit=emit,
            engine=engine)

        duration = int((time.monotonic() - started) * 1000)
        _patch(run_id,
               status=STATUS_SUCCEEDED,
               stage="reporter",
               report_md=result["report"],
               reports_json=result["reports"],
               failed_targets=result["failed_targets"],
               retry_count=result["retry_count"],
               degraded=result["degraded"],
               duration_ms=duration,
               finished_at=datetime.now())
        logger.info("经营分析完成 %s（%sms，降级=%s）", run_id, duration, result["degraded"])
    except Exception as exc:  # noqa: BLE001
        # 整图失败才走这里：单个角色失败由 critic/retry 在图内处理，不会冒到这一层
        logger.warning("经营分析失败 %s（%s: %s）", run_id, type(exc).__name__, exc,
                       exc_info=True)
        _patch(run_id,
               status=STATUS_FAILED,
               stage="failed",
               error=f"{type(exc).__name__}: {exc}"[:500],
               duration_ms=int((time.monotonic() - started) * 1000),
               finished_at=datetime.now())
    finally:
        session.close()


# ---------------------------------------------------------------- 查询

def detail(db, run_id: str) -> dict:
    run = db.get(BizAnalysisRun, run_id)
    if run is None:
        raise NotFoundError("没有这次分析记录")
    return _detail(run)


def list_runs(db, page: int = 1, limit: int = DEFAULT_LIMIT) -> dict:
    page = max(1, int(page or 1))
    limit = min(max(1, int(limit or DEFAULT_LIMIT)), 50)
    query = db.query(BizAnalysisRun).order_by(BizAnalysisRun.created_at.desc())
    total = int(query.count())
    rows = query.offset((page - 1) * limit).limit(limit).all()
    return {"total": total, "page": page, "limit": limit,
            "items": [_brief(r) for r in rows]}


def latest(db) -> dict | None:
    """最近一次成功的分析。页面首次进入时直接回填，不用先看一张空表"""
    run = (db.query(BizAnalysisRun)
           .filter(BizAnalysisRun.status == STATUS_SUCCEEDED)
           .order_by(BizAnalysisRun.finished_at.desc()).first())
    return _detail(run) if run else None
