"""商品分类的业务规则

这里回答的全是「按什么规则做成」，跟 URL 无关：
    · 分类名不能为空，同一个父级下不能重名（大小写不敏感）
    · 最多两级：parent_id 只能指向一个「自己没有上级」的分类
    · 一级分类不允许配筛选属性（前台只有二级分类做筛选）
    · 删除前必须先把子分类挪走或删掉，不级联删（避免误删一整棵子树）
    · 新增不传 sort 时自动追加到同父级末尾
    · 把一个一级分类挂到别人下面时，如果它自己还有子分类就拒绝（会变成三级）
    · 二级分类提升为一级时，自动清空它的筛选属性
    · 前台只拿到「启用」的一级分类和「启用」的二级分类

不 import fastapi，不抛 HTTPException。
"""
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.categories import Category
from app.schemas.categories import CategoryCreate, CategoryUpdate
from app.service.exceptions import BadRequestError, NotFoundError

# 最多两级。以后真要做三级，这个常量和 _check_parent 要一起改
MAX_LEVEL = 2

# 允许的图片地址前缀。显式白名单，避免 javascript: / data: 这类能执行脚本的地址混进来
URL_PREFIXES = ("http://", "https://", "/")

LABEL = {
    "name": "分类名",
    "parent_id": "上级分类",
    "image_url": "分类图片",
    "sort": "排序",
    "is_enabled": "启用状态",
    "filter_attrs": "筛选属性",
}


# ==================== 内部工具 ====================

def _clean_name(value: str) -> str:
    name = (value or "").strip()
    if not name:
        raise BadRequestError("分类名不能为空")
    return name


def _check_image_url(value: str | None) -> str | None:
    """分类图标可空；非空时必须是 http(s):// 或站内路径 /xxx"""
    url = (value or "").strip()
    if not url:
        return None
    # "//evil.com" 是协议相对地址，会跳到外部站点，一并拒掉
    if url.startswith("//") or not url.startswith(URL_PREFIXES):
        raise BadRequestError(
            f"分类图片必须以 http://、https:// 或 / 开头（当前：{url[:30]}）"
        )
    return url


def _clean_filter_attrs(attrs) -> list[dict] | None:
    """把 Pydantic 对象（或已有的 dict）规整成可入库的 JSONB 结构

    输出形如 [{"name": "颜色", "options": ["黑", "白"]}]；
    空列表统一返回 None，让「没有筛选属性」在库里只有一种表示（NULL），
    否则 NULL 和 [] 两种值会让前台的判空条件写成两遍。
    """
    if not attrs:
        return None

    cleaned: list[dict] = []
    seen_names: list[str] = []

    for item in attrs:
        if isinstance(item, dict):
            name = (item.get("name") or "").strip()
            raw_options = item.get("options") or []
        else:  # FilterAttr
            name = (item.name or "").strip()
            raw_options = item.options or []

        if not name:
            raise BadRequestError("筛选属性名不能为空")
        # 同一个分类里两个都叫「颜色」，前台会渲染出两个一样的选择组
        for existed in seen_names:
            if existed.lower() == name.lower():
                raise BadRequestError(f"筛选属性「{name}」重复了")
        seen_names.append(name)

        options: list[str] = []
        for opt in raw_options:
            val = (opt or "").strip()
            if val and val not in options:
                options.append(val)

        cleaned.append({"name": name, "options": options})

    return cleaned or None


def _same_parent(query, parent_id: int | None):
    """父级为 NULL 时 SQL 要用 IS NULL，不能写 = NULL"""
    return (
        query.filter(Category.parent_id.is_(None))
        if parent_id is None
        else query.filter(Category.parent_id == parent_id)
    )


def _check_name_taken(
    db: Session, name: str, parent_id: int | None, *, exclude_id: int | None = None
) -> None:
    """同一父级下不允许重名（大小写不敏感：Keyboard 和 keyboard 算一个）"""
    query = _same_parent(
        db.query(Category).filter(func.lower(Category.name) == name.lower()), parent_id
    )
    if exclude_id is not None:
        query = query.filter(Category.id != exclude_id)

    if query.first() is not None:
        where = "一级分类" if parent_id is None else "该上级分类下"
        raise BadRequestError(f"{where}已经有叫「{name}」的分类了")


def _get_category(db: Session, category_id: int) -> Category:
    category = db.query(Category).filter(Category.id == category_id).first()
    if category is None:
        raise NotFoundError("分类不存在")
    return category


