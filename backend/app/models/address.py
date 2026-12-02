"""收货地址表 `address`

一条记录 = 「某个人收快递用的一个地址」。

为什么省市区存三个 id（而不是只存 district_id）：
    district_id 顺着 parent_id 往上走两级确实能查出省和市，但那要三条 SQL
    或者一次自连接 —— 而地址列表是个人中心里被打开频率最高的表之一。
    前端三级联动选完本来就同时拿到三个 id，直接存下来，读的时候一次 JOIN 到位。
    代价是三个字段要保持层级一致，这层校验放在 service 里（见 address_service）。

为什么三者都可空，只有省必填：
    真实的行政区划不是严格的树。这批数据里：
        直辖市（北京）是 level 1，下级「东城区」直接就是 level 3，中间没有「市」这一级；
        台湾 / 港澳只到 level 2，没有区县。
    硬要求三级齐全，这些地方就存不进地址。所以：省必填，市/区按实际层级给。

唯一默认地址（部分唯一索引）：
    「一个人最多只能有一个默认地址」如果只写在 service 里，两个人同时点
    「设为默认」或者脚本批量导入时都能绕过。这里用
        CREATE UNIQUE INDEX ... ON address (user_id) WHERE is_default
    让数据库来保证。注意它只约束 is_default = true 的行，
    非默认地址可以有任意多个 —— 这正是「部分索引」的用处。

级联策略：
    user_id  CASCADE   —— 用户删了，他的收货地址没有保留价值（不是历史事实）
    region_id RESTRICT —— 地址上写着「广东省 深圳市 南山区」，区划被删掉这一行就
                          变成一串数字 id，无法还原。宁可拦住区划删除，也不能让
                          地址变成脏数据。对外的提示在 region_service.remove 里。
"""
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    text,
    func,
)
from sqlalchemy.orm import relationship

from app.db.postgres import Base

MAX_ADDRESSES = 20


class Address(Base):
    """收货地址

    字段说明：
        user_id      谁的地址
        receiver     收货人姓名
        phone        收货人手机号（和账号手机号无关，可以给家人买东西填别人的）
        province_id  省（必填）
        city_id      市（县/直辖市的地址可能没有这一级）
        district_id  区/县（台湾、港澳没有这一级）
        detail       详细地址：街道、门牌号
        is_default   是否默认地址，一个人最多一个（数据库部分唯一索引兜底）
        tag          标签：家 / 公司 / 学校，纯展示用，不参与任何逻辑
    """

    __tablename__ = "address"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    receiver = Column(String(50), nullable=False)
    phone = Column(String(20), nullable=False)
    province_id = Column(
        Integer, ForeignKey("regions.id", ondelete="RESTRICT"), nullable=False
    )
    city_id = Column(
        Integer, ForeignKey("regions.id", ondelete="RESTRICT"), nullable=True
    )
    district_id = Column(
        Integer, ForeignKey("regions.id", ondelete="RESTRICT"), nullable=True
    )
    detail = Column(String(255), nullable=False)
    is_default = Column(Boolean, nullable=False, default=False, server_default="false")
    tag = Column(String(20), nullable=True)
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    updated_at = Column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # 三个 relationship 都要显式给 foreign_keys，否则 SQLAlchemy 看到 address 到
    # regions 有三条外键，不知道该用哪一条，直接抛 AmbiguousForeignKeysError。
    province = relationship("Region", foreign_keys=[province_id], lazy="joined")
    city = relationship("Region", foreign_keys=[city_id], lazy="joined")
    district = relationship("Region", foreign_keys=[district_id], lazy="joined")

    __table_args__ = (
        # 部分唯一索引：只对 is_default = true 的行生效，保证"一人一默认"
        Index(
            "uq_address_one_default_per_user",
            "user_id",
            unique=True,
            postgresql_where=text("is_default"),
        ),
        Index("ix_address_user_default", "user_id", "is_default"),
    )

    @property
    def region_text(self) -> str:
        """省市区拼成中文：广东省 深圳市 南山区"""
        parts = [self.province.name if self.province else ""]
        if self.city is not None:
            parts.append(self.city.name)
        if self.district is not None:
            parts.append(self.district.name)
        return " ".join([p for p in parts if p])

    @property
    def full_address(self) -> str:
        """下单快照 / 列表展示用的完整地址：省市区 + 详细地址

        省和市同名时去掉重复（「北京市 北京市 东城区」→「北京市 东城区」）——
        直辖市的区划数据里省和市常常是一个名字。
        """
        names: list[str] = []
        for region in (self.province, self.city, self.district):
            if region is None:
                continue
            if names and names[-1] == region.name:
                continue
            names.append(region.name)
        return " ".join([*names, (self.detail or "").strip()]).strip()
