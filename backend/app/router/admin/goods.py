"""商品 · 管理端（/admin/goods/*）

发布、上下架、改、删，全部 require_admin。
前台只读的 `GET /goods`、`GET /goods/{id}` 在 app/router/comment/goods.py。

后台页面：/admin/#/goods

为什么 SKU 不单独开接口：
    SKU 不能脱离商品单独存在（价格库存是"这个商品的某个组合"的属性），
    发布和编辑都是「商品 + 整张 SKU 表」一起提交，后端按规格组合对账。
    单独开放 /skus/{id} 改价，等于绕过了「规格必须属于该分类」的校验。
"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.deps import require_admin
from app.models.users import User
from app.schemas.goods import (
    GoodsCreate,
    GoodsDetail,
    GoodsPage,
    GoodsStatusIn,
    GoodsUpdate,
)
from app.service import goods_service

router = APIRouter(prefix="/admin/goods", tags=["管理端·商品"])


@router.post("", response_model=GoodsDetail, status_code=201, summary="发布商品")
def create_goods(
    data: GoodsCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """分类必须是二级分类；SKU 的规格维度来自该分类配的筛选属性"""
    return goods_service.create(db, data)


@router.get("", response_model=GoodsPage, summary="商品列表")
def list_goods(
    page: int = Query(1, ge=1, description="页码，从 1 开始"),
    limit: int = Query(10, ge=1, le=100, description="每页条数"),
    keyword: str | None = Query(None, description="按商品名模糊搜索"),
    category_id: int | None = Query(None, description="按分类筛；传一级 = 它下面所有二级的商品"),
    is_on_sale: bool | None = Query(None, description="上架状态：true 在售 / false 已下架"),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    total, items = goods_service.list_goods(
        db, page=page, limit=limit, keyword=keyword,
        category_id=category_id, is_on_sale=is_on_sale,
    )
    return GoodsPage(total=total, page=page, limit=limit, items=items)


@router.get("/{goods_id}", response_model=GoodsDetail, summary="商品详情（含 SKU）")
def read_goods(
    goods_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """编辑弹窗要用，比列表多一整张 SKU 表"""
    return goods_service.get_goods(db, goods_id)


@router.post("/{goods_id}/update", response_model=GoodsDetail, summary="修改商品")
def update_goods(
    goods_id: int,
    data: GoodsUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """只改传上来的字段。skus 传了 = 全量对账（同规格保留原销量）"""
    return goods_service.update(db, goods_id, data)


@router.post("/{goods_id}/status", response_model=GoodsDetail, summary="上架 / 下架")
def set_goods_status(
    goods_id: int,
    data: GoodsStatusIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """列表上的开关走这个接口，不用把整包字段回传"""
    return goods_service.set_status(db, goods_id, data.is_on_sale)


@router.post("/{goods_id}/delete", summary="删除商品")
def delete_goods(
    goods_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """连带删掉该商品的所有 SKU（SKU 没有独立生命周期）"""
    return goods_service.remove(db, goods_id)
