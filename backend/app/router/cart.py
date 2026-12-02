"""购物车接口（/cart/*）

按路由层的目录约定，这属于**普通用户接口**：它既不是管理员的，也不是"谁都能看"的公开数据，
而是"登录后操作自己"，所以放在 router 根目录，和 users.py 平级。

三个和后台接口明显不同的地方：

1. **全部要登录**（`get_current_user`），没有 require_admin，也没有公开版本。
2. **路径里没有 user_id**。用户编号从 token 解，前端传不了别人的。
   这是"接参：规格、数量、用户编号、商品编号"落地时的关键改动 ——
   user_id 一旦变成请求参数，传别人的 id 就能往别人购物车里塞东西。
3. 改数量 / 删除都是 POST 动词式接口，和项目其他资源保持一致
   （`POST /{id}/update`、`POST /{id}/delete`），不用 PATCH/DELETE。
"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.deps import get_current_user
from app.models.users import User
from app.schemas.cart import CartAdd, CartAddOut, CartCountOut, CartOut, CartUpdate
from app.service import cart_service

router = APIRouter(prefix="/cart", tags=["购物车"])


@router.post("", response_model=CartAddOut, summary="加入购物车")
def add_to_cart(
    data: CartAdd,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """商品在下（且上架）→ 规格属于该商品 → 库存够（算上已加的数量）→ 入表

    同规格重复加购是**累加**，不会多出一行。
    返回那一行 + 最新角标数，前端加完不用再问一次 /cart/count。
    """
    return cart_service.add(db, current, data)


@router.get("", response_model=CartOut, summary="购物车列表")
def read_cart(
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """关联商品表和 SKU 表一次取完。

    商品被下架 / 删除、分类被停用、库存变少时，那一行照常返回，
    但 is_valid=False 且带 invalid_reason，并且不计入合计。
    """
    return cart_service.list_cart(db, current)


# /count 必须声明在 /{cart_id} 一类路由之前（这里没有 GET /{cart_id}，先留着顺序以防以后加）
@router.get("/count", response_model=CartCountOut, summary="购物车角标数量")
def read_cart_count(
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """顶栏小红点用：只数行数，不数件数"""
    return CartCountOut(count=cart_service.count(db, current.id))


@router.post("/{cart_id}/update", response_model=CartAddOut, summary="修改数量")
def update_cart_quantity(
    cart_id: int,
    data: CartUpdate,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """quantity 是**目标值**不是增量；超过库存直接 400"""
    return cart_service.update_quantity(db, current, cart_id, data.quantity)


@router.post("/{cart_id}/delete", summary="移出购物车")
def delete_cart_item(
    cart_id: int,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """只能删自己的；别人的 id 一律 404（不暴露"这一行存在但不是你的"）"""
    return cart_service.remove(db, current, cart_id)


@router.post("/clear", summary="清空购物车")
def clear_cart(
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    return cart_service.clear(db, current)
