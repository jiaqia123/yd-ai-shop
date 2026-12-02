"""建埋点事件表（幂等）：track_events

只动这一张新表，不碰 users / goods / 任何现有表。
    python scripts/migrate_track.py

说明：main.py 启动时的 Base.metadata.create_all 也会建它（router 导入链会把
模型注册进 metadata），这个脚本是给"不启动服务、单独建表"的场景用的，
比如先攒数据的 CI 或手工运维。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from sqlalchemy import inspect, text  # noqa: E402

from app.db.postgres import engine  # noqa: E402
from app.models.goods import Goods  # noqa: E402,F401  （外键要用到 goods 表）
from app.models.track import TrackEvent  # noqa: E402,F401
from app.models.users import User  # noqa: E402,F401  （外键要用到 users 表）


def migrate() -> None:
    TrackEvent.__table__.create(engine, checkfirst=True)

    inspector = inspect(engine)
    if not inspector.has_table("track_events"):
        raise RuntimeError("track_events 没有建出来")
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT count(*) FROM track_events")).scalar_one()
        cols = [c["name"] for c in inspector.get_columns("track_events")]
        idx = [i["name"] for i in inspector.get_indexes("track_events")]
    print(f"track_events {rows} 行，{len(cols)} 列，索引 {len(idx)} 个，表已就绪。")
    print("列：" + ", ".join(cols))
    print("索引：" + ", ".join(sorted(idx)))


if __name__ == "__main__":
    migrate()
