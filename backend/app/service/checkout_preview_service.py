"""准备阶段只读商品与地址；确认阶段原子建单，不付款。"""
import json
from datetime import timedelta, timezone
from decimal import Decimal

from app.utils.guide_config import GuideError, seconds
from app.models.ai_guide import CheckoutPreview, GuideSession, new_id, utcnow
from app.models.cart import Cart
from app.models.address import Address
from app.schemas.orders import OrderItemIn
from app.service import address_service, cart_service, goods_service, order_service
from app.service.exceptions import ServiceError


def aware(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def normalize_lines(items):
    merged = {}
    for raw in items:
        item = OrderItemIn.model_validate(raw)
        if not item.sku_id:
            raise GuideError("请先选好完整规格。", "NEED_SPEC")
        key = (item.goods_id, item.sku_id)
        merged[key] = merged.get(key, 0) + item.quantity
    if not merged or len(merged) > 50 or any(q > 999 for q in merged.values()):
        raise GuideError("请选择有效商品，单规格数量不超过999件。")
    return [dict(goods_id=g, sku_id=s, quantity=q) for (g, s), q in sorted(merged.items())]


def quote(db, current, source, items=None, cart_ids=None, address_id=None, remark=None, lock=False):
    cart_rows = []
    if source == "cart":
        if not cart_ids or items:
            raise GuideError("请先选择要结算的购物车商品。")
        if lock:
            db.query(Cart).filter(Cart.user_id == current.id, Cart.id.in_(cart_ids)).order_by(Cart.id).with_for_update(of=Cart).all()
        cart_rows = cart_service.collect_for_checkout(db, current, cart_ids)
        items = [{k: r[k] for k in ("goods_id", "sku_id", "quantity")} for r in cart_rows]
    elif source != "direct" or cart_ids:
        raise GuideError("结算来源不正确。")
    lines = normalize_lines(items or [])
    addresses = address_service.list_addresses(db, current)["items"]
    if not addresses:
        raise GuideError("还没有收货地址，请到会员中心新增地址后继续。", "ADDRESS_REQUIRED")
    if address_id is None:
        default = next((a for a in addresses if a["is_default"]), None)
        if not default and len(addresses) != 1:
            raise GuideError("请先选择一个收货地址。", "ADDRESS_REQUIRED")
        address_id = (default or addresses[0])["id"]
    if lock:
        db.query(Address).filter(Address.id == address_id, Address.user_id == current.id).with_for_update(of=Address).first()
    address = address_service.get_own(db, current, address_id)
    selected_address = address_service.get_address(db, current, address_id)
    quoted = []
    amount = Decimal("0.00")
    for line in lines:
        detail = goods_service.get_public(db, line["goods_id"])
        sku = next((s for s in detail["skus"] if s["id"] == line["sku_id"]), None)
        if not sku:
            raise GuideError("所选规格已不存在，请重新选择。", "NEED_SPEC")
        if sku["stock"] < line["quantity"]:
            raise GuideError("所选商品库存不足，请重新选择数量。", "OUT_OF_STOCK")
        price = Decimal(str(sku["price"])).quantize(Decimal("0.01"))
        subtotal = price * line["quantity"]
        amount += subtotal
        quoted.append({**line, "name": detail["name"], "spec": sku["spec_text"],
                       "unit_price": str(price), "subtotal": f"{subtotal:.2f}",
                       "cover_url": sku.get("image_url") or detail.get("cover_url")})
    payload = {"source": source, "items": quoted, "cart_ids": sorted(cart_ids or []),
               "cart_snapshot": sorted(cart_rows, key=lambda r: r["cart_id"]),
               "address_id": address_id, "selected_address": selected_address,
               "address_options": addresses, "amount": f"{amount:.2f}", "remark": (remark or "").strip()}
    return payload, address, cart_rows


def comparable(payload):
    address = payload["selected_address"]
    return {"items": [{k: x[k] for k in ("goods_id", "sku_id", "quantity", "unit_price")} for x in payload["items"]],
            "amount": payload["amount"], "cart": payload["cart_snapshot"],
            "address": {k: address[k] for k in ("id", "receiver", "phone", "full_address")}}


def card(preview):
    return {**preview.payload, "type": "checkout_preview", "preview_id": preview.id,
            "revision": preview.revision, "status": preview.status,
            "expires_at": aware(preview.expires_at).isoformat(),
            "primary_action": {"type": "confirm_checkout", "label": "确认下单并支付"}}


def invalidate(db, session):
    db.query(CheckoutPreview).filter(CheckoutPreview.session_id == session.id, CheckoutPreview.status == "prepared").update({"status": "invalidated"})
    view = dict(session.view or {})
    if view.get("checkout_preview"):
        view["checkout_preview"] = {**view["checkout_preview"], "status": "invalidated"}
    session.view = view


def prepare(db, session, current, **kwargs):
    old_id = kwargs.pop("preview_id", None)
    old = db.query(CheckoutPreview).filter(CheckoutPreview.id == old_id, CheckoutPreview.session_id == session.id, CheckoutPreview.user_id == current.id).first() if old_id else None
    if old_id and not old:
        raise GuideError("确认卡不存在，请重新选择商品。", "NOT_FOUND", 404)
    if old:
        if old.status == "confirmed":
            raise GuideError("这张确认卡已经处理，请重新选择商品。")
        for k in ("source", "cart_ids", "address_id", "remark"):
            if kwargs.get(k) is None:
                kwargs[k] = old.payload[k]
        if kwargs["source"] == "direct" and kwargs.get("items") is None:
            kwargs["items"] = [{k: x[k] for k in ("goods_id", "sku_id", "quantity")} for x in old.payload["items"]]
    payload, _, _ = quote(db, current, **kwargs)
    payload = json.loads(json.dumps(payload, default=str))
    invalidate(db, session)
    revision = session.revision + 1
    preview = CheckoutPreview(id=new_id(), session_id=session.id, user_id=current.id, revision=revision,
                              payload=payload, status="prepared", expires_at=utcnow() + timedelta(seconds=seconds("AI_GUIDE_CHECKOUT_TTL_SECONDS", 600)))
    db.add(preview)
    return card(preview)


def confirm(db, current, data):
    # 全流程统一 session → preview → address/cart → SKU 顺序加锁。
    probe = db.query(CheckoutPreview).filter(CheckoutPreview.id == data.preview_id, CheckoutPreview.user_id == current.id).first()
    if not probe:
        raise GuideError("确认卡不存在。", "NOT_FOUND", 404)
    session = db.query(GuideSession).filter(GuideSession.id == probe.session_id, GuideSession.user_id == current.id).with_for_update().one()
    preview = db.query(CheckoutPreview).filter(CheckoutPreview.id == probe.id).populate_existing().with_for_update().one()
    if preview.order_no:
        return {"order_no": preview.order_no, "pay_path": f"/pay/{preview.order_no}"}
    if session.lease_until and aware(session.lease_until) > utcnow():
        raise GuideError("正在更新确认卡，请稍后再试。", "SESSION_BUSY", 409)
    if preview.revision != data.revision or preview.status != "prepared" or aware(preview.expires_at) <= utcnow():
        raise GuideError("确认卡已更新或过期，请重新准备结算。", "STALE_PREVIEW", 409)
    try:
        p = preview.payload
        # _build_items 锁住并重读 SKU；随后所有金额对比和建单都在同一事务中。
        lines = [order_service.CheckoutLine(**{k: x[k] for k in ("goods_id", "sku_id", "quantity")}) for x in p["items"]]
        # 先锁地址和购物车，之后再锁 SKU。
        fresh, address, cart_rows = quote(db, current, p["source"],
            items=[{k: x[k] for k in ("goods_id", "sku_id", "quantity")} for x in p["items"]] if p["source"] == "direct" else None,
            cart_ids=p["cart_ids"] or None, address_id=p["address_id"], remark=p["remark"], lock=True)
        item_rows, amount, sku_qty = order_service._build_items(db, lines)
        if comparable(fresh) != comparable(p) or f"{amount:.2f}" != p["amount"] or any(
            str(Decimal(r["unit_price"]).quantize(Decimal(".01"))) != x["unit_price"] for r, x in zip(item_rows, p["items"])
        ):
            raise GuideError("商品、数量、价格或地址已变化，请重新准备结算。", "STALE_PREVIEW", 409)
        order = order_service.create_pending_in_transaction(db, current, address, item_rows, amount, sku_qty, cart_rows, p["remark"])
        preview.order_no, preview.status = order.order_no, "confirmed"
        session.view = {**session.view, "checkout_preview": {**card(preview), "order_no": order.order_no}}
        session.revision += 1
        db.commit()
        return {"order_no": order.order_no, "pay_path": f"/pay/{order.order_no}"}
    except ServiceError as exc:
        db.rollback()
        # 失败也使当前卡失效；不得在工具刷新前继续提交旧版本。
        session = db.query(GuideSession).filter(GuideSession.id == probe.session_id).with_for_update().one()
        invalidate(db, session)
        session.revision += 1
        db.commit()
        raise GuideError("商品或地址已变化，请重新准备结算。", "STALE_PREVIEW", 409) from exc
