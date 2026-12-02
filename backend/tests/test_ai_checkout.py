from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from app.models.ai_guide import GuideSession, CheckoutPreview
from app.models.cart import Cart
from app.models.goods import GoodsSku
from app.models.orders import Order
from app.models.users import User
from app.schemas.ai_guide import ConfirmCheckout
from app.service import checkout_preview_service as checkout
from app.utils.guide_config import GuideError


def prepare(shop, source="direct", **kwargs):
    with shop["factory"]() as db:
        session = db.get(GuideSession, shop["session_id"])
        user = db.get(User, shop["user_id"])
        args = {"source": source, "items": [{"goods_id": shop["goods_id"], "sku_id": shop["sku_id"], "quantity": 2}]} if source == "direct" else {"source": source}
        args.update(kwargs)
        result = checkout.prepare(db, session, user, **args)
        session.view = {**session.view, "checkout_preview": result}
        session.revision += 1
        db.commit()
        return result


def confirm(shop, card):
    with shop["factory"]() as db:
        return checkout.confirm(db, db.get(User, shop["user_id"]), ConfirmCheckout(preview_id=card["preview_id"], revision=card["revision"], client_request_id=uuid4().hex))


def test_prepare_has_no_transaction_side_effects(shop):
    card = prepare(shop)
    assert card["amount"] == "400.00"
    with shop["factory"]() as db:
        assert db.get(GoodsSku, shop["sku_id"]).stock == 10
        assert db.get(User, shop["user_id"]).balance == 1000
        assert db.query(Order).filter_by(user_id=shop["user_id"]).count() == 0
        assert db.query(Cart).filter_by(user_id=shop["user_id"]).count() == 0


def test_address_switch_replaces_card_and_old_cannot_confirm(shop):
    old = prepare(shop)
    with shop["factory"]() as db:
        s = db.get(GuideSession, shop["session_id"])
        new = checkout.prepare(db, s, db.get(User, shop["user_id"]), preview_id=old["preview_id"], address_id=shop["address2_id"])
        s.view = {**s.view, "checkout_preview": new}; s.revision += 1; db.commit()
    assert new["address_id"] == shop["address2_id"] and new["revision"] > old["revision"]
    with pytest.raises(GuideError): confirm(shop, old)
    assert confirm(shop, new)["order_no"]


def test_foreign_address_rejected(shop):
    with pytest.raises(Exception): prepare(shop, address_id=shop["foreign_address_id"])


@pytest.mark.parametrize("change", ["price", "stock", "address"])
def test_changed_quote_rejected(shop, change):
    from app.models.address import Address
    c = prepare(shop)
    with shop["factory"]() as db:
        if change == "price": db.get(GoodsSku, shop["sku_id"]).price = 201
        elif change == "stock": db.get(GoodsSku, shop["sku_id"]).stock = 1
        else: db.get(Address, shop["address_id"]).detail = "已修改地址"
        db.commit()
    with pytest.raises(GuideError): confirm(shop, c)
    with shop["factory"]() as db:
        assert db.query(Order).filter_by(user_id=shop["user_id"]).count() == 0
        assert db.get(CheckoutPreview, c["preview_id"]).status == "invalidated"


def test_concurrent_confirm_creates_one_order_and_never_pays(shop):
    c = prepare(shop)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: confirm(shop, c), range(2)))
    assert results[0]["order_no"] == results[1]["order_no"]
    with shop["factory"]() as db:
        assert db.query(Order).filter_by(user_id=shop["user_id"]).count() == 1
        assert db.get(GoodsSku, shop["sku_id"]).stock == 8
        assert db.get(User, shop["user_id"]).balance == 1000
        order = db.query(Order).filter_by(user_id=shop["user_id"]).one()
        assert order.status == "pending_pay" and order.payment_method is None


def test_empty_cart_does_not_mean_all(shop):
    with pytest.raises(GuideError): prepare(shop, source="cart", cart_ids=[])


def test_cart_change_rejected_and_unselected_lines_remain(shop):
    with shop["factory"]() as db:
        a = Cart(user_id=shop["user_id"], goods_id=shop["goods_id"], sku_id=shop["sku_id"], quantity=1)
        b = Cart(user_id=shop["user_id"], goods_id=shop["goods_id"], sku_id=shop["pricey_sku_id"], quantity=1)
        db.add_all([a,b]);db.commit(); a_id,b_id=a.id,b.id
    c = prepare(shop, source="cart", cart_ids=[a_id])
    with shop["factory"]() as db:
        db.get(Cart,a_id).quantity=2;db.commit()
    with pytest.raises(GuideError): confirm(shop,c)
    c = prepare(shop, source="cart", cart_ids=[a_id])
    confirm(shop,c)
    with shop["factory"]() as db:
        assert db.get(Cart,a_id) is None and db.get(Cart,b_id) is not None
