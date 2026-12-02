from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

POSITION_DESC = "展示位：home=首页 / category=分类页"


# ====== 创建 ======

class BannerCreate(BaseModel):
    """新增轮播图

    sort 不传 = 自动追加到该展示位的末尾（当前最大 sort + 1），
    这样运营连排序值都不用想，点「新增」就在最后一张。
    """

    title: str = Field(min_length=1, max_length=100, description="标题，后台识别用，也作为图片 alt")
    image_url: str = Field(min_length=1, max_length=500, description="图片地址（七牛返回的 URL）")
    link_url: str | None = Field(default=None, max_length=500, description="点击跳转地址，空=不可点")
    position: str = Field(default="home", max_length=20, description=POSITION_DESC)
    sort: int | None = Field(default=None, ge=0, le=9999, description="排序，越小越靠前；不传则追加到末尾")
    is_enabled: bool = Field(default=True, description="运营开关")
    start_at: datetime | None = Field(default=None, description="定时上线，空=立即生效")
    end_at: datetime | None = Field(default=None, description="定时下线，空=永不下线")


# ====== 更新 ======

class BannerUpdate(BaseModel):
    """修改轮播图：字段不传 = 不修改

    三种"传值"语义，容易被误用，这里说清楚：
        1. title / image_url / position / is_enabled -> 必填字段，传 null 会被拒（400）
        2. sort                                      -> 传 null 视为不修改（列是 NOT NULL）
        3. link_url / start_at / end_at               -> 传 null 或 "" 表示清空
    """

    title: str | None = Field(default=None, min_length=1, max_length=100)
    image_url: str | None = Field(default=None, min_length=1, max_length=500)
    link_url: str | None = Field(default=None, max_length=500)
    position: str | None = Field(default=None, max_length=20)
    sort: int | None = Field(default=None, ge=0, le=9999)
    is_enabled: bool | None = None
    start_at: datetime | None = None
    end_at: datetime | None = None


class BannerMoveIn(BaseModel):
    """上移 / 下移一个位置（只跟同展示位的相邻行交换）"""

    direction: Literal["up", "down"] = Field(description="up=上移（更靠前） / down=下移")


# ====== 输出 ======

class BannerOut(BaseModel):
    """对外返回：附带 is_live，前端不用自己算时间窗"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    image_url: str
    link_url: str | None = None
    position: str = "home"
    sort: int = 0
    is_enabled: bool = True
    start_at: datetime | None = None
    end_at: datetime | None = None
    is_live: bool = Field(default=False, description="当前是否正在展示（开关开 + 在时间窗内）")
    created_at: datetime
    updated_at: datetime


class BannerPage(BaseModel):
    """分页结果"""

    total: int
    page: int
    limit: int
    items: list[BannerOut]
