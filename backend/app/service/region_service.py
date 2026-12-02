"""省市区（行政区划）的业务规则

这里回答的全是「按什么规则做成」，跟 URL 无关：
    · 名字不能为空；同一个上级下不能重名（大小写不敏感）
    · 层级只能 1(省)/2(市)/3(区)，且**下级层级必须大于上级层级**
    · 省级不能有上级；市级/区级必须有上级
    · 直辖市的区可以挂在省级下面（北京市 → 东城区），所以不要求「差一级」
    · 不能把区划挂到自己的下级上（成环），也不能改层级改到把子级压平
    · 有下级时不能删除，不级联删（一次误点删掉整个省，且没有回收站）
    · 行政区划代码填了就必须唯一
    · 新增不传 sort 时自动追加到同上级末尾
    · 前台只拿到「启用」的区划，上级停用则整枝都不出现

不 import fastapi，不抛 HTTPException。
"""
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.regions import LEVEL_LABEL, MAX_LEVEL, Region
from app.schemas.regions import RegionCreate, RegionUpdate
from app.service.exceptions import BadRequestError, NotFoundError

LABEL = {
    "name": "区划名",
    "parent_id": "上级区划",
    "level": "层级",
    "code": "行政区划代码",
    "sort": "排序",
    "is_enabled": "启用状态",
}


# ==================== 内部工具 ====================

def _clean_name(value: str) -> str:
    name = (value or "").strip()
    if not name:
        raise BadRequestError("区划名不能为空")
    return name


def _clean_code(value: str | None) -> str | None:
    """区划代码可空；填了就必须是纯数字

    不用 min_length 卡「必须 6 位」：直辖市下面一些开发区/新区代码不是标准的 6 位，
    卡死会让运营建不了。只保证「是数字、不太长」，够做唯一标识。
    """
    code = (value or "").strip()
    if not code:
        return None
    if not code.isdigit():
        raise BadRequestError(f"行政区划代码只能是数字（当前：{code}）")
    return code


def _same_parent(query, parent_id: int | None):
    """上级为 NULL 时 SQL 要写 IS NULL，不能写 = NULL"""
    return (
        query.filter(Region.parent_id.is_(None))
        if parent_id is None
        else query.filter(Region.parent_id == parent_id)
    )


def _check_name_taken(
    db: Session, name: str, parent_id: int | None, *, exclude_id: int | None = None
) -> None:
    """同一上级下不允许重名（大小写不敏感）"""
    query = _same_parent(
        db.query(Region).filter(func.lower(Region.name) == name.lower()), parent_id
    )
    if exclude_id is not None:
        query = query.filter(Region.id != exclude_id)

    if query.first() is not None:
        where = "省级区划" if parent_id is None else "该上级下"
        raise BadRequestError(f"{where}已经有叫「{name}」的区划了")


def _check_code_taken(db: Session, code: str, *, exclude_id: int | None = None) -> None:
    query = db.query(Region).filter(Region.code == code)
    if exclude_id is not None:
        query = query.filter(Region.id != exclude_id)
    if query.first() is not None:
        raise BadRequestError(f"行政区划代码「{code}」已经被别的区划占用了")


def _get_region(db: Session, region_id: int) -> Region:
    region = db.query(Region).filter(Region.id == region_id).first()
    if region is None:
        raise NotFoundError("区划不存在")
    return region


def _check_level(level: int) -> int:
    if not (1 <= level <= MAX_LEVEL):
        raise BadRequestError(f"层级只能是 1(省)/2(市)/3(区)，当前：{level}")
    return level


def _walk_up(db: Session, region: Region) -> list[Region]:
    """从某个区划往上走到省级，返回路径（含自己）"""
    path = [region]
    current = region
    seen = {region.id}
    while current.parent_id is not None:
        parent = db.query(Region).filter(Region.id == current.parent_id).first()
        if parent is None or parent.id in seen:  # 脏数据兜底，别死循环
            break
        path.append(parent)
        seen.add(parent.id)
        current = parent
    return path


