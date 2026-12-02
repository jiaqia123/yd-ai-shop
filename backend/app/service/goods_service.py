"""商品模块的业务规则

这里回答的全是「按什么规则做成」，跟 URL 无关：
    · 商品必须挂在**二级分类**上（一级只是导航，不直接挂商品）
    · 规格维度必须来自所属分类配的筛选属性，值必须是该属性里的可选值
        —— 「发布商品选分类」和「设置规格」是同一件事的两面：
           分类决定了这件商品有哪些维度可以拆，拆出来的每个组合就是一个 SKU
    · 同一商品内，规格组合不能重复（用规范化后的 spec_key 判重）
    · 分类没配筛选属性时，商品只能是单 SKU（不分规格）
    · 编辑商品时 SKU 按 spec_key 全量对账：对得上的保留 id 和销量，只更新价格库存
    · 改分类时如果原规格在新分类里不成立，直接拒绝，要求重新设置规格
    · 删除商品连带删掉它的 SKU（SKU 没有独立生命周期）
    · 前台只拿到「已上架 + 分类启用（含父级）」的商品

不 import fastapi，不抛 HTTPException。
"""
import re
from decimal import Decimal

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.models.categories import Category
from app.models.goods import Goods, GoodsSku
from app.schemas.goods import GoodsCreate, GoodsUpdate, SkuIn
from app.service.exceptions import BadRequestError, NotFoundError

# 允许的图片地址前缀。显式白名单，避免 javascript: / data: 这类能执行脚本的地址混进来
URL_PREFIXES = ("http://", "https://", "/")

LABEL = {
    "name": "商品名",
    "category_id": "所属分类",
    "cover_url": "封面图",
    "sort": "排序",
    "is_on_sale": "上架状态",
    "skus": "规格",
}


# ==================== 内部工具 ====================

def _clean_name(value: str) -> str:
    name = (value or "").strip()
    if not name:
        raise BadRequestError("商品名不能为空")
    return name


def _check_url(value: str | None, field: str) -> str | None:
    """封面 / SKU 图可空；非空时必须 http(s):// 或站内路径 /xxx"""
    url = (value or "").strip()
    if not url:
        return None
    # "//evil.com" 是协议相对地址，会跳到外部站点，一并拒掉
    if url.startswith("//") or not url.startswith(URL_PREFIXES):
        raise BadRequestError(
            f"{field}必须以 http://、https:// 或 / 开头（当前：{url[:30]}）"
        )
    return url


def _get_category(db: Session, category_id: int) -> Category:
    """商品只能挂在二级分类上

    一级分类是导航节点（"数码电器"），它下面还有"耳机/键盘"。
    商品挂在一级上，前台按二级筛的时候永远筛不到它，等于隐身。
    """
    category = db.query(Category).filter(Category.id == category_id).first()
    if category is None:
        raise NotFoundError("所属分类不存在")
    if category.parent_id is None:
        raise BadRequestError(
            f"「{category.name}」是一级分类，商品请挂到它下面的二级分类上"
        )
    return category


def _attr_map(category: Category) -> dict[str, list[str]]:
    """分类配的筛选属性 -> {属性名: [可选值...]}，保持配置顺序"""
    result: dict[str, list[str]] = {}
    for attr in category.filter_attrs or []:
        if isinstance(attr, dict) and attr.get("name"):
            result[str(attr["name"])] = list(attr.get("options") or [])
    return result


def _build_spec_key(specs: dict[str, str], attr_order: list[str]) -> str:
    """规格组合的规范化字符串

    按「分类属性的配置顺序」拼，而不是按前端字典的遍历顺序 ——
    {"规格":"128G","颜色":"黑"} 和 {"颜色":"黑","规格":"128G"} 必须是同一个 key，
    否则同一个 SKU 会被当成两条，库存还被拆成两半。
    """
    ordered: list[str] = []
    for name in attr_order:
        if name in specs:
            ordered.append(f"{name}={specs[name]}")
    # 兜底：理论上 _clean_skus 已经挡掉了不在属性表里的键
    for name, value in specs.items():
        if name not in attr_order:
            ordered.append(f"{name}={value}")
    return "|".join(ordered)