def _check_parent(db: Session, parent_id: int | None, *, self_id: int | None = None) -> Category | None:
    """校验上级分类：存在、不是自己、且必须是一级（否则就三级了）"""
    if parent_id is None:
        return None

    if self_id is not None and parent_id == self_id:
        raise BadRequestError("上级分类不能选自己")

    parent = db.query(Category).filter(Category.id == parent_id).first()
    if parent is None:
        raise NotFoundError("上级分类不存在")
    if parent.parent_id is not None:
        raise BadRequestError(
            f"「{parent.name}」已经是二级分类，最多只支持两级，不能再往下挂"
        )
    return parent


def _next_sort(db: Session, parent_id: int | None) -> int:
    """同父级当前最大 sort + 1；一个都没有时从 0 开始"""
    current_max = _same_parent(
        db.query(func.max(Category.sort)), parent_id
    ).scalar()
    return 0 if current_max is None else int(current_max) + 1


def _to_dict(category: Category, parent_name: str | None = None) -> dict:
    """把 ORM 对象摊平成 dict，补上 parent_name（平铺列表要显示「上级」列）"""
    return {
        "id": category.id,
        "name": category.name,
        "parent_id": category.parent_id,
        "parent_name": parent_name,
        "image_url": category.image_url,
        "sort": category.sort,
        "is_enabled": category.is_enabled,
        "level": category.level,
        "filter_attrs": category.filter_attrs,
        "filter_summary": category.filter_summary,
        "created_at": category.created_at,
        "updated_at": category.updated_at,
    }


# ==================== 查 ====================

def get_category(db: Session, category_id: int) -> dict:
    category = _get_category(db, category_id)
    parent_name = None
    if category.parent_id is not None:
        parent = db.query(Category).filter(Category.id == category.parent_id).first()
        parent_name = parent.name if parent else None
    return _to_dict(category, parent_name)


