"""建客服库表（idempotent）：cs schema + cs_sessions / cs_messages / cs_tickets。

后端启动时 lifespan 里也会做同样的事，这个脚本是给两种情况用的：
  1. 不想重启服务，只想先把表建出来（比如先跑数据核对）
  2. CI / 新环境初始化，想显式看到"建了哪些表"

不动 users / orders 等既有表。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from sqlalchemy import inspect, text  # noqa: E402

from app.db.postgres import engine  # noqa: E402
from app.models.customer_service import CsMessage, CsSession, CsTicket  # noqa: E402,F401
from app.models.users import User  # noqa: E402,F401  （外键要用到 users 表）
from app.utils.cs_config import CS_SCHEMA  # noqa: E402


def migrate() -> None:
    with engine.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {CS_SCHEMA}"))
        CsSession.__table__.create(conn, checkfirst=True)
        CsMessage.__table__.create(conn, checkfirst=True)
        CsTicket.__table__.create(conn, checkfirst=True)

    inspector = inspect(engine)
    for name in ("cs_sessions", "cs_messages", "cs_tickets"):
        if not inspector.has_table(name, schema=CS_SCHEMA):
            raise RuntimeError(f"{CS_SCHEMA}.{name} 没有建出来")
    with engine.connect() as conn:
        sessions = conn.execute(text(f"SELECT count(*) FROM {CS_SCHEMA}.cs_sessions")).scalar_one()
        messages = conn.execute(text(f"SELECT count(*) FROM {CS_SCHEMA}.cs_messages")).scalar_one()
    print(f"{CS_SCHEMA}.cs_sessions {sessions} 行 / {CS_SCHEMA}.cs_messages {messages} 行，表已就绪。")
    with engine.connect() as conn:
        tickets = conn.execute(text(f"SELECT count(*) FROM {CS_SCHEMA}.cs_tickets")).scalar_one()
    print(f"{CS_SCHEMA}.cs_tickets {tickets} 行。")


if __name__ == "__main__":
    migrate()
