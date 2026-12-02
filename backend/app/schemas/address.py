"""收货地址的请求 / 响应模型

三个约定和购物车一致：
    1. **没有 user_id**：从 token 解，前端传不了别人的地址
    2. 省市区三个 id 由前端三级联动给出，市 / 区可空（直辖市、港澳台的数据只有两级）
    3. 响应里带**拼好的中文**（region_text / full_address），
       前端不用自己再查一遍区划表
"""
from datetime import datetime

from pydantic import BaseModel, Field

# 手机号：1 开头 + 3~9 的第二位 + 9 位数字。
# 不追求覆盖所有号段（虚拟运营商每年都在加），但能挡住「123」这种明显不是号码的输入。
PHONE_PATTERN = r"^1[3-9]\d{9}$"


# ====== 入参 ======

class AddressCreate(BaseModel):
    """新增收货地址"""

    receiver: str = Field(min_length=1, max_length=50, description="收货人")
    phone: str = Field(pattern=PHONE_PATTERN, description="收货人手机号")
    province_id: int = Field(description="省（必填）")
    city_id: int | None = Field(default=None, description="市，直辖市 / 港澳台可空")
    district_id: int | None = Field(default=None, description="区县，可空")
    detail: str = Field(min_length=1, max_length=255, description="详细地址")
    is_default: bool = Field(default=False, description="是否设为默认地址")
    tag: str | None = Field(default=None, max_length=20, description="标签：家 / 公司")


class AddressUpdate(BaseModel):
    """修改收货地址

    全部可选 —— 前端只提交改过的字段，没提交的保持原值。
    注意这里没有 is_default：设默认走单独的 /{id}/default 接口，
    混在编辑里会让「保存地址」这一步有副作用，用户改个门牌号结果默认地址变了。
    """

    receiver: str | None = Field(default=None, min_length=1, max_length=50)
    phone: str | None = Field(default=None, pattern=PHONE_PATTERN)
    province_id: int | None = None
    city_id: int | None = None
    district_id: int | None = None
    detail: str | None = Field(default=None, min_length=1, max_length=255)
    tag: str | None = Field(default=None, max_length=20)


# ====== 出参 ======

class AddressOut(BaseModel):
    """一条收货地址

    province_name / city_name / district_name 是 JOIN 区划表拿到的中文名，
    region_text 是三级拼串，full_address 再加上详细地址 ——
    下单时直接把这个串抄进订单的 address 字段当快照。
    """

    id: int
    receiver: str
    phone: str
    province_id: int
    city_id: int | None = None
    district_id: int | None = None
    province_name: str = ""
    city_name: str = ""
    district_name: str = ""
    region_text: str = Field(default="", description="省市区，如「广东省 深圳市 南山区」")
    detail: str
    full_address: str = Field(default="", description="省市区 + 详细地址")
    is_default: bool = False
    tag: str | None = None
    created_at: datetime


class AddressListOut(BaseModel):
    """列表：默认地址排最前，其余按创建时间倒序"""

    items: list[AddressOut] = Field(default_factory=list)
    total: int = 0
    default_id: int | None = Field(default=None, description="默认地址 id，没有则为 null")
