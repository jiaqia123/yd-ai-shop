"""orders 表补两列：remark（买家备注）、paid_at（付款时间）

为什么需要这个脚本：
    `Base.metadata.create_all()` 只做「表不存在就建」，**不会给已存在的表加列**。
    orders 表在库里早就有数据了（24 条演示订单），直接改模型不会生效，
    运行时一查 remark 就报 UndefinedColumn。

为什么不做成启动时自动迁移：
    自动 ALTER 在多人开发 / 生产环境上是很危险的东西 ——
    改错一个字段类型，服务一重启表就变形了。建表可以自动（幂等且只发生一次），
    改表必须显式执行、看得到输出。

用法（在 backend 目录下）：
    python scripts/migrate_20261021_orders_extra.py

可重复执行：PostgreSQL 支持 ADD COLUMN IF NOT EXISTS。
"""
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import text  # noqa: E402

from dotenv import load_dotenv  # noqa: E402

load_dotenv(BACKEND_DIR / ".env")

from app.db.postgres import engine  # noqa: E402

# 列名 -> 类型。两列都允许 NULL：老订单没有备注、后台补录的单子没有付款时间
COLUMNS = {
    "remark": "VARCHAR(200)",
    "paid_at": "TIMESTAMP WITHOUT TIME ZONE",
}


def main() -> None:
    with engine.begin() as conn:
        for name, sql_type in COLUMNS.items():
            exists = conn.execute(
                text(
                    "SELECT 1 FROM information_schema.columns "
                    "WHERE table_name = 'orders' AND column_name = :name"
                ),
                {"name": name},
            ).first()
            if exists:
                print(f"[skip] orders.{name} 已存在")
                continue
            conn.execute(text(f"ALTER TABLE orders ADD COLUMN {name} {sql_type}"))
            print(f"[ok]   已添加 orders.{name} {sql_type}")

        rows = conn.execute(
            text(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_name = 'orders' ORDER BY ordinal_position"
            )
        ).all()
        print("\norders 当前列：")
        print("  " + ", ".join(f"{c}" for c, _ in rows))


if __name__ == "__main__":
    main()
