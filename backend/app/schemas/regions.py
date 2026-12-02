from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class RegionCreate(BaseModel):
    """新增区划

    level 显式传，不从 parent_id 推：直辖市的区（东城区）挂在省级（北京市）下面，
    深度是 2、层级是 3，只能由调用方说清「我要建的是省、市还是区」。
    sort 不传 = 自动追加到同上级末尾。
    """

    name: str = Field(min_length=1, max_length=50, description="区划名，同一上级下不能重名")
    parent_id: int | None = Field(default=None, description="上级区划 id；空 = 省级")
    level: int = Field(default=1, ge=1, le=3, description="层级：1=省 2=市 3=区")
    code: str | None = Field(
        default=None, max_length=12, description="行政区划代码，如 110000；可空但必须唯一"
    )
    sort: int | None = Field(default=None, ge=0, le=9999, description="排序，越小越靠前；不传则追加")
    is_enabled: bool = Field(default=True, description="启用开关")


class RegionUpdate(BaseModel):
    """修改区划：字段不传 = 不修改

    null 的语义分三类：
        1. name / level / is_enabled  -> 必填列，传 null 直接拒
        2. parent_id 传 null          -> 有意义的操作：提升为省级
        3. code 传 null               -> 清空代码
    """

    name: str | None = Field(default=None, min_length=1, max_length=50)
    parent_id: int | None = Field(default=None, description="传 null = 提升为省级")
    level: int | None = Field(default=None, ge=1, le=3)
    code: str | None = Field(default=None, max_length=12)
    sort: int | None = Field(default=None, ge=0, le=9999)
    is_enabled: bool | None = None


class RegionOut(BaseModel):
    """单个区划（平铺列表用，带 parent_name 方便直接显示「上级」列）"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    parent_id: int | None = None
    parent_name: str | None = Field(default=None, description="上级区划名，省级为 null")
    level: int = Field(default=1, description="1=省 2=市 3=区")
    level_label: str = Field(default="省", description="层级中文名：省 / 市 / 区")
    code: str | None = Field(default=None, description="行政区划代码")
    sort: int = 0
    is_enabled: bool = True
    created_at: datetime
    updated_at: datetime


class RegionNode(RegionOut):
    """树形节点：省级带 children，children 里再带 children（最深三级）"""

    children: list["RegionNode"] = Field(default_factory=list)


class RegionPage(BaseModel):
    """分页结果（平铺，和分类/轮播图保持同一套结构）"""

    total: int
    page: int
    limit: int
    items: list[RegionOut]


# 自引用模型必须 rebuild，否则 RegionNode.children 解析不到自己
RegionNode.model_rebuild()
