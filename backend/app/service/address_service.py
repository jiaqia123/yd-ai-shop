"""收货地址的业务规则

用户列的四个知识点，逐条落地：

知识点 1「新增接口需要先去写一个地区查询的接口」
    → 区划接口早就有：`GET /regions/tree`（前台只返回启用的）。
      地址这一层不重复做区划查询，只负责校验传上来的 id。

知识点 2「新增 / 修改都要校验传递的区域相关 id 是否存在、是否禁用」
    → `_check_regions()` 一条路走完，新增和修改共用：
        存在 + 未禁用 + 层级对得上（市挂在省下、区挂在市或省下）。
      只判「存在」是不够的：广东省 + 杭州市 这种组合两个 id 都真实存在，
      拼出来的地址却是全国哪个快递都送不到的地方。

知识点 3「判断当前需要设置默认，1 把之前的默认取消，2 再给当前加默认」
    → `_clear_default()` 先取消、`flush()` 之后再设新默认。
      这个顺序不是风格问题：数据库上有 `(user_id) WHERE is_default` 的部分唯一索引，
      两条 UPDATE 如果被攒到同一次 flush 里，执行顺序不保证 ——
      先给新的加默认就会撞唯一键，直接 500。

知识点 4「收货地址查询，可以多表关联，也可以查询后遍历把区域 id 改成中文」
    → 选多表关联。三个 relationship 都设了 `lazy="joined"`，
      列表接口是一条 SQL 出结果；遍历版是 1 + 3N 条（20 个地址就是 61 条），
      而且这种 N+1 在数据量小的时候完全看不出来，上线后才炸。

另外三条规则是用户没提但必须有：

    · **第一个地址自动成为默认**。否则用户建完地址，结算页默认地址是空的，
      还得再点一次「设为默认」才能下单，纯属多余的一步。
    · **删掉默认地址时，把最新的一个提上来**。同上，不留「有地址但没有默认」的中间态。
    · **地址有数量上限**（20）。这是防刷的兜底 —— 不设上限的表迟早被脚本灌满。

不 import fastapi，只抛 ServiceError。
"""
from sqlalchemy.orm import Session

from app.models.address import MAX_ADDRESSES, Address
from app.models.regions import Region
from app.models.users import User
from app.schemas.address import AddressCreate, AddressUpdate
from app.service.exceptions import BadRequestError, NotFoundError

# 省 / 市 / 区在 regions 表里的层级
LEVEL_PROVINCE = 1
LEVEL_CITY = 2
LEVEL_DISTRICT = 3


# ==================== 内部工具 ====================

def _require_text(value: str | None, label: str, max_length: int) -> str:
    """去空格后不能为空

    只在 schema 里写 min_length 挡不住「三个空格」—— 长度校验看的是原始串。
    这类值存进去，列表里那一行看起来是空白，快递单上也印不出来。
    """
    text = (value or "").strip()
    if not text:
        raise BadRequestError(f"{label}不能为空")
    if len(text) > max_length:
        raise BadRequestError(f"{label}不能超过 {max_length} 个字符")
    return text


def _get_region(db: Session, region_id: int, label: str) -> Region:
    """取一个**启用**的区划，返回对象（后面要拿 name 和 parent_id）"""
    region = db.query(Region).filter(Region.id == region_id).first()
    if region is None:
        raise BadRequestError(f"{label}（id={region_id}）不存在，请重新选择")
    if not region.is_enabled:
        raise BadRequestError(f"{label}「{region.name}」已被停用，请换一个")
    return region