def _clean_skus(skus: list[SkuIn], category: Category) -> list[dict]:
    """校验并规整 SKU 列表，返回可直接入库的 dict 列表"""
    if not skus:
        raise BadRequestError("至少要有一个规格（SKU）")

    attrs = _attr_map(category)
    attr_order = list(attrs.keys())

    rows: list[dict] = []
    seen: dict[str, int] = {}

    for index, sku in enumerate(skus, start=1):
        specs = dict(sku.specs or {})

        # 分类没配筛选属性 -> 这件商品不区分规格，只能是单 SKU
        if not attrs and specs:
            raise BadRequestError(
                f"「{category.name}」没有配筛选属性，不能设置规格；要么不填规格，"
                f"要么先去分类管理里给它配筛选属性"
            )
        if not attrs and len(skus) > 1:
            raise BadRequestError("该分类不支持多规格，只能有一个 SKU")

        # 规格名必须是分类配过的属性
        for name in specs:
            if name not in attrs:
                allowed = "、".join(attr_order) or "（无）"
                raise BadRequestError(
                    f"规格「{name}」不是「{category.name}」的可选维度，"
                    f"当前可用：{allowed}"
                )

        # 规格值必须是该属性里的可选值，避免出现「黑」「黑色」两个同义值把库存拆开
        for name, value in specs.items():
            options = attrs[name]
            if not options:
                raise BadRequestError(
                    f"分类里的筛选属性「{name}」还没配可选值，请先去分类管理补上"
                )
            if value not in options:
                raise BadRequestError(
                    f"规格「{name}」没有「{value}」这个值，可选：{'、'.join(options)}"
                )

        spec_key = _build_spec_key(specs, attr_order)
        if spec_key in seen:
            raise BadRequestError(
                f"第 {seen[spec_key]} 行和第 {index} 行的规格组合重复了，"
                f"同一个组合只能有一个 SKU"
            )
        seen[spec_key] = index

        rows.append(
            {
                "specs": specs or None,       # 空 dict 统一存 NULL，库里只有一种"无规格"表示
                "spec_key": spec_key,
                "price": sku.price,
                "stock": sku.stock,
                "image_url": _check_url(sku.image_url, "SKU 图片"),
            }
        )

    # 「不分规格」和「分规格」不能混着来：一条没规格、另一条颜色=黑，前台没法并排展示
    has_empty = any(not r["specs"] for r in rows)
    if has_empty and len(rows) > 1:
        raise BadRequestError("如果分规格，每个 SKU 都要选完整规格；如果不分规格，只保留一个 SKU")

    return rows


def _category_map(db: Session) -> dict[int, dict]:
    """id -> {name, parent_id}，列表拼「分类路径」用，避免逐行查（N+1）"""
    return {
        cid: {"name": name, "parent_id": pid}
        for cid, name, pid in db.query(Category.id, Category.name, Category.parent_id).all()
    }


def _category_path(category_id: int, cats: dict[int, dict]) -> tuple[str | None, str | None]:
    """返回 (分类名, 完整路径「一级 / 二级」)"""
    node = cats.get(category_id)
    if node is None:
        return None, None
    parent = cats.get(node["parent_id"]) if node["parent_id"] else None
    path = f"{parent['name']} / {node['name']}" if parent else node["name"]
    return node["name"], path


def _to_dict(goods: Goods, cats: dict[int, dict]) -> dict:
    name, path = _category_path(goods.category_id, cats)
    return {
        "id": goods.id,
        "name": goods.name,
        "category_id": goods.category_id,
        "category_name": name,
        "category_path": path,
        "cover_url": goods.cover_url,
        "description": goods.description,
        "is_on_sale": goods.is_on_sale,
        "sort": goods.sort,
        "min_price": float(goods.min_price),
        "max_price": float(goods.max_price),
        "total_stock": goods.total_stock,
        "total_sales": goods.total_sales,
        "sku_count": goods.sku_count,
        "is_sold_out": goods.is_sold_out,
        "created_at": goods.created_at,
        "updated_at": goods.updated_at,
    }


def _to_detail(goods: Goods, cats: dict[int, dict]) -> dict:
    data = _to_dict(goods, cats)
    data["skus"] = [
        {
            "id": s.id,
            "specs": s.specs,
            "spec_text": s.spec_text,
            "price": float(s.price),
            "stock": s.stock,
            "sales": s.sales,
            "image_url": s.image_url,
        }
        for s in goods.skus
    ]
    return data


# ==================== 查 ====================

def get_goods(db: Session, goods_id: int) -> dict:
    goods = db.query(Goods).filter(Goods.id == goods_id).first()
    if goods is None:
        raise NotFoundError("商品不存在")
    return _to_detail(goods, _category_map(db))


def _resolve_category_filter(db: Session, category_id: int) -> list[int]:
    """分类筛选：传二级就只筛它，传一级就筛它下面的所有二级"""
    category = db.query(Category).filter(Category.id == category_id).first()
    if category is None:
        raise NotFoundError("筛选的分类不存在")

    if category.parent_id is not None:
        return [category.id]

    sub_ids = [
        cid for (cid,) in db.query(Category.id).filter(Category.parent_id == category.id).all()
    ]
    return sub_ids or [-1]           # 空列表用 -1 占位，等价于「一条都不匹配」


