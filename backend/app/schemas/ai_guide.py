from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GuideAction(StrictModel):
    type: Literal["select_goods", "select_sku", "add_to_cart", "buy_now", "change_address"]
    batch_id: str | None = None
    goods_id: int | None = Field(default=None, gt=0)
    sku_id: int | None = Field(default=None, gt=0)
    quantity: int = Field(default=1, ge=1, le=999)
    address_id: int | None = Field(default=None, gt=0)
    preview_id: str | None = None
    revision: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def required_action_fields(self):
        required = {
            "select_goods": ("goods_id", "batch_id"),
            "select_sku": ("goods_id", "sku_id"),
            "add_to_cart": ("goods_id", "sku_id"),
            "buy_now": ("goods_id", "sku_id"),
            "change_address": ("address_id",),
        }[self.type]
        if any(getattr(self, key) is None for key in required):
            raise ValueError("操作缺少必要参数")
        if self.type == "change_address" and ((self.preview_id is None) != (self.revision is None)):
            raise ValueError("确认卡ID与版本必须同时提供")
        return self


class GuideMessage(StrictModel):
    client_request_id: str = Field(min_length=8, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    text: str | None = Field(default=None, min_length=1, max_length=2000)
    action: GuideAction | None = None

    @model_validator(mode="after")
    def exactly_one(self):
        if (self.text is None) == (self.action is None):
            raise ValueError("text 与 action 必须且只能提供一个")
        if self.text is not None and not self.text.strip():
            raise ValueError("请输入需求")
        return self


class ClaimSession(StrictModel):
    session_id: str = Field(min_length=36, max_length=36)


class GuideSpeech(StrictModel):
    """要播报的一段文字（导购回复原文）"""
    text: str = Field(min_length=1, max_length=600)


class ConfirmCheckout(StrictModel):
    preview_id: str = Field(min_length=36, max_length=36)
    revision: int = Field(ge=1)
    client_request_id: str = Field(min_length=8, max_length=64)
