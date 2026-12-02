"""轮播图模块的业务规则

这里回答的全是「按什么规则做成」，跟 URL 无关：
    · 标题必须有内容（去空格后不能是空串）
    · 图片地址必须是 http(s):// 或站内路径，不允许 javascript: 之类
    · 跳转地址同上，可空；空 = 这张图不可点
    · 展示位只能是 home / category（白名单，防止拼错位置就"消失"）
    · 定时窗口必须 end_at > start_at
    · 新增时不给 sort，自动追加到该位置末尾
    · 上移/下移只在同一展示位内交换，到边界报错而不是静默不动
    · 前台只拿到「开关打开 + 当前在时间窗内」的图

不 import fastapi，不抛 HTTPException。
"""
from datetime import datetime

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.models.banners import Banner
from app.schemas.banners import BannerCreate, BannerUpdate
from app.service.exceptions import BadRequestError, NotFoundError

# 展示位白名单：以后加「活动页」就在这里加一个值
POSITIONS = ("home", "category")
POSITION_LABEL = {"home": "首页", "category": "分类页"}

# 允许的地址前缀。显式白名单，避免 javascript: / data: 这类能执行脚本的地址混进来
URL_PREFIXES = ("http://", "https://", "/")

# 更新时各字段的"传值"语义，见 BannerUpdate 的 docstring
REQUIRED_FIELDS = {"title", "image_url", "position", "is_enabled"}
LABEL = {
    "title": "标题",
    "image_url": "图片地址",
    "position": "展示位",
    "is_enabled": "启用状态",
    "sort": "排序",
}


# ==================== 内部工具 ====================

def _clean_title(value: str) -> str:
    title = (value or "").strip()
    if not title:
        raise BadRequestError("标题不能为空")
    return title


def _check_url(value: str, field: str, *, nullable: bool) -> str | None:
    """地址校验：必须 http(s):// 或站内绝对路径 /xxx

    空值处理：
        nullable=True  -> 空串/None 统一返回 None（表示"不跳转"）
        nullable=False -> 空值直接报错
    """
    url = (value or "").strip()
    if not url:
        if nullable:
            return None
        raise BadRequestError(f"{field}不能为空")

    # "//evil.com" 是协议相对地址，会跳到外部站点，这里一并拒掉
    if url.startswith("//") or not url.startswith(URL_PREFIXES):
        raise BadRequestError(
            f"{field}必须以 http://、https:// 或 / 开头（当前：{url[:30]}）"
        )
    return url


def _check_position(value: str) -> str:
    position = (value or "").strip()
    if position not in POSITIONS:
        raise BadRequestError(
            f"展示位只能是 {' / '.join(POSITIONS)}（当前：{position or '空'}）"
        )
    return position


def _check_window(start_at: datetime | None, end_at: datetime | None) -> None:
    """时间窗校验：结束必须晚于开始，否则这张图永远不可能展示"""
    if start_at and end_at and end_at <= start_at:
        raise BadRequestError("结束时间必须晚于开始时间")


def _next_sort(db: Session, position: str) -> int:
    """该展示位当前最大 sort + 1；一条都没有时从 0 开始"""
    current_max = (
        db.query(func.max(Banner.sort)).filter(Banner.position == position).scalar()
    )
    return 0 if current_max is None else int(current_max) + 1


# ==================== 查 ====================

def get_banner(db: Session, banner_id: int) -> Banner:
    banner = db.query(Banner).filter(Banner.id == banner_id).first()
    if banner is None:
        raise NotFoundError("轮播图不存在")
    return banner


def list_banners(
    db: Session,
    *,
    page: int = 1,
    limit: int = 10,
    keyword: str | None = None,
    position: str | None = None,
    is_enabled: bool | None = None,
) -> tuple[int, list[Banner]]:
    """后台分页查询，返回 (总数, 当前页)

    排序按 sort 升序、id 升序 —— 后台看到的顺序 = 前台展示顺序，
    运营调完顺序不用再去前台确认。
    """
    query = db.query(Banner)

    if keyword and keyword.strip():
        query = query.filter(Banner.title.ilike(f"%{keyword.strip()}%"))
    if position:
        query = query.filter(Banner.position == position)
    if is_enabled is not None:
        query = query.filter(Banner.is_enabled == is_enabled)

    total = query.count()
    rows = (
        query.order_by(Banner.sort.asc(), Banner.id.asc())
        .offset((page - 1) * limit)
        .limit(limit)
        .all()
    )
    return total, rows


