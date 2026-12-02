import os
from pathlib import Path
from urllib.parse import quote_plus

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

# 加载 backend/.env
# 按文件位置定位，保证从任何目录启动 uvicorn 都能读到配置
load_dotenv(Path(__file__).resolve().parents[2] / ".env")

# 兜底默认值 = 本机库（Docker 容器 pg-local，5432）；正常情况以 backend/.env 为准
# 用 localhost 而不是 127.0.0.1：IDEA 的端口转发会占住 IPv4 回环的 5432（详见 .env 注释）
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASSWORD = os.getenv("DB_PASSWORD", "postgres")
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "5432")
DB_NAME = os.getenv("DB_NAME", "yd_ai_shop")

SQLALCHEMY_DATABASE_URL = (
    f"postgresql+psycopg2://{DB_USER}:{quote_plus(DB_PASSWORD)}"
    f"@{DB_HOST}:{DB_PORT}/{DB_NAME}"
)

engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    pool_pre_ping=True,  # 取连接前先探测，避免用到已断开的连接
    pool_recycle=3600,  # 1 小时回收，避免空闲超时
    echo=os.getenv("SQL_ECHO", "0") == "1",  # SQL_ECHO=1 时打印 SQL
)

# 创建 SessionLocal 类
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# 创建 Base 类
class Base(DeclarativeBase):
    pass

# 创建 get_db 函数
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
