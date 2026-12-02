from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    func,
)

from app.db.postgres import Base

# 层级常量：省 / 市 / 区
# 只到区县一级就够用了 —— 再往下的街道/社区对电商收货地址没有意义，
# 而且数据量会从 3000 条涨到 60 万条，收益为零。
LEVEL_LABEL = {1: "省", 2: "市", 3: "区"}
MIN_LEVEL = 1
MAX_LEVEL = 3


class Region(Base):
    """行政区划表（省 / 市 / 区三级，自关联）

    为什么 level 要落库，而不是像分类那样由 parent_id 现算：
        分类只有两级，父级为 NULL 就是一级，算得出来。
        区划不行 —— 直辖市（北京市）是省级，它的下级「东城区」直接就是区级，
        深度是 2 但层级是 3。按深度推层级会把东城区算成「市」。
        所以层级必须显式存，规则就一条：下级层级必须大于上级层级。

    字段说明：
        name        区划名，同一个上级下不允许重名
        parent_id   上级区划；NULL = 省级
        level       1=省 2=市 3=区，见 LEVEL_LABEL
        code        行政区划代码（GB/T 2260），如北京 110000、东城区 110101。
                    可空，但填了就必须唯一 —— 它是对外对接（物流、发票、统计）时的天然主键，
                    重复了后面查谁都不准。
        sort        同上级内的排序，越小越靠前；不传时追加到末尾
        is_enabled  运营开关，关掉后前台选不到，但下级记录仍在
    """

    __tablename__ = "regions"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(50), nullable=False)
    parent_id = Column(
        Integer,
        ForeignKey("regions.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    level = Column(SmallInteger, nullable=False, default=MIN_LEVEL, server_default="1")
    code = Column(String(12), nullable=True)
    sort = Column(Integer, nullable=False, default=0, server_default="0")
    is_enabled = Column(Boolean, nullable=False, default=True, server_default="true")
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    updated_at = Column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        # 树形查询就是「按上级分组、组内按 sort」，联合索引把这两步都覆盖
        Index("ix_regions_parent_sort", "parent_id", "sort"),
        Index("ix_regions_level", "level"),
        # 区划代码唯一（可空）。PG 的唯一索引允许多个 NULL，
        # 所以「没填代码」的区划可以有任意多条，不会互相打架。
        Index("uq_regions_code", "code", unique=True),
        # 层级只能是 1/2/3，业务层也校验，这里兜一道底，
        # 防止有人直接连库塞个 level=0 把整棵树搞乱
        CheckConstraint("level BETWEEN 1 AND 3", name="ck_regions_level"),
    )

    @property
    def level_label(self) -> str:
        """层级的中文标签，前台/后台都用它显示「省 / 市 / 区」徽标"""
        return LEVEL_LABEL.get(self.level, "")