def list_public(db: Session, *, position: str = "home", limit: int = 10) -> list[Banner]:
    """前台取轮播图：只要「开关打开 + 在时间窗内」的，按运营顺序返回

    时间条件与 Banner.is_live 保持一致（同一套语义，改一处必须改两处）。
    """
    now = datetime.now()
    return (
        db.query(Banner)
        .filter(
            Banner.position == position,
            Banner.is_enabled.is_(True),
            or_(Banner.start_at.is_(None), Banner.start_at <= now),
            or_(Banner.end_at.is_(None), Banner.end_at > now),
        )
        .order_by(Banner.sort.asc(), Banner.id.asc())
        .limit(limit)
        .all()
    )


# ==================== 增 ====================

def create(db: Session, data: BannerCreate) -> Banner:
    position = _check_position(data.position)
    banner = Banner(
        title=_clean_title(data.title),
        image_url=_check_url(data.image_url, "图片地址", nullable=False),
        link_url=_check_url(data.link_url, "跳转地址", nullable=True),
        position=position,
        sort=data.sort if data.sort is not None else _next_sort(db, position),
        is_enabled=data.is_enabled,
        start_at=data.start_at,
        end_at=data.end_at,
    )
    _check_window(banner.start_at, banner.end_at)

    db.add(banner)
    db.commit()
    db.refresh(banner)
    return banner


# ==================== 改 ====================

def update(db: Session, banner_id: int, data: BannerUpdate) -> Banner:
    banner = get_banner(db, banner_id)

    # exclude_unset：只处理前端真正传上来的字段
    payload = data.model_dump(exclude_unset=True)

    # 必填字段传 null -> 拒绝（否则会把 NOT NULL 列写坏）
    for field in REQUIRED_FIELDS & set(payload):
        if payload[field] is None:
            raise BadRequestError(f"{LABEL[field]}不能为空")

    # sort / is_enabled 列是 NOT NULL，传 null 视为「不修改」
    for field in ("sort", "is_enabled"):
        if field in payload and payload[field] is None:
            payload.pop(field)

    if "title" in payload:
        payload["title"] = _clean_title(payload["title"])
    if "image_url" in payload:
        payload["image_url"] = _check_url(payload["image_url"], "图片地址", nullable=False)
    if "link_url" in payload:
        payload["link_url"] = _check_url(payload["link_url"], "跳转地址", nullable=True)
    if "position" in payload:
        payload["position"] = _check_position(payload["position"])

    # 时间窗要拿「改完之后的整体」来校验：只改 start_at 也可能撞上老 end_at
    start_at = payload["start_at"] if "start_at" in payload else banner.start_at
    end_at = payload["end_at"] if "end_at" in payload else banner.end_at
    _check_window(start_at, end_at)

    for key, value in payload.items():
        setattr(banner, key, value)

    db.commit()
    db.refresh(banner)
    return banner


def move(db: Session, banner_id: int, direction: str) -> Banner:
    """上移 / 下移一位

    实现方式：先把同展示位的 sort 重排成 0..n-1（消除重复值和空洞），
    再和相邻行交换。这样即使运营手工填过一堆相同 sort，顺序也是确定的。
    """
    if direction not in ("up", "down"):
        raise BadRequestError("direction 只能是 up 或 down")

    banner = get_banner(db, banner_id)
    siblings = (
        db.query(Banner)
        .filter(Banner.position == banner.position)
        .order_by(Banner.sort.asc(), Banner.id.asc())
        .all()
    )

    index = next(i for i, b in enumerate(siblings) if b.id == banner.id)
    target = index - 1 if direction == "up" else index + 1

    if target < 0:
        raise BadRequestError("已经在最前面了，无法上移")
    if target >= len(siblings):
        raise BadRequestError("已经在最后面了，无法下移")

    for i, item in enumerate(siblings):
        item.sort = i
    siblings[index].sort, siblings[target].sort = target, index

    db.commit()
    db.refresh(banner)
    return banner


# ==================== 删 ====================

def remove(db: Session, banner_id: int) -> dict:
    """物理删除

    七牛上的图片**不跟着删**：同一张图可能被多条记录复用，
    而且误删无法恢复。要清理存储空间就定期跑脚本对比 key 集合。
    """
    banner = get_banner(db, banner_id)
    title = banner.title
    db.delete(banner)
    db.commit()
    return {"message": "删除成功", "id": banner_id, "title": title}
