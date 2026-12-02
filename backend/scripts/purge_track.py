"""按日期清理埋点事件（手动跑，项目约定"先不删"，这是唯一的删除入口）

    python scripts/purge_track.py --before 2026-01-01     # 删 2026-01-01 之前的
    python scripts/purge_track.py --before 2026-01-01 --dry-run   # 只看会删多少行

为什么只提供脚本、不提供接口：埋点是历史事实，误删无法恢复（没有回收站），
所以刻意不给任何 HTTP 入口；要删必须登录服务器、敲命令、看清楚日期再回车。
删除按 created_at 范围走 ix_track_created 索引，分批提交避免长事务锁表。
"""
import sys
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

import argparse  # noqa: E402

from sqlalchemy import text  # noqa: E402

from app.db.postgres import engine  # noqa: E402

BATCH = 5000


def purge(before: str, dry_run: bool) -> None:
    day = datetime.strptime(before, "%Y-%m-%d")
    # 北京时间当天 00:00（带时区），与 track_service 的"一天"口径一致
    TZ_CN = timezone(timedelta(hours=8))
    cutoff = datetime.combine(day, time.min, tzinfo=TZ_CN)

    with engine.connect() as conn:
        total = conn.execute(
            text("SELECT count(*) FROM track_events WHERE created_at < :c"),
            {"c": cutoff},
        ).scalar_one()
        print(f"{before}（北京时间零点）之前的埋点事件：{total} 行")

        if dry_run:
            print("dry-run，未删除。去掉 --dry-run 再执行。")
            return
        if total == 0:
            return

        deleted = 0
        while True:
            r = conn.execution_options(isolation_level="AUTOCOMMIT").execute(
                text(
                    "DELETE FROM track_events WHERE id IN ("
                    "  SELECT id FROM track_events WHERE created_at < :c LIMIT :b)"
                ),
                {"c": cutoff, "b": BATCH},
            )
            if r.rowcount == 0:
                break
            deleted += r.rowcount
            print(f"  已删 {deleted}/{total}")
        print(f"完成：共删除 {deleted} 行（截止 {cutoff.isoformat()}）")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="按日期清理埋点事件")
    ap.add_argument("--before", required=True, help="删除该日期（含当天）之前的所有事件，格式 YYYY-MM-DD")
    ap.add_argument("--dry-run", action="store_true", help="只统计不删除")
    args = ap.parse_args()
    purge(args.before, args.dry_run)