def _check_regions(
    db: Session, province_id: int, city_id: int | None, district_id: int | None
) -> tuple[Region, Region | None, Region | None]:
    """校验省市区三个 id，返回查到的对象

    三个层次都要判：
        1. 存在且启用                    —— 知识点 2
        2. 上下级关系对得上              —— 「广东省 + 杭州市」是两行真实数据，
                                            但拼起来是个不存在的地址
        3. 选到的那一级下面还有启用的下级 —— 说明用户漏选了。
                                            省下面明明有市，只传省也能过校验的话，
                                            快递单上会缺一整级，派送不了。
    """
    province = _get_region(db, province_id, "省份")
    if province.level != LEVEL_PROVINCE:
        raise BadRequestError(f"「{province.name}」不是省份，请重新选择")

    city = None
    if city_id is not None:
        city = _get_region(db, city_id, "城市")
        if city.parent_id != province.id:
            raise BadRequestError(
                f"「{city.name}」不属于「{province.name}」，请重新选择省市"
            )

    district = None
    if district_id is not None:
        district = _get_region(db, district_id, "区县")
        # 直辖市的区直接挂在省下面，所以市为空时和市同级
        parent_id = city.id if city is not None else province.id
        if district.parent_id != parent_id:
            raise BadRequestError(
                f"「{district.name}」不属于「{(city or province).name}」，请重新选择"
            )
        # 跨级：省 -> 区，但中间其实有市。说明前端把「市」当成「区」提交了
        if city is None and district.level == LEVEL_CITY:
            raise BadRequestError(
                f"「{district.name}」是市级区划，请作为城市选择"
            )

    deepest = district or city or province
    has_child = (
        db.query(Region.id)
        .filter(Region.parent_id == deepest.id, Region.is_enabled.is_(True))
        .first()
        is not None
    )
    if has_child:
        raise BadRequestError(f"「{deepest.name}」下面还有区划没选完，请选到最末一级")

    return province, city, district


def _clear_default(db: Session, user_id: int, keep_id: int | None = None) -> bool:
    """把当前用户的默认地址取消掉，返回是否真的改了

    必须**先 flush 再设置新默认**：
    表上的部分唯一索引 (user_id) WHERE is_default 保证"一人一默认"，
    如果「取消旧的」和「设置新的」攒在同一次 flush 里发出，SQLAlchemy 按主键顺序
    排 UPDATE，先执行「设为 true」就会撞唯一键。flush 把两条语句隔开就没这个问题。
    """
    query = db.query(Address).filter(
        Address.user_id == user_id, Address.is_default.is_(True)
    )
    if keep_id is not None:
        query = query.filter(Address.id != keep_id)
    rows = query.all()
    for row in rows:
        row.is_default = False
    if rows:
        db.flush()
    return bool(rows)


def get_own(db: Session, current: User, address_id: int) -> Address:
    """取自己的地址；别人的一律 404

    和购物车同一个理由：403 等于告诉对方「这一行确实存在，只是不是你的」。
    """
    row = db.query(Address).filter(Address.id == address_id).first()
    if row is None or row.user_id != current.id:
        raise NotFoundError("收货地址不存在")
    return row


def _to_dict(row: Address) -> dict:
    return {
        "id": row.id,
        "receiver": row.receiver,
        "phone": row.phone,
        "province_id": row.province_id,
        "city_id": row.city_id,
        "district_id": row.district_id,
        "province_name": row.province.name if row.province else "",
        "city_name": row.city.name if row.city else "",
        "district_name": row.district.name if row.district else "",
        "region_text": row.region_text,
        "detail": row.detail,
        "full_address": row.full_address,
        "is_default": bool(row.is_default),
        "tag": row.tag,
        "created_at": row.created_at,
    }


# ==================== 查 ====================

def list_addresses(db: Session, current: User) -> dict:
    """我的地址列表：默认地址永远第一个，其余按创建时间倒序"""
    rows = (
        db.query(Address)
        .filter(Address.user_id == current.id)
        .order_by(Address.is_default.desc(), Address.created_at.desc(), Address.id.desc())
        .all()
    )
    items = [_to_dict(r) for r in rows]
    default = next((i for i in items if i["is_default"]), None)
    return {"items": items, "total": len(items), "default_id": default["id"] if default else None}


def get_address(db: Session, current: User, address_id: int) -> dict:
    return _to_dict(get_own(db, current, address_id))


def get_default_address(db: Session, current: User) -> dict | None:
    """结算页用：没有默认地址时返回 None（不报错，让前端引导去新增）"""
    row = (
        db.query(Address)
        .filter(Address.user_id == current.id, Address.is_default.is_(True))
        .first()
    )
    if row is None:
        # 兜底：历史数据里可能一个默认都没有，退化成取最新的那条
        row = (
            db.query(Address)
            .filter(Address.user_id == current.id)
            .order_by(Address.created_at.desc())
            .first()
        )
    return _to_dict(row) if row else None


