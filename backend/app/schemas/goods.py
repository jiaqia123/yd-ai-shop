from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

# 价格上限跟 Numeric(10,2) 对齐，超了数据库会直接报错，不如在入口就拦住
MAX_PRICE = Decimal("99999999.99")


# ====== 入参：SKU ======

class SkuIn(BaseModel):
    """一个 SKU：规格组合 + 价格 + 库存

    specs 用 dict 而不是字符串，比如 {"颜色": "黑", "规格": "128G"} ——
    键是分类配的筛选属性名。空 dict 表示「这个商品不区分规格」，
    此时一个商品只允许有一个 SKU。

    注意这里**没有 sales**：销量是下单产生的历史数据，后台不能随手改，
    否则统计口径就乱了。编辑商品时按 spec_key 对上的 SKU 会保留原销量。
    """

    specs: dict[str, str] = Field(default_factory=dict, description="规格组合，如 {'颜色':'黑'}；空=不区分规格")
    price: Decimal = Field(gt=0, le=MAX_PRICE, description="售价，最多两位小数")
    stock: int = Field(default=0, ge=0, le=999999, description="可售库存")
    image_url: str | None = Field(default=None, max_length=500, description="该 SKU 的图，空=用商品封面")

    @field_validator("specs")
    @classmethod
    def _clean_specs(cls, v: dict[str, str]) -> dict[str, str]:
        """去空格、丢空值：{" 颜色 ": " 黑 "} -> {"颜色": "黑"}"""
        cleaned: dict[str, str] = {}
        for key, value in (v or {}).items():
            k = (key or "").strip()
            val = (value or "").strip()
            if k and val:
                cleaned[k] = val
        return cleaned

    @field_validator("price")
    @classmethod
    def _check_price(cls, v: Decimal) -> Decimal:
        # 电商定价就两位小数，多传的小数位四舍五入掉，别让数据库悄悄截断
        return v.quantize(Decimal("0.01"))


# ====== 创建 / 更新 ======

class GoodsCreate(BaseModel):
    """发布商品

    category_id 必须是二级分类；skus 至少一条。
    不传 sort = 自动追加到该分类末尾。
    """

    name: str = Field(min_length=1, max_length=100, description="商品名")
    category_id: int = Field(description="所属分类 id，必须是二级分类")
    cover_url: str | None = Field(default=None, max_length=500, description="封面图地址")
    description: str | None = Field(default=None, max_length=5000, description="商品详情，纯文本")
    is_on_sale: bool = Field(default=True, description="上架开关")
    sort: int | None = Field(
        default=None, ge=0, le=99999,
        description="全局排序权重，越小越靠前；不传=0（同权重按新到旧，所以新商品在最前）",
    )
    skus: list[SkuIn] = Field(min_length=1, description="至少一个 SKU")


class GoodsUpdate(BaseModel):
    """修改商品：字段不传 = 不修改

    skus 的处理和别的字段不一样，值得单独说：
        传了就做「全量对账」—— 按 spec_key 跟库里现有行比对，
        同一个组合保留原 id 和销量、只更新价格库存；库里没有的新增；
        这次没提交的删除。所以前端可以整张 SKU 表格提交，不用担心把销量清零。
    """

    name: str | None = Field(default=None, min_length=1, max_length=100)
    category_id: int | None = Field(default=None, description="改成另一个二级分类")
    cover_url: str | None = Field(default=None, max_length=500)
    description: str | None = Field(default=None, max_length=5000)
    is_on_sale: bool | None = None
    sort: int | None = Field(default=None, ge=0, le=99999)
    skus: list[SkuIn] | None = Field(default=None, description="传了 = 全量替换（按规格组合对账）")


class GoodsStatusIn(BaseModel):
    """只切上架开关（列表上的那个开关用）"""

    is_on_sale: bool = Field(description="true=上架 / false=下架")


# ====== 输出 ======

class SkuOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    specs: dict[str, str] | None = None
    spec_text: str = Field(default="默认", description="展示用规格串，如「黑 / 128G」")
    price: float = 0
    stock: int = 0
    sales: int = 0
    image_url: str | None = None


class GoodsOut(BaseModel):
    """列表项：价格/库存/销量都是 SKU 聚合出来的，不落库"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    category_id: int
    category_name: str | None = None
    category_path: str | None = Field(default=None, description="「数码电器 / 耳机」")
    cover_url: str | None = None
    description: str | None = None
    is_on_sale: bool = True
    sort: int = 0
    min_price: float = Field(default=0, description="最低价（前台显示「xx 起」）")
    max_price: float = 0
    total_stock: int = 0
    total_sales: int = 0
    sku_count: int = 0
    is_sold_out: bool = False
    created_at: datetime
    updated_at: datetime


class GoodsDetail(GoodsOut):
    """详情：额外带整张 SKU 表（编辑弹窗要用）"""

    skus: list[SkuOut] = Field(default_factory=list)


class GoodsPage(BaseModel):
    total: int
    page: int
    limit: int
    items: list[GoodsOut]
