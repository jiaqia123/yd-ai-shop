"""AI测试只使用显式指定数据库中的随机隔离schema。禁止回落默认业务库。"""
import os
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture(scope="module")
def ai_factory():
    url = os.getenv("AI_GUIDE_TEST_DATABASE_URL")
    if not url or os.getenv("AI_GUIDE_TEST_ALLOW_SCHEMA") != "1":
        pytest.skip("需显式配置隔离schema测试连接，不允许回落业务库")
    from app.db.postgres import Base
    from app.utils.guide_config import AI_GUIDE_SCHEMA
    from app.models import users, goods, categories, cart, address, regions, orders, ai_guide  # noqa: F401
    schema = "ai_guide_test_" + uuid4().hex
    ai_schema = schema + "_ai"
    admin = create_engine(url)
    with admin.begin() as c:
        c.execute(text(f'CREATE SCHEMA "{schema}"'))
        c.execute(text(f'CREATE SCHEMA "{ai_schema}"'))
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"},
                           execution_options={"schema_translate_map": {None: schema, AI_GUIDE_SCHEMA: ai_schema}})
    try:
        Base.metadata.create_all(engine)
        yield sessionmaker(bind=engine, expire_on_commit=False)
    finally:
        engine.dispose()
        with admin.begin() as c:
            c.execute(text(f'DROP SCHEMA "{ai_schema}" CASCADE'))
            c.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


@pytest.fixture
def shop(ai_factory, monkeypatch):
    from app.models.users import User
    from app.models.goods import Goods, GoodsSku
    from app.models.categories import Category
    from app.models.address import Address
    from app.models.regions import Region
    from app.models.ai_guide import GuideSession, new_id, utcnow
    from app.service import guide_service, guide_tool_service
    from datetime import timedelta
    monkeypatch.setenv("AI_GUIDE_ENABLED", "1")
    monkeypatch.setattr(guide_service, "SessionLocal", ai_factory)
    monkeypatch.setattr(guide_tool_service, "SessionLocal", ai_factory)
    with ai_factory() as db:
        u = User(username=new_id(), password_hash="test-only", balance=1000, is_enabled=True, role="user")
        other = User(username=new_id(), password_hash="test-only", balance=0, is_enabled=True, role="user")
        parent = Category(name="鞋包", is_enabled=True)
        db.add_all([u, other, parent]); db.flush()
        cat = Category(name="运动鞋", parent_id=parent.id, is_enabled=True)
        province = Region(name="浙江省", level=1)
        db.add_all([cat, province]); db.flush()
        city = Region(name="杭州市", level=2, parent_id=province.id)
        db.add(city); db.flush()
        g = Goods(name="测试通勤鞋", category_id=cat.id, is_on_sale=True, description="日常通勤使用")
        db.add(g); db.flush()
        skus = [GoodsSku(goods_id=g.id, specs={"颜色": "黑色", "尺码": "41"}, spec_key="颜色=黑色|尺码=41", price=200, stock=10),
                GoodsSku(goods_id=g.id, specs={"颜色": "黑色", "尺码": "42"}, spec_key="颜色=黑色|尺码=42", price=350, stock=10),
                GoodsSku(goods_id=g.id, specs={"颜色": "白色", "尺码": "42"}, spec_key="颜色=白色|尺码=42", price=100, stock=0)]
        a = Address(user_id=u.id, receiver="测试收货人", phone="13800000000", province_id=province.id, city_id=city.id, detail="隔离测试地址一", is_default=True)
        a2 = Address(user_id=u.id, receiver="测试收货人", phone="13800000001", province_id=province.id, city_id=city.id, detail="隔离测试地址二", is_default=False)
        foreign = Address(user_id=other.id, receiver="其他用户", phone="13800000002", province_id=province.id, detail="其他地址", is_default=True)
        session = GuideSession(id=new_id(), user_id=u.id, view={}, messages=[], revision=0, expires_at=utcnow()+timedelta(days=1))
        db.add_all([*skus, a, a2, foreign, session]); db.commit()
        return dict(factory=ai_factory, user_id=u.id, other_id=other.id, goods_id=g.id, sku_id=skus[0].id,
                    pricey_sku_id=skus[1].id, address_id=a.id, address2_id=a2.id, foreign_address_id=foreign.id,
                    session_id=session.id, category_id=cat.id)