# ==================== 增 ====================

def create(db: Session, current: User, data: AddressCreate) -> dict:
    """新增地址：校验区划 → （可能要取消旧默认）→ 落库"""
    total = db.query(Address).filter(Address.user_id == current.id).count()
    if total >= MAX_ADDRESSES:
        raise BadRequestError(f"最多只能保存 {MAX_ADDRESSES} 个收货地址，请先删除不用的")

    receiver = _require_text(data.receiver, "收货人", 50)
    detail = _require_text(data.detail, "详细地址", 255)
    province, city, district = _check_regions(db, data.province_id, data.city_id, data.district_id)

    # 第一个地址直接给默认 —— 否则用户建完还得再点一次「设为默认」才能结算
    is_default = bool(data.is_default) or total == 0
    if is_default:
        _clear_default(db, current.id)

    row = Address(
        user_id=current.id,
        receiver=receiver,
        phone=data.phone,
        province_id=province.id,
        city_id=city.id if city else None,
        district_id=district.id if district else None,
        detail=detail,
        is_default=is_default,
        tag=(data.tag or "").strip() or None,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _to_dict(row)


# ==================== 改 ====================

def update(db: Session, current: User, address_id: int, data: AddressUpdate) -> dict:
    """修改地址：只改提交上来的字段

    区划校验要把「旧值 + 新值」合成一对完整的省市区再判，不能只校验传上来的 id ——
    只改 city_id 时，district 还是旧值，有可能和新城市对不上。
    """
    row = get_own(db, current, address_id)
    payload = data.model_dump(exclude_unset=True)
    if not payload:
        raise BadRequestError("没有要修改的内容")

    if "receiver" in payload and payload["receiver"] is not None:
        payload["receiver"] = _require_text(payload["receiver"], "收货人", 50)
    if "detail" in payload and payload["detail"] is not None:
        payload["detail"] = _require_text(payload["detail"], "详细地址", 255)
    if "tag" in payload:
        payload["tag"] = (payload["tag"] or "").strip() or None

    # 只要动了任意一级区划，就整体重算一次
    if any(k in payload for k in ("province_id", "city_id", "district_id")):
        province_id = payload.get("province_id", row.province_id)
        # 换了省：市和区默认清空，避免把旧省的区县带到新省下面
        if payload.get("province_id") not in (None, row.province_id):
            city_id = payload.get("city_id")
            district_id = payload.get("district_id")
        else:
            city_id = payload.get("city_id", row.city_id)
            district_id = payload.get("district_id", row.district_id)
        province, city, district = _check_regions(db, province_id, city_id, district_id)
        payload["province_id"] = province.id
        payload["city_id"] = city.id if city else None
        payload["district_id"] = district.id if district else None

    for field, value in payload.items():
        setattr(row, field, value)
    db.commit()
    db.refresh(row)
    return _to_dict(row)


def set_default(db: Session, current: User, address_id: int) -> dict:
    """设为默认：先取消旧的、再给当前加默认（知识点 3 的原始顺序）"""
    row = get_own(db, current, address_id)
    if not row.is_default:
        _clear_default(db, current.id, keep_id=row.id)
        row.is_default = True
        db.commit()
        db.refresh(row)
    return _to_dict(row)


# ==================== 删 ====================

def remove(db: Session, current: User, address_id: int) -> dict:
    """删除地址；删的是默认地址时，把最新的一个提上来

    不留「有地址但没默认」的中间态 —— 结算页默认地址是空的，
    用户得自己想起来去点「设为默认」，这种小坑没必要留给用户。
    """
    row = get_own(db, current, address_id)
    was_default = bool(row.is_default)
    db.delete(row)
    db.flush()

    promoted_id = None
    if was_default:
        candidate = (
            db.query(Address)
            .filter(Address.user_id == current.id)
            .order_by(Address.created_at.desc(), Address.id.desc())
            .first()
        )
        if candidate is not None:
            candidate.is_default = True
            promoted_id = candidate.id

    db.commit()
    return {
        "message": "删除成功",
        "id": address_id,
        "was_default": was_default,
        "promoted_id": promoted_id,
    }