def _check_parent(
    db: Session, parent_id: int | None, level: int, *, self_id: int | None = None
) -> Region | None:
    """校验上级：省级不能有上级、非省级必须有上级、上级层级必须更小

    最后这条「上级层级 < 自己层级」同时把成环也挡住了 ——
    要把 A 挂到 A 的下级 B 下面，就得让 B 的层级小于 A，而 B 本来就是 A 的下级，
    层级本来就大于 A，改不回来。代码里还是加了一道显式的环检测，
    因为改层级和改上级是能同时提交的，别指望两条规则永远同步。
    """
    _check_level(level)

    if level == 1:
        if parent_id is not None:
            raise BadRequestError("省级区划不能有上级，请把「上级」留空")
        return None

    if parent_id is None:
        raise BadRequestError(f"{LEVEL_LABEL[level]}级区划必须选择上级")

    if self_id is not None and parent_id == self_id:
        raise BadRequestError("上级区划不能选自己")

    parent = db.query(Region).filter(Region.id == parent_id).first()
    if parent is None:
        raise NotFoundError("上级区划不存在")

    if self_id is not None and self_id in {r.id for r in _walk_up(db, parent)}:
        raise BadRequestError(f"「{parent.name}」是它自己的下级，不能反过来挂上去")

    if parent.level >= level:
        raise BadRequestError(
            f"「{parent.name}」是{LEVEL_LABEL.get(parent.level, '')}级，"
            f"不能把{LEVEL_LABEL[level]}级区划挂在它下面（上级层级必须更小）"
        )
    return parent


def _check_children_level(db: Session, region: Region, new_level: int) -> None:
    """改层级时，不能把自己改到跟子级同层或更深，否则子级反而「在上面」"""
    min_child_level = (
        db.query(func.min(Region.level)).filter(Region.parent_id == region.id).scalar()
    )
    if min_child_level is not None and min_child_level <= new_level:
        raise BadRequestError(
            f"「{region.name}」下面还有{LEVEL_LABEL.get(int(min_child_level), '')}级区划，"
            f"它自己不能改成{LEVEL_LABEL.get(new_level, '')}级"
        )


def _next_sort(db: Session, parent_id: int | None) -> int:
    """同上级当前最大 sort + 1；一个都没有时从 0 开始"""
    current_max = _same_parent(db.query(func.max(Region.sort)), parent_id).scalar()
    return 0 if current_max is None else int(current_max) + 1


def _to_dict(region: Region, parent_name: str | None = None) -> dict:
    return {
        "id": region.id,
        "name": region.name,
        "parent_id": region.parent_id,
        "parent_name": parent_name,
        "level": region.level,
        "level_label": region.level_label,
        "code": region.code,
        "sort": region.sort,
        "is_enabled": region.is_enabled,
        "created_at": region.created_at,
        "updated_at": region.updated_at,
    }


def _name_map(db: Session) -> dict[int, str]:
    """id -> name 的一次性映射，避免逐行查上级名（N+1）"""
    return {rid: name for rid, name in db.query(Region.id, Region.name).all()}


# ==================== 查 ====================

def get_region(db: Session, region_id: int) -> dict:
    region = _get_region(db, region_id)
    parent_name = (
        db.query(Region.name).filter(Region.id == region.parent_id).scalar()
        if region.parent_id is not None
        else None
    )
    return _to_dict(region, parent_name)


def list_regions(
    db: Session,
    *,
    page: int = 1,
    limit: int = 20,
    keyword: str | None = None,
    level: int | None = None,
    parent_id: int | None = None,
    is_enabled: bool | None = None,
) -> tuple[int, list[dict]]:
    """后台平铺分页查询，返回 (总数, 当前页)

    排序先按层级、再按上级、再按 sort —— 平铺时同一棵子树能挨在一起，
    先层级是为了让「所有省」排在「所有市」前面，翻页时不会省市混着跳。
    """
    query = db.query(Region)

    if keyword and keyword.strip():
        kw = keyword.strip()
        query = query.filter(Region.name.ilike(f"%{kw}%") | Region.code.ilike(f"%{kw}%"))
    if level is not None:
        query = query.filter(Region.level == level)
    if parent_id is not None:
        query = query.filter(Region.parent_id == parent_id)
    if is_enabled is not None:
        query = query.filter(Region.is_enabled == is_enabled)

    total = query.count()
    rows = (
        query.order_by(
            Region.level.asc(),
            Region.parent_id.asc().nullsfirst(),
            Region.sort.asc(),
            Region.id.asc(),
        )
        .offset((page - 1) * limit)
        .limit(limit)
        .all()
    )

    name_of = _name_map(db)
    return total, [_to_dict(r, name_of.get(r.parent_id)) for r in rows]


