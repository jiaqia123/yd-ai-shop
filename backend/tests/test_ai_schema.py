"""schema 整理仅在随机测试空间操作，验证原表、索引和会话恢复。"""
import os
from uuid import uuid4

import pytest
from sqlalchemy import inspect, text

from scripts.migrate_ai_guide import AI_TABLES, CHECKPOINT_TABLES, relocate_tables
from app.service.guide_agent_service import checkpoint_connection_string


@pytest.fixture
def spaces(ai_factory):
    engine = ai_factory.kw["bind"]
    source = "ai_guide_test_move_" + uuid4().hex
    target = source + "_ai"
    with engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{source}"'))
        conn.execute(text(f'CREATE SCHEMA "{target}"'))
    try:
        yield engine, source, target
    finally:
        with engine.begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{target}" CASCADE'))
            conn.execute(text(f'DROP SCHEMA "{source}" CASCADE'))


def seed_legacy(conn, schema):
    conn.execute(text(f'CREATE TABLE "{schema}".users (id integer PRIMARY KEY)'))
    conn.execute(text(f'INSERT INTO "{schema}".users VALUES (1)'))
    conn.execute(text(f'CREATE TABLE "{schema}".ai_guide_sessions (id integer PRIMARY KEY, user_id integer REFERENCES "{schema}".users(id))'))
    conn.execute(text(f'INSERT INTO "{schema}".ai_guide_sessions VALUES (11, 1)'))
    for name in AI_TABLES[1:]:
        foreign = f', session_id integer REFERENCES "{schema}".ai_guide_sessions(id)' if name in {"ai_checkout_previews", "ai_guide_operations"} else ""
        conn.execute(text(f'CREATE TABLE "{schema}"."{name}" (id serial PRIMARY KEY {foreign})'))
        values = "(session_id) VALUES (11)" if foreign else "DEFAULT VALUES"
        conn.execute(text(f'INSERT INTO "{schema}"."{name}" {values}'))


def test_move_preserves_rows_foreign_keys_indexes_and_is_repeatable(spaces):
    engine, source, target = spaces
    with engine.begin() as conn:
        seed_legacy(conn, source)
    with engine.begin() as conn:
        first = relocate_tables(conn, AI_TABLES, target, source)
    assert len(first) == 7 and all(r["moved"] and r["rows"] == 1 for r in first)
    with engine.begin() as conn:
        second = relocate_tables(conn, AI_TABLES, target, source)
        assert [r["oid"] for r in second] == [r["oid"] for r in first]
        assert all(not r["moved"] for r in second)
        inspector = inspect(conn)
        assert inspector.has_table("users", schema=source)
        assert not any(inspector.has_table(n, schema=source) for n in AI_TABLES)
        fk = inspector.get_foreign_keys("ai_guide_operations", schema=target)[0]
        assert fk["referred_schema"] == target
        user_fk = inspector.get_foreign_keys("ai_guide_sessions", schema=target)[0]
        assert user_fk["referred_schema"] == source
        # PostgreSQL 自动随原表移动所属序列和索引。
        assert conn.execute(text("SELECT to_regclass(:name)"), {"name": target + ".checkpoints_id_seq"}).scalar()
        assert inspector.get_pk_constraint("checkpoints", schema=target)["constrained_columns"] == ["id"]
        assert conn.execute(text(f'INSERT INTO "{target}".checkpoints DEFAULT VALUES RETURNING id')).scalar() == 2


def test_schema_conflict_never_overwrites_or_partly_moves(spaces):
    engine, source, target = spaces
    with engine.begin() as conn:
        seed_legacy(conn, source)
        conn.execute(text(f'CREATE TABLE "{target}".checkpoint_writes (id integer)'))
    with pytest.raises(RuntimeError, match="同时存在"):
        with engine.begin() as conn:
            relocate_tables(conn, AI_TABLES, target, source)
    with engine.connect() as conn:
        assert all(inspect(conn).has_table(n, schema=source) for n in AI_TABLES)
        assert not inspect(conn).has_table("ai_guide_sessions", schema=target)


def test_move_transaction_can_roll_back(spaces):
    engine, source, target = spaces
    with engine.begin() as conn:
        seed_legacy(conn, source)
    with pytest.raises(RuntimeError, match="模拟失败"):
        with engine.begin() as conn:
            relocate_tables(conn, AI_TABLES, target, source)
            raise RuntimeError("模拟失败")
    with engine.connect() as conn:
        assert all(inspect(conn).has_table(n, schema=source) for n in AI_TABLES)
        assert not any(inspect(conn).has_table(n, schema=target) for n in AI_TABLES)


def test_checkpoint_setup_and_restore_use_only_target_schema(spaces):
    from langgraph.checkpoint.base import empty_checkpoint
    from langgraph.checkpoint.postgres import PostgresSaver
    engine, _, target = spaces
    base = os.environ["AI_GUIDE_TEST_DATABASE_URL"].replace("postgresql+psycopg2://", "postgresql://", 1)
    dsn = checkpoint_connection_string(base, schema=target)
    config = {"configurable": {"thread_id": uuid4().hex, "checkpoint_ns": ""}}
    with engine.connect() as conn:
        original_public = set(inspect(conn).get_table_names(schema="public"))
    with PostgresSaver.from_conn_string(dsn) as saver:
        saver.setup()
        saver.setup()  # 重复初始化不创建额外空间或表。
        checkpoint = empty_checkpoint()
        checkpoint["channel_values"] = {"example": "保留的会话状态"}
        checkpoint["channel_versions"] = {"example": "1"}
        config = saver.put(config, checkpoint, {"source": "input", "step": 0}, {"example": "1"})
    with PostgresSaver.from_conn_string(dsn) as saver:
        assert saver.get_tuple(config).checkpoint["channel_values"]["example"] == "保留的会话状态"
    with engine.connect() as conn:
        assert set(inspect(conn).get_table_names(schema=target)) == set(CHECKPOINT_TABLES)
        assert set(inspect(conn).get_table_names(schema="public")) == original_public


def test_checkpoint_connection_excludes_public_fallback():
    from psycopg.conninfo import conninfo_to_dict
    dsn = checkpoint_connection_string("dbname=unused options='-cstatement_timeout=10000'")
    options = conninfo_to_dict(dsn)["options"]
    assert "-cstatement_timeout=10000" in options
    assert options.endswith("-csearch_path=ai_guide") and "public" not in options