def _keyword_condition(db: Session, keyword: str):
    """关键字搜索：匹配商品名，**或**商品所属分类（含父分类）的名字

    首页搜索框下面的热词就是分类名（数码电器、服饰鞋包...），而商品名是
    「Apple iPhone 15」这类具体货名，只按名字搜热词必然 0 件。
    所以搜「数码电器」等价于「该分类（含其子分类）下的所有商品」。

    商品只挂在二级分类上，分类名匹配要同时看二级自己的名字和它一级父级的名字。

    例外：**单字关键字只匹配商品名，不匹配分类名**。一个字去撞分类名基本是噪音——
    搜「鞋」会命中一级分类「服饰鞋包」，把拉杆箱、衬衫、外套一起带出来；
    而"鞋"这个字在商品名里本来就很有区分度（「Nike 跑鞋」）。完整分类名（服饰鞋包、
    数码电器）和两字以上的泛词（数码、母婴）仍然走分类匹配，首页热词不受影响。
    """
    parent = aliased(Category)
    keyword = keyword.strip()
    like = f"%{keyword}%"
    matched_ids = []
    if len(keyword) >= 2:
        matched_ids = [
            cid for (cid,) in (
                db.query(Category.id)
                .outerjoin(parent, Category.parent_id == parent.id)
                .filter(or_(Category.name.ilike(like), parent.name.ilike(like)))
                .all()
            )
        ]
    cond = [Goods.name.ilike(like)]
    if matched_ids:
        cond.append(Goods.category_id.in_(matched_ids))
    return or_(*cond)


def list_goods(
    db: Session,
    *,
    page: int = 1,
    limit: int = 10,
    keyword: str | None = None,
    category_id: int | None = None,
    is_on_sale: bool | None = None,
) -> tuple[int, list[dict]]:
    """后台分页查询，返回 (总数, 当前页)"""
    query = db.query(Goods)

    if keyword and keyword.strip():
        query = query.filter(_keyword_condition(db, keyword))
    if category_id is not None:
        query = query.filter(Goods.category_id.in_(_resolve_category_filter(db, category_id)))
    if is_on_sale is not None:
        query = query.filter(Goods.is_on_sale == is_on_sale)

    total = query.count()
    rows = (
        query.order_by(Goods.sort.asc(), Goods.id.desc())
        .offset((page - 1) * limit)
        .limit(limit)
        .all()
    )

    cats = _category_map(db)
    return total, [_to_dict(g, cats) for g in rows]


def enabled_leaf_ids(db: Session) -> list[int]:
    """能在前台露出的二级分类：自己启用、父级也启用

    父级停用了，子级挂着也没有入口（和 category_service.tree 的规则一致）。
    cart_service 判断"商品还能不能买"也用它 —— 分类停用等于商品从货架撤了。
    """
    rows = db.query(Category.id, Category.parent_id, Category.is_enabled).all()
    enabled = {cid for cid, _, en in rows if en}
    return [cid for cid, pid, en in rows if en and pid is not None and pid in enabled]


