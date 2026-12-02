from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class FilterAttr(BaseModel):
    """二级分类的一个筛选属性，如 {name: "颜色", options: ["黑", "白"]}

    options 允许为空数组 —— 表示"这个维度要筛，但可选值还没定"，
    前台会退化成不显示这一项，不会报错。
    """

    name: str = Field(min_length=1, max_length=20, description="属性名，如「颜色」「尺码」")
    options: list[str] = Field(default_factory=list, description="可选值，如 ['黑','白']，可空")

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        name = (v or "").strip()
        if not name:
            raise ValueError("筛选属性名不能为空")
        return name

    @field_validator("options")
    @classmethod
    def _clean_options(cls, v: list[str]) -> list[str]:
        """去空格、丢空串、按顺序去重

        「黑, 黑 ,白」这种运营手输的内容直接落库，前台筛选条会出现两个「黑」，
        点哪个都对不上商品，所以在这里就规整掉。
        """
        seen: list[str] = []
        for item in v or []:
            val = (item or "").strip()
            if val and val not in seen:
                seen.append(val)
        return seen


# ====== 创建 ======

class CategoryCreate(BaseModel):
    """新增分类

    parent_id 不传 = 建一级分类；传了 = 建它下面的二级分类。
    sort 不传 = 自动追加到同父级末尾，运营不用自己算序号。
    """

    name: str = Field(min_length=1, max_length=50, description="分类名，同一父级下不能重名")
    parent_id: int | None = Field(default=None, description="上级分类 id，空=一级分类")
    image_url: str | None = Field(default=None, max_length=500, description="分类图标地址，可空")
    sort: int | None = Field(default=None, ge=0, le=9999, description="排序，越小越靠前；不传则追加到末尾")
    is_enabled: bool = Field(default=True, description="启用开关")
    filter_attrs: list[FilterAttr] | None = Field(
        default=None, description="二级分类的筛选属性；一级分类不允许传"
    )


# ====== 更新 ======

class CategoryUpdate(BaseModel):
    """修改分类：字段不传 = 不修改

    null 的语义分三类，容易踩：
        1. name / is_enabled / sort    -> 必填列，传 null 会被拒或视为不改（见 service）
        2. parent_id 传 null           -> **有意义的操作**：把这个二级分类提升为一级
        3. image_url / filter_attrs 传 null 或 [] -> 清空
    """

    name: str | None = Field(default=None, min_length=1, max_length=50)
    parent_id: int | None = Field(default=None, description="传 null = 提升为一级分类")
    image_url: str | None = Field(default=None, max_length=500)
    sort: int | None = Field(default=None, ge=0, le=9999)
    is_enabled: bool | None = None
    filter_attrs: list[FilterAttr] | None = None


# ====== 输出 ======

class CategoryOut(BaseModel):
    """单个分类（平铺场景用，带 parent_name 方便列表直接展示「上级」列）"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    parent_id: int | None = None
    parent_name: str | None = Field(default=None, description="上级分类名，一级分类为 null")
    image_url: str | None = None
    sort: int = 0
    is_enabled: bool = True
    level: int = Field(default=1, description="1=一级 / 2=二级")
    filter_attrs: list[FilterAttr] | None = None
    filter_summary: str | None = Field(default=None, description="筛选项摘要，如「类型、颜色」")
    created_at: datetime
    updated_at: datetime


class CategoryNode(CategoryOut):
    """树形节点：一级分类带 children，二级分类的 children 永远是空数组"""

    children: list["CategoryNode"] = Field(default_factory=list)


class CategoryPage(BaseModel):
    """分页结果（平铺，和轮播图保持同一套结构）"""

    total: int
    page: int
    limit: int
    items: list[CategoryOut]


class CategoryOption(BaseModel):
    """下拉选项：只给 id 和名字，够用且不会让前端误以为能改"""

    id: int
    name: str


# 自引用模型必须 rebuild，否则 CategoryNode.children 解析不到自己
CategoryNode.model_rebuild()