def list_categories(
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

    level=1 只看一级、level=2 只看二级；parent_id 则用于「只看某个一级下面的子分类」。
    排序先按父级、再按 sort —— 平铺时能让同一棵子树挨在一起。
    """
    query = db.query(Category)

    if keyword and keyword.strip():
        query = query.filter(Category.name.ilike(f"%{keyword.strip()}%"))
    if level == 1:
        query = query.filter(Category.parent_id.is_(None))
    elif level == 2:
        query = query.filter(Category.parent_id.isnot(None))
    if parent_id is not None:
        query = query.filter(Category.parent_id == parent_id)
    if is_enabled is not None:
        query = query.filter(Category.is_enabled == is_enabled)

    total = query.count()
    rows = (
        query.order_by(Category.parent_id.asc().nullsfirst(), Category.sort.asc(), Category.id.asc())
        .offset((page - 1) * limit)
        .limit(limit)
        .all()
    )

    name_of = _name_map(db)
    return total, [_to_dict(c, name_of.get(c.parent_id)) for c in rows]


def _name_map(db: Session) -> dict[int, str]:
    """id -> name 的一次性映射，避免逐行去查上级名（N+1）"""
    return {cid: name for cid, name in db.query(Category.id, Category.name).all()}


def tree(db: Session, *, only_enabled: bool = False) -> list[dict]:
    """整棵树：一级带 children，按 sort 升序

    only_enabled=True 时给前台用：一级和二级都必须是启用的。
    注意父级停用、子级启用的组合也不会出现 —— 父级没了，子级挂着也没入口。
    """
    query = db.query(Category)
    if only_enabled:
        query = query.filter(Category.is_enabled.is_(True))

    rows = query.order_by(Category.sort.asc(), Category.id.asc()).all()

    children_of: dict[int | None, list[Category]] = {}
    for row in rows:
        children_of.setdefault(row.parent_id, []).append(row)

    result: list[dict] = []
    for first in children_of.get(None, []):
        # 只从「一级」出发挂子级：parent_id 指向别人的记录不会跑到顶层来。
        # only_enabled 时 rows 里已经只剩启用的，父级停用则整枝都不会出现在结果里。
        subs = children_of.get(first.id, [])
        node = _to_dict(first, None)
        node["children"] = [_to_dict(sub, first.name) for sub in subs]
        result.append(node)

    return result


def list_options(db: Session) -> list[dict]:
    """一级分类下拉选项（新增二级分类时选上级用）"""
    rows = (
        db.query(Category)
        .filter(Category.parent_id.is_(None))
        .order_by(Category.sort.asc(), Category.id.asc())
        .all()
    )
    return [{"id": c.id, "name": c.name} for c in rows]


# ==================== 增 ====================

def create(db: Session, data: CategoryCreate) -> dict:
    name = _clean_name(data.name)
    parent = _check_parent(db, data.parent_id)

    filter_attrs = _clean_filter_attrs(data.filter_attrs)
    # 一级分类不配筛选：截图里的原始设计就是「一级分类不配筛选，商品挂到二级」
    if parent is None and filter_attrs:
        raise BadRequestError("一级分类不需要筛选属性，请先建二级分类再配筛选")

    _check_name_taken(db, name, data.parent_id)

    category = Category(
        name=name,
        parent_id=data.parent_id,
        image_url=_check_image_url(data.image_url),
        sort=data.sort if data.sort is not None else _next_sort(db, data.parent_id),
        is_enabled=data.is_enabled,
        filter_attrs=filter_attrs,
    )
    db.add(category)
    db.commit()
    db.refresh(category)
    return _to_dict(category, parent.name if parent else None)


# ==================== 改 ====================

def update(db: Session, category_id: int, data: CategoryUpdate) -> dict:
    category = _get_category(db, category_id)

    # exclude_unset：只处理前端真正传上来的字段
    payload = data.model_dump(exclude_unset=True)

    # name / is_enabled 是必填列，传 null 直接拒
    for field in ("name", "is_enabled"):
        if field in payload and payload[field] is None:
            raise BadRequestError(f"{LABEL[field]}不能为空")

    # sort 传 null 视为不修改（列 NOT NULL）
    if "sort" in payload and payload["sort"] is None:
        payload.pop("sort")

    if "name" in payload:
        payload["name"] = _clean_name(payload["name"])

    if "image_url" in payload:
        payload["image_url"] = _check_image_url(payload["image_url"])

    if "filter_attrs" in payload:
        payload["filter_attrs"] = _clean_filter_attrs(payload["filter_attrs"])

    # 改上级：校验目标合法、不能造出三级、一级化要清筛选属性
    if "parent_id" in payload:
        new_parent_id = payload["parent_id"]
        new_parent = _check_parent(db, new_parent_id, self_id=category.id)

        has_children = (
            db.query(Category.id).filter(Category.parent_id == category.id).first() is not None
        )
        if has_children and new_parent is not None:
            raise BadRequestError(
                f"「{category.name}」下面还有子分类，不能挂到别的分类下面（会变成三级）"
            )

        # 二级 -> 一级：一级分类不允许带筛选属性，顺手清掉
        if new_parent is None:
            payload.pop("filter_attrs", None)
            category.filter_attrs = None

    # 名称唯一性：改名字或改上级都可能撞名，一律按「改完之后」的组合去查
    final_name = payload.get("name", category.name)
    final_parent_id = payload.get("parent_id", category.parent_id)
    if "name" in payload or "parent_id" in payload:
        _check_name_taken(db, final_name, final_parent_id, exclude_id=category.id)

    for key, value in payload.items():
        setattr(category, key, value)

    db.commit()
    db.refresh(category)

    parent_name = None
    if category.parent_id is not None:
        parent_name = db.query(Category.name).filter(Category.id == category.parent_id).scalar()
    return _to_dict(category, parent_name)


# ==================== 删 ====================

def remove(db: Session, category_id: int) -> dict:
    """物理删除，但不级联：有子分类或有商品时先拦下来

    级联删一整棵子树是最容易出事故的操作 —— 运营点了一次删除，
    下面几个二级分类和挂在它们身上的商品全没了，而且没有回收站。
    """
    category = _get_category(db, category_id)

    child_count = db.query(Category.id).filter(Category.parent_id == category.id).count()
    if child_count:
        raise BadRequestError(
            f"「{category.name}」下面还有 {child_count} 个子分类，请先删除或移走它们"
        )

    # 函数内导入：goods_service 里也引用了 Category，放模块顶层容易绕成循环导入
    from app.service import goods_service

    goods_count = goods_service.count_by_category(db, category.id)
    if goods_count:
        raise BadRequestError(
            f"「{category.name}」下面还有 {goods_count} 个商品，请先把商品删掉或改到别的分类"
        )

    name = category.name
    db.delete(category)
    db.commit()
    return {"message": "删除成功", "id": category_id, "name": name}
