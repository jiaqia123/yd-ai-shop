from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, Index, Integer, String, func

from app.db.postgres import Base


class Banner(Base):
    """轮播图表（云东AI购）

    字段说明：
        title      标题，后台列表里认人用，前台作为图片 alt（可访问性）
        image_url  图片地址，七牛返回的 URL，只存地址不存二进制
        link_url   点击跳转地址，可空（空=纯展示不可点）
        position   展示位：home=商城首页 / category=分类页
                   —— 一张表管多个位置，以后加「活动页」只加枚举值，不改表结构
        sort       排序值，越小越靠前；后台「上移/下移」就是交换相邻两行的 sort
        is_enabled 运营开关，关掉就立刻从所有前台消失（配合时间窗做双保险）
        start_at   定时上线，空=立即生效
        end_at     定时下线，空=永不下线
        created_at / updated_at  时间戳，updated_at 自动刷新

    is_live 是**计算出来**的，不落库：运营开关打开、且当前时间落在
    [start_at, end_at) 区间内才算「正在展示」。落库会随时间过期而变脏，
    只能定时任务去刷，没必要。
    """

    __tablename__ = "banners"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(100), nullable=False)
    image_url = Column(String(500), nullable=False)
    link_url = Column(String(500), nullable=True)
    position = Column(String(20), nullable=False, default="home", server_default="home")
    sort = Column(Integer, nullable=False, default=0, server_default="0")
    is_enabled = Column(Boolean, nullable=False, default=True, server_default="true")
    start_at = Column(DateTime, nullable=True)
    end_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    updated_at = Column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # 前台查询就是按「位置 + 排序」取的，建个联合索引
    __table_args__ = (Index("ix_banners_position_sort", "position", "sort"),)

    @property
    def is_live(self) -> bool:
        """当前是否处于展示期（时间窗与开关都不落库，按请求时刻现算）

        注意：start_at/end_at 是「无时区」的本地时间，与 datetime.now() 同源
        （数据库服务器和应用都在 Asia/Shanghai），这里不要混用 UTC。
        """
        if not self.is_enabled:
            return False

        now = datetime.now()
        if self.start_at is not None and now < self.start_at:
            return False
        if self.end_at is not None and now >= self.end_at:
            return False
        return True