def list_public(
    db: Session,
    *,
    page: int = 1,
    limit: int = 20,
    keyword: str | None = None,
    category_id: int | None = None,
    sort_by: str = "default",
    attrs: list[str] | None = None,
    min_price: Decimal | None = None,
    max_price: Decimal | None = None,
    in_stock_only: bool = False,
    exclude_goods_ids: list[int] | None = None,
) -> tuple[int, list[dict]]:
    """前台商品列表：只出「已上架 + 分类可见」的

    分类筛选同样支持传一级（会展开成它下面的二级），前台点"数码电器"就能拿到整个大类。

    sort_by 三种（对应列表页「综合 / 销量 / 最新」）：
        default  综合 —— sort 权重升序，同权重按新到旧
        sales    销量 —— 按 SKU 销量之和降序
        new      最新 —— 按发布时间倒序

    为什么销量和价格排序必须落成 SQL：total_sales / min_price 是 SKU 的聚合属性，
    在 Python 里排只能排**当前页**的 20 条，翻到第 2 页会出现"比第 1 页还高的销量"。
    所以这里用聚合子查询 join 进来，让数据库排完整体再分页。

    attrs 是规格筛选，形如 ["颜色:黑色", "尺码:M"]，多个之间是 **AND**，
    且要求**同一个 SKU** 同时满足 —— 用 `Goods.skus.any(and_(...))` 就是为了这个：
    拆成多个 any 会让「颜色=黑」落在 A SKU、「尺码=M」落在 B SKU 也算命中。
    """
    leaf_ids = enabled_leaf_ids(db)
    if not leaf_ids:
        return 0, []

    query = db.query(Goods).filter(
        Goods.is_on_sale.is_(True), Goods.category_id.in_(leaf_ids)
    )

    if keyword and keyword.strip():
        query = query.filter(_keyword_condition(db, keyword))
    if category_id is not None:
        wanted = set(_resolve_category_filter(db, category_id))
        query = query.filter(Goods.category_id.in_(sorted(wanted & set(leaf_ids)) or [-1]))

    # ---- 规格筛选 ----
    pairs = _parse_attrs(attrs)
    sku_conditions = [GoodsSku.specs[k].astext == value for k, value in pairs]
    if min_price is not None:
        sku_conditions.append(GoodsSku.price >= min_price)
    if max_price is not None:
        sku_conditions.append(GoodsSku.price <= max_price)
    if in_stock_only:
        sku_conditions.append(GoodsSku.stock > 0)
    if sku_conditions:
        query = query.filter(Goods.skus.any(and_(*sku_conditions)))
    if exclude_goods_ids:
        query = query.filter(Goods.id.notin_(exclude_goods_ids))

    total = query.count()

    # ---- 排序 ----
    if sort_by == "sales":
        sales_sub = (
            select(
                GoodsSku.goods_id.label("gid"),
                func.coalesce(func.sum(GoodsSku.sales), 0).label("total"),
            )
            .group_by(GoodsSku.goods_id)
            .subquery()
        )
        query = query.outerjoin(sales_sub, sales_sub.c.gid == Goods.id).order_by(
            func.coalesce(sales_sub.c.total, 0).desc(), Goods.id.desc()
        )
    elif sort_by == "new":
        query = query.order_by(Goods.created_at.desc(), Goods.id.desc())
    else:
        query = query.order_by(Goods.sort.asc(), Goods.id.desc())

    rows = query.offset((page - 1) * limit).limit(limit).all()

    cats = _category_map(db)
    return total, [_to_dict(g, cats) for g in rows]


def _parse_attrs(attrs: list[str] | None) -> list[tuple[str, str]]:
    """把 ["颜色:黑色", "尺码:M"] 解析成 [(名称, 值)]，顺便校验格式

    格式错就 400 而不是静默忽略 —— 前端拼错 key 时静默忽略会让人以为筛选生效了，
    实际返回了全量，排查起来非常费劲。
    """
    pairs: list[tuple[str, str]] = []
    for raw in attrs or []:
        text = (raw or "").strip()
        if not text:
            continue
        if ":" not in text and "：" not in text:
            raise BadRequestError(f"规格筛选格式应为「属性名:值」，收到的是「{text}」")
        # 全角冒号也认，前端从中文页面复制过来很常见
        name, value = re.split(r"[:：]", text, maxsplit=1)
        name, value = name.strip(), value.strip()
        if not name or not value:
            raise BadRequestError(f"规格筛选格式应为「属性名:值」，收到的是「{text}」")
        pairs.append((name, value))
    return pairs


def get_public(db: Session, goods_id: int) -> dict:
    """前台详情：下架或分类不可见的商品一律当不存在（不要暴露"有这个商品但不能看"）"""
    goods = db.query(Goods).filter(Goods.id == goods_id).first()
    if goods is None or not goods.is_on_sale:
        raise NotFoundError("商品不存在或已下架")
    if goods.category_id not in enabled_leaf_ids(db):
        raise NotFoundError("商品不存在或已下架")
    return _to_detail(goods, _category_map(db))


def count_by_category(db: Session, category_id: int) -> int:
    """该分类下有多少商品 —— 删除分类前的检查，category_service 会调用"""
    return db.query(Goods.id).filter(Goods.category_id == category_id).count()


# ==================== 增 ====================

def create(db: Session, data: GoodsCreate) -> dict:
    category = _get_category(db, data.category_id)
    rows = _clean_skus(data.skus, category)

    goods = Goods(
        name=_clean_name(data.name),
        category_id=category.id,
        cover_url=_check_url(data.cover_url, "封面图"),
        description=(data.description or "").strip() or None,
        is_on_sale=data.is_on_sale,
        # 和分类/轮播图不一样，商品不自动追加到末尾：
        # 列表是跨分类混排的（"今日推荐"也是），所以 sort 只能是全局权重，
        # 分类内的序号没有意义。默认 0 = 同权重时按 id 倒序 -> 新发的商品排最前，
        # 运营发布完立刻能看到；想置底就填个 999。
        sort=data.sort if data.sort is not None else 0,
    )
    for row in rows:
        goods.skus.append(GoodsSku(**row))

    db.add(goods)
    db.commit()
    db.refresh(goods)
    return _to_detail(goods, _category_map(db))


