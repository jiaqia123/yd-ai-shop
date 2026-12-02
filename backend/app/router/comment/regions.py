"""省市区 · 前台只读（GET /regions/tree）

不需要登录。只返回启用中的三级区划，上级停用则整枝都不出现。
下单填地址时的省/市/区三级联动就用它。

管理端（增删改查）在 app/router/admin/regions.py。

用法：GET /regions/tree
"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.schemas.regions import RegionNode
from app.service import region_service

router = APIRouter(prefix="/regions", tags=["省市区（前台）"])


@router.get("/tree", response_model=list[RegionNode], summary="前台区划树")
def public_region_tree(db: Session = Depends(get_db)):
    return region_service.tree(db, only_enabled=True)
