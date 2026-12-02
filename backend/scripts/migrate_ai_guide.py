"""把既有 AI 表保留数据迁入独立 schema；也支持空库首次初始化。"""
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

BUSINESS_TABLES = ("ai_guide_sessions", "ai_checkout_previews", "ai_guide_operations")
CHECKPOINT_TABLES = ("checkpoint_migrations", "checkpoints", "checkpoint_blobs", "checkpoint_writes")
AI_TABLES = BUSINESS_TABLES + CHECKPOINT_TABLES


def relocate_tables(conn, names, target_schema, source_schema="public"):
    """只移动白名单原表，随事务回滚；同名冲突时不覆盖、不合并数据。"""
    if target_schema == source_schema:
        raise ValueError("来源与目标 schema 不能相同")
    conn.execute(text("SELECT pg_advisory_xact_lock(19267, 2)"))
    conn.execute(text("SET LOCAL lock_timeout = '5s'"))
    inspector = inspect(conn)
    locations = {}
    for name in names:
        source = inspector.has_table(name, schema=source_schema)
        target = inspector.has_table(name, schema=target_schema)
        if source and target:
            raise RuntimeError(f"{source_schema}.{name} 与 {target_schema}.{name} 同时存在，已停止以避免覆盖数据。")
        locations[name] = source_schema if source else target_schema if target else None
    quote = conn.dialect.identifier_preparer.quote_identifier
    conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {quote(target_schema)}"))
    report = []
    for name, schema in locations.items():
        if schema is None:
            continue
        old_name = f"{quote(schema)}.{quote(name)}"
        oid = conn.execute(text("SELECT to_regclass(:name)::oid"), {"name": old_name}).scalar_one()
        count = conn.execute(text(f"SELECT count(*) FROM {old_name}")).scalar_one()
        if schema == source_schema:
            conn.execute(text(f"ALTER TABLE {old_name} SET SCHEMA {quote(target_schema)}"))
        new_name = f"{quote(target_schema)}.{quote(name)}"
        new_oid = conn.execute(text("SELECT to_regclass(:name)::oid"), {"name": new_name}).scalar_one()
        new_count = conn.execute(text(f"SELECT count(*) FROM {new_name}")).scalar_one()
        if (new_oid, new_count) != (oid, count):
            raise RuntimeError(f"{name} 迁移核验失败，事务将回滚。")
        report.append({"table": name, "rows": count, "oid": oid, "moved": schema == source_schema})
    return report


def migrate():
    import psycopg
    from app.db.postgres import engine
    from app.models.users import User  # noqa: F401
    from app.models.ai_guide import GuideSession, CheckoutPreview, GuideOperation
    from app.utils.guide_config import AI_GUIDE_SCHEMA
    from app.service.guide_agent_service import connection_string
    from langgraph.checkpoint.postgres import PostgresSaver

    checkpoint_dsn = connection_string()
    checkpoint_engine = create_engine("postgresql+psycopg://", creator=lambda: psycopg.connect(checkpoint_dsn))
    try:
        # 默认同库时，7 张既有表在同一事务中移动。商品、订单等业务表不在白名单中。
        with engine.begin() as conn:
            report = relocate_tables(conn, AI_TABLES, AI_GUIDE_SCHEMA)
            for model in (GuideSession, CheckoutPreview, GuideOperation):
                model.__table__.create(conn, checkfirst=True)
        # 配置了独立 checkpoint 数据库时，也整理那里的 checkpoint 表。
        with checkpoint_engine.begin() as conn:
            checkpoint_report = relocate_tables(conn, CHECKPOINT_TABLES, AI_GUIDE_SCHEMA)
        with PostgresSaver.from_conn_string(checkpoint_dsn) as saver:
            saver.setup()
        with engine.connect() as conn:
            assert all(inspect(conn).has_table(name, schema=AI_GUIDE_SCHEMA) for name in BUSINESS_TABLES)
            assert not any(inspect(conn).has_table(name, schema="public") for name in AI_TABLES)
        with checkpoint_engine.connect() as conn:
            assert all(inspect(conn).has_table(name, schema=AI_GUIDE_SCHEMA) for name in CHECKPOINT_TABLES)
            assert not any(inspect(conn).has_table(name, schema="public") for name in CHECKPOINT_TABLES)
        for item in report + [r for r in checkpoint_report if r["moved"]]:
            print(f"{AI_GUIDE_SCHEMA}.{item['table']}：{item['rows']} 行，原表身份与行数核验通过。")
        print("AI 表已独立到 ai_guide schema；未删除数据，未移动商品、用户或订单表。")
    finally:
        checkpoint_engine.dispose()


if __name__ == "__main__":
    migrate()