# ==================== 改 ====================

def _sync_skus(goods: Goods, rows: list[dict]) -> None:
    """按 spec_key 对账，而不是「删光重插」

    区别很大：删光重插会让所有 SKU 换新 id、销量归零 —— 运营只是改了个价钱，
    结果商品的"已售 1204"变成 0，这是事故级的体验。
    所以这里：对得上的就地更新（保留 id 和 sales），多出来的新增，没提交的删掉。
    """
    existing = {s.spec_key: s for s in goods.skus}
    keep_keys: set[str] = set()

    for row in rows:
        key = row["spec_key"]
        keep_keys.add(key)
        sku = existing.get(key)
        if sku is None:
            goods.skus.append(GoodsSku(**row))
        else:
            sku.specs = row["specs"]
            sku.price = row["price"]
            sku.stock = row["stock"]
            sku.image_url = row["image_url"]

    for key, sku in existing.items():
        if key not in keep_keys:
            goods.skus.remove(sku)     # delete-orphan 会真正删掉这一行


def update(db: Session, goods_id: int, data: GoodsUpdate) -> dict:
    goods = db.query(Goods).filter(Goods.id == goods_id).first()
    if goods is None:
        raise NotFoundError("商品不存在")

    # exclude_unset：只处理前端真正传上来的字段
    payload = data.model_dump(exclude_unset=True)

    for field in ("name", "category_id", "is_on_sale"):
        if field in payload and payload[field] is None:
            raise BadRequestError(f"{LABEL[field]}不能为空")

    # sort 传 null 视为不修改（列 NOT NULL）
    if "sort" in payload and payload["sort"] is None:
        payload.pop("sort")

    if "name" in payload:
        payload["name"] = _clean_name(payload["name"])
    if "cover_url" in payload:
        payload["cover_url"] = _check_url(payload["cover_url"], "封面图")
    if "description" in payload:
        payload["description"] = (payload["description"] or "").strip() or None

    # 分类变了 -> 规格必须按新分类重新校验
    category = (
        _get_category(db, payload["category_id"])
        if "category_id" in payload
        else _get_category(db, goods.category_id)
    )

    if "skus" in payload:
        raw = payload.pop("skus")
        rows = _clean_skus([SkuIn(**s) for s in raw], category) if raw else None
        if rows is None:
            raise BadRequestError("至少要有一个规格（SKU）")
        _sync_skus(goods, rows)
    elif "category_id" in payload and payload["category_id"] != goods.category_id:
        # 只改分类、没提交规格：拿现有规格去新分类下重新校验
        rebuilt = [
            SkuIn(specs=s.specs or {}, price=s.price, stock=s.stock, image_url=s.image_url)
            for s in goods.skus
        ]
        try:
            rows = _clean_skus(rebuilt, category)
        except BadRequestError as exc:
            raise BadRequestError(
                f"换成「{category.name}」后原规格不成立（{exc.message}），请重新设置规格"
            ) from exc
        _sync_skus(goods, rows)

    for key, value in payload.items():
        setattr(goods, key, value)

    db.commit()
    db.refresh(goods)
    return _to_detail(goods, _category_map(db))


def set_status(db: Session, goods_id: int, is_on_sale: bool) -> dict:
    """只切上架开关（列表上的开关），不走整包 update"""
    goods = db.query(Goods).filter(Goods.id == goods_id).first()
    if goods is None:
        raise NotFoundError("商品不存在")
    goods.is_on_sale = is_on_sale
    db.commit()
    db.refresh(goods)
    return _to_detail(goods, _category_map(db))


# ==================== 删 ====================

def remove(db: Session, goods_id: int) -> dict:
    """物理删除，连带删掉它的 SKU

    SKU 没有独立生命周期：脱离商品的规格行既不能被查询到、也不能被下单，
    留着只是脏数据，所以这里级联删干净（和「删分类不级联」刚好相反）。
    """
    goods = db.query(Goods).filter(Goods.id == goods_id).first()
    if goods is None:
        raise NotFoundError("商品不存在")

    name, sku_count = goods.name, len(goods.skus)
    db.delete(goods)
    db.commit()
    return {"message": "删除成功", "id": goods_id, "name": name, "deleted_skus": sku_count}