def tree(db: Session, *, only_enabled: bool = False) -> list[dict]:
    """整棵树：省级带 children，children 里再带 children（最深三级）

    only_enabled=True 给前台用：每一层都必须是启用的，
    上级停用则整枝都不出现 —— 父级没了，子级挂着也没有入口。
    """
    query = db.query(Region)
    if only_enabled:
        query = query.filter(Region.is_enabled.is_(True))

    rows = query.order_by(Region.level.asc(), Region.sort.asc(), Region.id.asc()).all()

    # 上级名要包括被过滤掉的（停用的）上级，所以单独查一次全量表
    name_of = _name_map(db)
    nodes: dict[int, dict] = {}
    for row in rows:
        node = _to_dict(row, name_of.get(row.parent_id))
        node["children"] = []
        nodes[row.id] = node

    result: list[dict] = []
    for row in rows:
        node = nodes[row.id]
        if row.parent_id is None:
            result.append(node)
        elif row.parent_id in nodes:
            nodes[row.parent_id]["children"].append(node)
        # parent_id 不在 rows 里（上级被过滤），这条就不出现：整枝隐藏

    return result


def count_children(db: Session, region_id: int) -> int:
    return db.query(Region.id).filter(Region.parent_id == region_id).count()


# ==================== 增 ====================

def create(db: Session, data: RegionCreate) -> dict:
    name = _clean_name(data.name)
    level = _check_level(data.level)
    parent = _check_parent(db, data.parent_id, level)

    code = _clean_code(data.code)
    if code:
        _check_code_taken(db, code)
    _check_name_taken(db, name, data.parent_id)

    region = Region(
        name=name,
        parent_id=data.parent_id,
        level=level,
        code=code,
        sort=data.sort if data.sort is not None else _next_sort(db, data.parent_id),
        is_enabled=data.is_enabled,
    )
    db.add(region)
    db.commit()
    db.refresh(region)
    return _to_dict(region, parent.name if parent else None)


# ==================== 改 ====================

def update(db: Session, region_id: int, data: RegionUpdate) -> dict:
    region = _get_region(db, region_id)

    # exclude_unset：只处理前端真正传上来的字段
    payload = data.model_dump(exclude_unset=True)

    # name / level / is_enabled 是必填列，传 null 直接拒
    for field in ("name", "level", "is_enabled"):
        if field in payload and payload[field] is None:
            raise BadRequestError(f"{LABEL[field]}不能为空")

    # sort 传 null 视为不修改（列 NOT NULL）
    if "sort" in payload and payload["sort"] is None:
        payload.pop("sort")

    if "name" in payload:
        payload["name"] = _clean_name(payload["name"])

    if "code" in payload:
        payload["code"] = _clean_code(payload["code"])
        if payload["code"]:
            _check_code_taken(db, payload["code"], exclude_id=region.id)

    # 只有层级/上级变了才重算树形约束 —— 免得「只改排序」被层级规则误拦
    if "level" in payload or "parent_id" in payload:
        new_level = _check_level(payload.get("level", region.level))
        new_parent_id = payload.get("parent_id", region.parent_id)
        parent = _check_parent(db, new_parent_id, new_level, self_id=region.id)
        _check_children_level(db, region, new_level)
    else:
        parent = None
        if region.parent_id is not None:
            parent = db.query(Region).filter(Region.id == region.parent_id).first()

    # 名称唯一性：改名或换上级都可能撞名，一律按「改完之后」的组合去查
    if "name" in payload or "parent_id" in payload:
        _check_name_taken(
            db,
            payload.get("name", region.name),
            payload.get("parent_id", region.parent_id),
            exclude_id=region.id,
        )

    for key, value in payload.items():
        setattr(region, key, value)

    db.commit()
    db.refresh(region)

    parent_name = None
    if region.parent_id is not None:
        parent_name = db.query(Region.name).filter(Region.id == region.parent_id).scalar()
    return _to_dict(region, parent_name)


# ==================== 删 ====================

def remove(db: Session, region_id: int) -> dict:
    """物理删除，但不级联：有下级区划时先拦下来

    省下面挂着十几个市、每个市下面又挂着区，级联删一次能连带删掉上百条，
    而收货地址上写的还是这些名字，事后根本无法还原。
    """
    region = _get_region(db, region_id)

    child_count = count_children(db, region.id)
    if child_count:
        raise BadRequestError(
            f"「{region.name}」下面还有 {child_count} 个下级区划，请先删除或移走它们"
        )

    name = region.name
    db.delete(region)
    db.commit()
    return {"message": "删除成功", "id": region_id, "name": name}
