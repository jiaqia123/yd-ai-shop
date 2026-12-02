"""在线客服 · 管理端（/admin/cs/*）

全部 require_admin：坐席就是管理员本人（本期只有 admin 一个账号），
没有 agent 角色，也就不存在「谁能接哪一类会话」的分配问题。

知识库三个接口也放这里：重建索引会重写 Milvus 集合，属于运维动作，
不能让前台碰到。
"""
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import Field

from app.deps import require_admin
from app.schemas.ai_guide import StrictModel
from app.schemas.customer_service import CsAgentMessageIn, CsCloseIn
from app.service import cs_kb_service, cs_service

router = APIRouter(prefix="/admin/cs", tags=["在线客服（后台）"])


class KbSearchIn(StrictModel):
    query: str = Field(min_length=1, max_length=200)
    top_k: int = Field(default=4, ge=1, le=10)
    min_score: float = Field(default=0.0, ge=0, le=1)


@router.get("/stats", summary="坐席台统计")
def stats(_=Depends(require_admin)):
    return cs_service.stats()


@router.get("/sessions", summary="会话列表（待接入 / 人工中 / 已结束）")
def sessions(
    status: Literal["waiting", "human", "closed", "all"] = Query(default="waiting"),
    keyword: str | None = Query(default=None, max_length=50),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    _=Depends(require_admin),
):
    total, items = cs_service.queue(status=status, keyword=keyword, page=page, limit=limit)
    return {"total": total, "items": items, "page": page, "limit": limit}


@router.get("/sessions/{session_id}", summary="会话详情")
def session_detail(session_id: str, _=Depends(require_admin)):
    return cs_service.detail(session_id)


@router.post("/sessions/{session_id}/claim", summary="接入会话")
def claim(session_id: str, admin=Depends(require_admin)):
    return cs_service.claim(session_id, admin)


@router.post("/sessions/{session_id}/messages", summary="坐席回复")
def reply(session_id: str, data: CsAgentMessageIn, admin=Depends(require_admin)):
    return cs_service.agent_send(session_id, admin, data.text)


@router.post("/sessions/{session_id}/close", summary="结束会话")
def close(session_id: str, data: CsCloseIn, admin=Depends(require_admin)):
    return cs_service.close_by_admin(session_id, admin, data.remark)


@router.get("/kb/docs", summary="知识库概况")
def kb_docs(_=Depends(require_admin)):
    return cs_kb_service.stats()


@router.post("/kb/ingest", summary="重建索引")
def kb_ingest(rebuild: bool = Query(default=False), _=Depends(require_admin)):
    """同步执行：43 个 chunk 约 5 秒，前端按钮转圈等结果比「后台任务 + 再查状态」直观。"""
    chunks = cs_kb_service.load_documents()
    cs_kb_service.ensure_collection(drop=rebuild)
    for start in range(0, len(chunks), cs_kb_service.INSERT_BATCH):
        cs_kb_service.upsert(chunks[start:start + cs_kb_service.INSERT_BATCH])
    return {"ingested": len(chunks), "rebuild": rebuild, **cs_kb_service.stats()}


@router.post("/kb/search", summary="检索测试")
def kb_search(data: KbSearchIn, _=Depends(require_admin)):
    rows = cs_kb_service.search(data.query, top_k=data.top_k, min_score=data.min_score)
    return {"query": data.query, "threshold": cs_kb_service.DEFAULT_MIN_SCORE, "items": rows}
