"""建经营分析表（幂等）：biz_analysis_runs

只动这一张新表，不碰 users / orders / cs_*。
    python scripts/migrate_analysis.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from sqlalchemy import inspect, text  # noqa: E402

from app.db.postgres import engine  # noqa: E402
from app.models.analysis import BizAnalysisRun  # noqa: E402,F401
from app.models.users import User  # noqa: E402,F401  （外键要用到 users 表）


def migrate() -> None:
    BizAnalysisRun.__table__.create(engine, checkfirst=True)

    inspector = inspect(engine)
    if not inspector.has_table("biz_analysis_runs"):
        raise RuntimeError("biz_analysis_runs 没有建出来")
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT count(*) FROM biz_analysis_runs")).scalar_one()
        cols = [c["name"] for c in inspector.get_columns("biz_analysis_runs")]
    print(f"biz_analysis_runs {rows} 行，{len(cols)} 列，表已就绪。")
    print("列：" + ", ".join(cols))


if __name__ == "__main__":
    migrate()
