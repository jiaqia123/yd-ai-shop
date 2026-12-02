"""收货地址接口（/address/*）

普通用户接口，放 router 根目录（和 users.py、cart.py 平级）：
既不是管理员的，也不是公开数据，而是「登录后操作自己的地址」。

和后台的 /admin/regions 分工：
    /regions/tree        区划数据本身（公开，前台三级联动用）
    /address             收货地址（要登录，只动自己的）

路径里没有 user_id —— 用户编号从 token 解，越权参数在协议层不存在。
写操作全部用 POST 动词式（/update、/delete、/default），和项目其他资源一致。

路由顺序注意：/default 必须声明在 /{address_id} 前面，
否则 GET /address/default 会先匹配到 /{address_id}，"default" 转 int 失败 → 422。
"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.deps import get_current_user
from app.models.users import User
from app.schemas.address import AddressCreate, AddressListOut, AddressOut, AddressUpdate
from app.service import address_service

router = APIRouter(prefix="/address", tags=["收货地址"])


@router.get("", response_model=AddressListOut, summary="我的收货地址列表")
def read_addresses(
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """默认地址排第一个。省市区中文名由后端 JOIN 好一起返回。"""
    return address_service.list_addresses(db, current)


@router.get("/default", response_model=AddressOut | None, summary="我的默认地址")
def read_default_address(
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """结算页用。没有地址时返回 null，不报错 —— 前端据此引导「去新增地址」。"""
    return address_service.get_default_address(db, current)


# /{address_id} 必须排在 /default 之后
@router.get("/{address_id}", response_model=AddressOut, summary="收货地址详情")
def read_address(
    address_id: int,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    return address_service.get_address(db, current, address_id)


@router.post("", response_model=AddressOut, summary="新增收货地址")
def create_address(
    data: AddressCreate,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """校验省市区（存在 + 未停用 + 层级对得上 + 选到最末一级）。

    第一个地址自动成为默认；传 is_default=true 时会先把旧默认取消再设。
    """
    return address_service.create(db, current, data)


@router.post("/{address_id}/update", response_model=AddressOut, summary="修改收货地址")
def update_address(
    address_id: int,
    data: AddressUpdate,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """只提交改过的字段。动了任意一级区划，会把三级重新校验一遍。"""
    return address_service.update(db, current, address_id, data)


@router.post("/{address_id}/default", response_model=AddressOut, summary="设为默认地址")
def set_default_address(
    address_id: int,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """先取消旧默认、再给当前加默认，两步在一个事务里。"""
    return address_service.set_default(db, current, address_id)


@router.post("/{address_id}/delete", summary="删除收货地址")
def delete_address(
    address_id: int,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """删的是默认地址时，自动把最新的一条提为默认。"""
    return address_service.remove(db, current, address_id)
