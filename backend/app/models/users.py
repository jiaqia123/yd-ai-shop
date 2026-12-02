from sqlalchemy import Boolean, Column, DateTime, Integer, Numeric, String, func

from app.db.postgres import Base


class User(Base):
    """用户表（云东AI购）

    字段说明：
        username      用户名，唯一，必填
        password_hash 密码哈希，bcrypt 结果，绝不存明文
        phone         手机号，唯一，可空
        nickname      昵称（显示用，可空；为空时前端回退显示 username）
        avatar_url    头像地址，存七牛云返回的 URL
        balance       账户余额，Numeric(12,2) 避免浮点误差
        role          角色：admin=管理员（可进运营后台） / user=普通用户
        is_enabled    账号是否可用，False 表示已冻结，不允许登录
        created_at    创建时间
        updated_at    更新时间，任何修改自动刷新
    """

    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(50), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    phone = Column(String(20), unique=True, nullable=True, index=True)
    nickname = Column(String(50), nullable=True)
    avatar_url = Column(String(500), nullable=True)
    balance = Column(Numeric(12, 2), nullable=False, default=0, server_default="0")
    role = Column(String(20), nullable=False, default="user", server_default="user")
    is_enabled = Column(Boolean, nullable=False, default=True, server_default="true")
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    updated_at = Column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )
