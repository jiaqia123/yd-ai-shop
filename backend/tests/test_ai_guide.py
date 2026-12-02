from uuid import uuid4
from decimal import Decimal

import pytest

from app.schemas.ai_guide import GuideMessage
from app.schemas.ai_guide_state import GuideContext
from app.service.guide_tool_service import execute, make_tools
from app.service import guide_service, goods_service
from app.utils.guide_config import GuideError


def context(shop, text="黑色41码加入购物车", request=None):
    return GuideContext(shop["session_id"], shop["user_id"], request or uuid4().hex, text=text)


def detail(shop, ctx):
    return execute(ctx, "get_goods_detail", {"goods_id": shop["goods_id"]})


def test_tools_hide_runtime_identity():
    tools = make_tools()
    assert len(tools) == 8
    assert not any("user_id" in t.args or "runtime" in t.args for t in tools)
    assert not any("pay" in t.name or t.name == "confirm_checkout" for t in tools)


@pytest.mark.parametrize("body", [{"client_request_id": "abcdefgh"}, {"client_request_id": "abcdefgh", "text": "a", "action": {"type": "buy_now"}}, {"client_request_id": "abcdefgh", "text": "  "}, {"client_request_id": "abcdefgh", "text": "你好", "user_id": 2}])
def test_strict_message_schema(body):
    with pytest.raises(ValueError):
        GuideMessage.model_validate(body)


def test_same_sku_budget_and_stock_filter(shop):
    with shop["factory"]() as db:
        total, _ = goods_service.list_public(db, category_id=shop["category_id"], attrs=["颜色:黑色", "尺码:42"], max_price=300, in_stock_only=True)
        assert total == 0  # 黑色42为350，不能用其他SKU的低价蒙混过关。
        total, _ = goods_service.list_public(db, category_id=shop["category_id"], attrs=["颜色:黑色", "尺码:41"], max_price=300, in_stock_only=True)
        assert total == 1


def test_search_prices_batch_and_next_batch(shop):
    c = context(shop)
    r = execute(c, "search_goods", {"category_id": shop["category_id"], "attrs": {"颜色": "黑色", "尺码": "41"}, "max_price": 300})
    assert r["ok"] and r["data"]["items"][0]["matched_min_price"] == "200.00"
    second = execute(context(shop, "换一批"), "search_goods", {"next_batch": True})
    assert second["data"]["items"] == []


def test_repeated_recommendation_does_not_exclude_previous_matches(shop):
    first = execute(context(shop, "帮我选一款通勤鞋"), "search_goods", {"category_id": shop["category_id"]})
    second = execute(context(shop, "帮我选一款通勤鞋"), "search_goods", {"keyword": "不存在的鞋", "category_id": shop["category_id"], "max_price": 1, "next_batch": True})
    assert [i["goods_id"] for i in first["data"]["items"]] == [i["goods_id"] for i in second["data"]["items"]]
    assert "exclude_goods_ids" not in second["data"]["query"]


@pytest.mark.parametrize("text,keyword,expected", [("帮我选一款耳机", "蓝牙耳机", "耳机"), ("帮我找瑜伽垫", "加厚瑜伽垫", "瑜伽垫"), ("推荐蓝牙耳机", "蓝牙耳机", "蓝牙耳机")])
def test_search_keyword_does_not_add_unrequested_modifiers(text, keyword, expected):
    from app.service.guide_tool_service import normalize_search_args
    assert normalize_search_args({"keyword": keyword}, text, {})["keyword"] == expected


def test_search_filters_cannot_invent_budget_or_specs(shop):
    r = execute(context(shop, "帮我选一款通勤鞋"), "search_goods", {"category_id": shop["category_id"], "max_price": 150, "attrs": {"颜色": "白色"}})
    assert r["data"]["items"]
    assert r["data"]["query"]["max_price"] is None and r["data"]["query"]["attrs"] is None


@pytest.mark.parametrize("text,limit", [("推荐300元以内的通勤鞋", 300), ("推荐三百元以内的通勤鞋", 300), ("预算一千，帮我选通勤鞋", 1000)])
def test_explicit_user_budget_is_kept(shop, text, limit):
    r = execute(context(shop, text), "search_goods", {"category_id": shop["category_id"], "max_price": limit})
    assert r["data"]["query"]["max_price"] == limit
    assert all(Decimal(x["matched_max_price"]) <= limit for x in r["data"]["items"])


def test_detail_index_and_cart_idempotency(shop):
    from app.models.cart import Cart
    c = context(shop)
    execute(c, "search_goods", {"category_id": shop["category_id"]})
    d = execute(c, "get_goods_detail", {"index": 1})
    assert d["data"]["id"] == shop["goods_id"]
    line = {"goods_id": shop["goods_id"], "sku_id": shop["sku_id"], "quantity": 2}
    assert execute(c, "add_to_cart", line)["ok"]
    assert execute(c, "add_to_cart", line)["ok"]
    with shop["factory"]() as db:
        assert db.query(Cart).filter_by(user_id=shop["user_id"]).one().quantity == 2
    assert execute(context(shop), "add_to_cart", {**line, "quantity": 1})["ok"]
    with shop["factory"]() as db:
        assert db.query(Cart).filter_by(user_id=shop["user_id"]).one().quantity == 3


def test_unspecified_multi_sku_blocked(shop):
    c = context(shop, "加入购物车")
    detail(shop, c)
    r = execute(c, "add_to_cart", {"goods_id": shop["goods_id"], "sku_id": shop["sku_id"], "quantity": 1})
    assert r["code"] == "NEED_SPEC"


def test_no_cart_intent_blocked(shop):
    c = context(shop, "不要加购")
    detail(shop, c)
    assert not execute(c, "add_to_cart", {"goods_id": shop["goods_id"], "sku_id": shop["sku_id"], "quantity": 1})["ok"]


def test_guest_cannot_write(shop):
    from app.models.ai_guide import GuideSession
    with shop["factory"]() as db:
        s = db.get(GuideSession, shop["session_id"]); s.user_id = None; db.commit()
    c = context(shop); c.user_id = None
    r = execute(c, "add_to_cart", {"goods_id": shop["goods_id"], "sku_id": shop["sku_id"], "quantity": 1})
    assert r["code"] == "NEED_LOGIN" and c.events[0]["type"] == "login_required"


def test_session_ownership(shop):
    with pytest.raises(GuideError):
        guide_service.read(shop["session_id"], shop["other_id"], None)


def test_after_sales_never_calls_model(shop, monkeypatch):
    import app.service.guide_agent_service as agent_service
    monkeypatch.setattr(agent_service, "get_agent", lambda: pytest.fail("售后不应调用模型"))
    r = guide_service.send(shop["session_id"], shop["user_id"], None, GuideMessage(client_request_id=uuid4().hex, text="运费多少？"))
    assert "客服" in r["assistant_message"]["text"] and not r["events"]


def test_real_create_agent_loop_and_replay(shop, monkeypatch):
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    from langgraph.checkpoint.memory import InMemorySaver
    from app.service.guide_agent_service import build_agent
    import app.service.guide_agent_service as agent_service
    from pydantic import Field
    class ToolModel(FakeMessagesListChatModel):
        choices: list = Field(default_factory=list)
        def bind_tools(self, tools, **kwargs):
            self.choices.append(kwargs.get("tool_choice"))
            return self
    model = ToolModel(responses=[AIMessage(content="", tool_calls=[{"name": "search_goods", "args": {"category_id": shop["category_id"]}, "id": "call1", "type": "tool_call"}]), AIMessage(content="随意编一个价格99元")])
    agent = build_agent(InMemorySaver(), model)
    monkeypatch.setattr(agent_service, "get_agent", lambda: agent)
    msg = GuideMessage(client_request_id=uuid4().hex, text="推荐运动鞋")
    r = guide_service.send(shop["session_id"], shop["user_id"], None, msg)
    assert r["events"][0]["type"] == "recommendations"
    assert model.choices[0] == {"type": "function", "function": {"name": "search_goods"}}
    assert model.choices[-1] is None  # 工具已执行后允许模型正常回答，不强迫循环检索。
    assert r["messages"][-2]["client_request_id"] == msg.client_request_id
    assert "99" not in r["assistant_message"]["text"]
    again = guide_service.send(shop["session_id"], shop["user_id"], None, msg)
    assert again == r


@pytest.mark.parametrize("text", ["你的预算是300元以内，还是500元左右？", "1. 日常通勤；2. 运动使用，你主要是哪种场景？", "你想要入耳式还是头戴式耳机？"])
def test_budget_and_usage_questions_are_not_blocked(text):
    from app.service.guide_guard_service import safe_reply
    assert safe_reply(text, []) == text


@pytest.mark.parametrize("text", ["这款售价399元，库存10件。", "这款耳机399元。", "只剩三件现货。", "这款蓝牙5.3，续航30小时。", "确认卡已生成，请点击确认下单并支付。", "下单成功，已经扣款。", "预算500元，这款售价399元。"])
def test_unverified_facts_and_transaction_claims_still_blocked(text):
    from app.service.guide_guard_service import safe_reply
    assert safe_reply(text, []) != text


@pytest.mark.parametrize("text, expected", [("帮我选一款耳机", True), ("帮我选一款耳机", True), ("请推荐运动鞋", True), ("换一批", True), ("第一个", False), ("黑色41码加入购物车", False), ("耳机对比一下", False), ("你好", False)])
def test_recommendations_search_before_clarifying(text, expected):
    from app.service.guide_agent_service import needs_product_search
    assert needs_product_search(text) is expected


def test_missing_action_fields_rejected():
    with pytest.raises(ValueError):
        GuideMessage(client_request_id=uuid4().hex, action={"type": "change_address"})
    with pytest.raises(ValueError):
        GuideMessage(client_request_id=uuid4().hex, action={"type": "change_address", "address_id": 1, "preview_id": "old"})


@pytest.mark.parametrize("source", ["direct", "cart"])
def test_address_selection_resumes_checkout(shop, source):
    from app.models.address import Address
    from app.models.ai_guide import GuideSession
    from app.models.orders import Order
    from app.models.goods import GoodsSku
    c = context(shop)
    detail(shop, c)
    line = {"goods_id": shop["goods_id"], "sku_id": shop["sku_id"], "quantity": 1}
    args = {"source": "direct", "items": [line]}
    if source == "cart":
        r = execute(c, "add_to_cart", line)
        args = {"source": "cart", "cart_ids": [r["data"]["item"]["id"]]}
    with shop["factory"]() as db:
        db.query(Address).filter_by(user_id=shop["user_id"]).update({"is_default": False}); db.commit()
        before_orders = db.query(Order).count()
    first = execute(context(shop, "黑色41码结算"), "prepare_checkout", args)
    assert first["code"] == "ADDRESS_REQUIRED"
    with shop["factory"]() as db:
        view = db.get(GuideSession, shop["session_id"]).view
        assert len(view["address_batch"]["items"]) == 2
        assert not view.get("checkout_preview")
    if source == "direct":
        result = guide_service.send(shop["session_id"], shop["user_id"], None,
            GuideMessage(client_request_id=uuid4().hex, action={"type": "change_address", "address_id": shop["address2_id"]}))
        preview = result["view_state"]["checkout_preview"]
    else:
        # 文本选择地址时模型可只传 address_id，不能把原 cart 来源覆盖成 direct。
        resumed = execute(context(shop, "第二个地址"), "prepare_checkout", {"source": None, "address_id": shop["address2_id"]})
        assert resumed["ok"]
        with shop["factory"]() as db:
            preview = db.get(GuideSession, shop["session_id"]).view["checkout_preview"]
    assert preview["address_id"] == shop["address2_id"] and preview["source"] == source
    with shop["factory"]() as db:
        assert "pending_checkout" not in db.get(GuideSession, shop["session_id"]).view
        assert db.query(Order).count() == before_orders
        assert db.get(GoodsSku, shop["sku_id"]).stock == 10


def test_guest_claim_keeps_selection_and_changes_ownership(shop):
    created, token = guide_service.create(None, None)
    c = GuideContext(created["session_id"], None, uuid4().hex)
    execute(c, "search_goods", {"category_id": shop["category_id"]})
    claimed = guide_service.claim(created["session_id"], shop["user_id"], token)
    assert claimed["view_state"]["recommendations"]["items"]
    assert guide_service.read(created["session_id"], shop["user_id"], None)
    with pytest.raises(GuideError):
        guide_service.read(created["session_id"], None, token)
    with pytest.raises(GuideError):
        guide_service.read(created["session_id"], shop["other_id"], token)


def test_model_failure_preserves_completed_cart_and_releases_lease(shop, monkeypatch):
    from app.models.ai_guide import GuideSession
    from app.models.cart import Cart
    import app.service.guide_agent_service as agent_service
    class FailingAgent:
        def invoke(self, state, config, context):
            detail(shop, context)
            assert execute(context, "add_to_cart", {"goods_id": shop["goods_id"], "sku_id": shop["sku_id"], "quantity": 1})["ok"]
            raise RuntimeError("model interrupted after tool result")
    monkeypatch.setattr(agent_service, "get_agent", lambda: FailingAgent())
    msg = GuideMessage(client_request_id=uuid4().hex, text="黑色41码加入购物车")
    r = guide_service.send(shop["session_id"], shop["user_id"], None, msg)
    assert r["error_code"] == "MODEL_UNAVAILABLE" and "已加入购物车" in r["assistant_message"]["text"]
    assert guide_service.send(shop["session_id"], shop["user_id"], None, msg) == r
    with shop["factory"]() as db:
        assert db.query(Cart).filter_by(user_id=shop["user_id"]).one().quantity == 1
        assert db.get(GuideSession, shop["session_id"]).lease_token is None


def test_replayed_tool_event_not_duplicated(shop):
    c = context(shop)
    detail(shop, c)
    detail(shop, c)
    assert len(c.events) == 1


def test_pending_purchase_cannot_switch_back_to_old_preview(shop):
    from app.models.ai_guide import GuideSession
    c = context(shop, "黑色41码购买")
    detail(shop, c)
    first = execute(c, "prepare_checkout", {"source": "direct", "items": [{"goods_id": shop["goods_id"], "sku_id": shop["sku_id"], "quantity": 1}]})["data"]
    with shop["factory"]() as db:
        session = db.get(GuideSession, shop["session_id"])
        session.view = {**session.view, "pending_checkout": {"source": "direct", "items": [{"goods_id": shop["goods_id"], "sku_id": shop["pricey_sku_id"], "quantity": 2}]}}
        db.commit()
    c.action = {"type": "change_address", "preview_id": first["preview_id"], "revision": first["revision"], "address_id": shop["address2_id"]}
    with pytest.raises(GuideError, match="新的购买内容"):
        guide_service.validate_action(c)
    c.action = {"type": "change_address", "address_id": shop["address2_id"]}
    name, args = guide_service.validate_action(c)
    assert name == "prepare_checkout" and args["items"][0]["sku_id"] == shop["pricey_sku_id"]
