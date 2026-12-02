from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB

from app.db.postgres import Base


class Category(Base):
    """商品分类表（云东AI购）—— 只做两级

    为什么锁死两级，而不是任意层级树：
        电商的导航深度基本就是「一级分大类、二级分小类」，再深的层级用户点不进去，
        而无限层级要处理路径枚举、移动子树、面包屑拼装，复杂度全是白花的。
        所以 parent_id 只允许指向一个 parent_id 为 NULL 的分类（即一级），
        这条规则写在 category_service 里，数据库层再加个 RESTRICT 兜底。

    字段说明：
        name         分类名，同一个父级下不允许重名
        parent_id    上级分类；NULL = 一级分类
        image_url    分类图标（七牛地址），可空
        sort         同父级内的排序，越小越靠前；不传时追加到末尾
        is_enabled   运营开关，关掉后前台看不到，但子分类记录仍在
        filter_attrs 二级分类的筛选属性，JSONB 存 [{"name":"颜色","options":["黑","白"]}]
                     —— 一级分类不允许有值（前台只有二级才做筛选）

    为什么 filter_attrs 用 JSONB 而不是再开一张表：
        它是「跟着分类走的一小段配置」，没有独立生命周期、不会被别处引用、
        也不需要单独查询某个属性名。开表要写 join、要级联删除、要防止孤儿行，
        换来的只是结构更"正规"，对当前规模没有收益。真要做成可复用的属性库
        （跨分类共享、统一维护取值）时再迁表不迟，那时 JSONB 内容可以整体搬过去。
    """

    __tablename__ = "categories"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(50), nullable=False)
    parent_id = Column(
        Integer,
        ForeignKey("categories.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    image_url = Column(String(500), nullable=True)
    sort = Column(Integer, nullable=False, default=0, server_default="0")
    is_enabled = Column(Boolean, nullable=False, default=True, server_default="true")
    filter_attrs = Column(JSONB, nullable=True)
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    updated_at = Column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # 树形查询就是「按父级分组、组内按 sort」，联合索引直接把这两步都覆盖
    __table_args__ = (Index("ix_categories_parent_sort", "parent_id", "sort"),)

    @property
    def level(self) -> int:
        """层级：一级=1，二级=2（不落库，由 parent_id 现算）"""
        return 1 if self.parent_id is None else 2

    @property
    def filter_summary(self) -> str | None:
        """筛选属性的展示串，如「类型、颜色」

        后台列表和前台筛选条都要用，放模型上算一次，
        免得前端每个地方各拼一遍、拼法还不一样。
        """
        if not self.filter_attrs:
            return None
        names = [a.get("name") for a in self.filter_attrs if isinstance(a, dict) and a.get("name")]
        return "、".join(names) if names else None
