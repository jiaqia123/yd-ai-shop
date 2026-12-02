"""单智能体工具的业务适配；不定义 HTTP 接口。"""
import hashlib
import json
import re
import time
from datetime import datetime
from decimal import Decimal

from app.db.postgres import SessionLocal
from app.models.ai_guide import GuideOperation, GuideSession, new_id, utcnow
from app.models.users import User
from app.models.goods import Goods
from app.schemas.cart import CartAdd
from app.service import address_service, cart_service, checkout_preview_service as checkout, goods_service, kb_service
from app.service.exceptions import ServiceError
from app.utils.guide_config import GuideError, seconds


def clean(value):
    return json.loads(json.dumps(value, default=lambda x: x.isoformat() if isinstance(x, datetime) else str(x)))


def wants(text, action, kind):
    if action:
        return action.get("type") == ("add_to_cart" if kind == "cart" else "buy_now") or (kind == "checkout" and action.get("type") == "change_address")
    if re.search(r"不要|别加|不买|不下单|不加购|先不|不结算", text):
        return False
    return bool(re.search(r"加购|购物车|加.*车", text) if kind == "cart" else re.search(r"买|购买|结算|下单|地址|寄到|送到|收货|第[一二三四五六七八九十\d]+个", text))


def wants_next_batch(text):
    if re.search(r"不(?:要|用|想)?(?:再)?换|别换", text):
        return False
    return bool(re.search(r"换(?:一)?(?:批|组|些|几|款|种)|其他|其它|别的|另外|再推荐|再.{0,4}(?:选|找|看|挑)", text))


def normalize_search_args(args, text, previous):
    """筛选条件须有用户依据；复问不能自动加预算或排除已有推荐。"""
    from app.service.guide_agent_service import needs_product_search
    args = {**args}
    next_batch = wants_next_batch(text)
    args["next_batch"] = next_batch
    inherit = next_batch or not needs_product_search(text)
    budget_numbers = set()
    if re.search(r"预算|元|以内|以下|以上|不超过|不低于|至少|最多|左右|价位|价格|[\d]\s*[-~～至到]\s*[\d]", text):
        budget_numbers = {Decimal(n) for n in re.findall(r"\d+(?:\.\d+)?", text)}
        # 支持“一千”“两百”等常见中文预算表达。
        digits = {c: i for i, c in enumerate("零一二三四五六七八九")}; digits["两"] = 2
        for raw in re.findall(r"[零一二两三四五六七八九十百千万]+", text):
            total = section = number = 0
            for c in raw:
                if c in digits:
                    number = digits[c]
                elif c == "万":
                    total += (section + number) * 10000; section = number = 0
                else:
                    section += (number or 1) * {"十": 10, "百": 100, "千": 1000}[c]; number = 0
            budget_numbers.add(Decimal(total + section + number))
    for key in ("min_price", "max_price"):
        value = args.get(key)
        if value is not None and Decimal(str(value)) not in budget_numbers:
            args[key] = previous.get(key) if inherit else None
    attrs = args.get("attrs") or {}
    args["attrs"] = {k: v for k, v in attrs.items() if str(v).lower() in text.lower()
                     or (inherit and (previous.get("attrs") or {}).get(k) == v)} or None
    keyword = (args.get("keyword") or "").strip()
    if keyword and keyword.lower() not in text.lower() and needs_product_search(text) and not next_batch:
        # 模型把“耳机”扩成“蓝牙耳机”等时，仅保留用户实际提及的主体词。
        common = [(keyword[i:j], j) for i in range(len(keyword)) for j in range(i + 2, len(keyword) + 1)
                  if keyword[i:j].lower() in text.lower() and re.search(r"[\w\u4e00-\u9fff]", keyword[i:j])]
        if common:
            args["keyword"] = max(common, key=lambda x: (len(x[0]), x[1]))[0].strip()
    return args


def execute(ctx, name, args):
    ctx.calls += 1
    if ctx.calls > seconds("AI_GUIDE_MAX_TOOL_CALLS", 8) or (ctx.deadline and time.monotonic() > ctx.deadline):
        return {"ok": False, "code": "LIMIT", "message": "本轮查询较多，请缩小需求后继续。"}
    with SessionLocal() as db:
        session = db.query(GuideSession).filter(GuideSession.id == ctx.session_id).with_for_update().one()
        if ctx.lease_token and session.lease_token != ctx.lease_token:
            return {"ok": False, "code": "SESSION_BUSY", "message": "本轮会话已结束，请刷新。"}
        current = db.get(User, ctx.user_id) if ctx.user_id else None
        if ctx.user_id and (not current or not current.is_enabled or session.user_id != current.id):
            return {"ok": False, "code": "NEED_LOGIN", "message": "登录状态已失效，请重新登录。"}
        if name == "search_goods":
            view = session.view or {}
            previous = view.get("recommendations", {})
            if (view.get("search_request_text") == ctx.text.strip() and previous.get("items")
                    and not wants_next_batch(ctx.text)):
                # 同一需求的筛选条件稳定，商品数据仍在下方重新查库，不复用价格库存。
                args = {**previous["query"], "next_batch": False}
                args.pop("exclude_goods_ids", None)
            args = normalize_search_args(args, ctx.text, previous.get("query", {}))
        # 每轮每个写动作最多执行一次；重试复用业务事务内的结果。
        action_key = name if name in {"add_to_cart", "prepare_checkout"} else name + ":" + hashlib.sha256(json.dumps(args, sort_keys=True).encode()).hexdigest()[:32]
        operation = db.query(GuideOperation).filter_by(session_id=session.id, request_id=ctx.request_id, action=action_key).first()
        if operation:
            known = {e["id"] for e in ctx.events}
            ctx.events.extend(e for e in operation.result.get("events", []) if e["id"] not in known)
            return operation.result["tool"]
        view = dict(session.view or {})
        event = None
        try:
            if name in {"add_to_cart", "prepare_checkout", "list_addresses", "get_cart"} and not current:
                name, args = "need_login", {"reason": "checkout"}
            if name == "search_goods":
                args = {**args}
                attrs = args.get("attrs") or {}
                previous = view.get("recommendations", {})
                if args.pop("next_batch", False):
                    args = {**previous.get("query", {}), **{k: v for k, v in args.items() if v not in (None, {}, [])}}
                    attrs = args.get("attrs") or {}
                    args["exclude_goods_ids"] = view.get("shown_goods_ids", [])
                if args.get("min_price") is not None and args.get("max_price") is not None and Decimal(str(args["min_price"])) > Decimal(str(args["max_price"])):
                    raise GuideError("最低预算不能高于最高预算。")
                total, items = goods_service.list_public(db, limit=args.get("limit", 4), keyword=args.get("keyword"),
                    category_id=args.get("category_id"), sort_by=args.get("sort", "default"),
                    attrs=[f"{k}:{v}" for k, v in attrs.items()], in_stock_only=True,
                    min_price=args.get("min_price"), max_price=args.get("max_price"), exclude_goods_ids=args.get("exclude_goods_ids"))
                results = []
                # 同一 SQL 条件筛选后，价格展示仍只聚合满足需求的 SKU。
                for index, item in enumerate(items, 1):
                    goods = db.get(Goods, item["id"])
                    prices = [s.price for s in goods.skus if s.stock > 0 and all((s.specs or {}).get(k) == v for k, v in attrs.items())
                              and (args.get("min_price") is None or s.price >= Decimal(str(args["min_price"])))
                              and (args.get("max_price") is None or s.price <= Decimal(str(args["max_price"]))) ]
                    results.append({"index": index, "goods_id": item["id"], "name": item["name"], "description": item.get("description"),
                                    "cover_url": item.get("cover_url"), "matched_min_price": f"{min(prices):.2f}", "matched_max_price": f"{max(prices):.2f}"})
                data = {"batch_id": new_id(), "items": results, "total": total, "query": args, "queried_at": utcnow().isoformat()}
                view["recommendations"] = data
                view["search_request_text"] = ctx.text.strip()
                view["shown_goods_ids"] = list(dict.fromkeys(view.get("shown_goods_ids", []) + [x["goods_id"] for x in results]))[-500:]
                view["batches"] = (view.get("batches", []) + [data])[-10:]
                event = {"type": "recommendations", "data": data}
            elif name == "get_goods_detail":
                goods_id = args.get("goods_id")
                if args.get("index"):
                    batch = next((b for b in view.get("batches", []) if b["batch_id"] == args.get("batch_id")), None) if args.get("batch_id") else view.get("recommendations")
                    match = next((x for x in (batch or {}).get("items", []) if x["index"] == args["index"]), None)
                    if not match:
                        raise GuideError("请先选择当前推荐中的商品。")
                    goods_id = match["goods_id"]
                if not goods_id:
                    raise GuideError("请告诉我想查看哪件商品。")
                data = goods_service.get_public(db, goods_id)
                data["goods_id"] = data["id"]
                data = clean(data)
                view["selected_goods"] = data
                details = dict(view.get("details", {})); details[str(goods_id)] = data; view["details"] = details
                event = {"type": "goods_detail", "data": data}
            elif name == "need_login":
                data = {"message": "请先登录，再继续加购或准备下单。", "login_path": "/login", "return_path": "/ai-guide"}
                event = {"type": "login_required", "data": data}
            elif name == "list_addresses":
                addresses = address_service.list_addresses(db, current)["items"]
                view["addresses"] = clean(addresses)
                data = {"address_batch_id": new_id(), "items": [{"index": i, "address_id": x["id"], "city": x["city_name"] or x["province_name"], "tag": x["tag"], "summary": x["region_text"], "is_default": x["is_default"]} for i, x in enumerate(addresses, 1)]}
                view["address_batch"] = data
                event = {"type": "address_options", "data": clean(addresses)}
            elif name == "get_cart":
                data = clean(cart_service.list_cart(db, current))
                view["cart_summary"] = data
                event = {"type": "cart_updated", "data": data}
            elif name == "search_kb":
                data = {"items": kb_service.search(**args)}
            elif name == "add_to_cart":
                if not wants(ctx.text, ctx.action, "cart"):
                    raise GuideError("请明确要加入购物车后再操作。")
                detail = view.get("details", {}).get(str(args["goods_id"]))
                if not detail or not any(s["id"] == args["sku_id"] for s in detail["skus"]):
                    raise GuideError("请先查看商品详情并确认规格。", "NEED_SPEC")
                require_spec_choice(ctx, session, detail, args["sku_id"])
                data = clean(cart_service.add_in_transaction(db, current, CartAdd(**args)))
                view["cart_summary"] = data
                event = {"type": "cart_updated", "data": data}
            elif name == "prepare_checkout":
                if not wants(ctx.text, ctx.action, "checkout"):
                    raise GuideError("请明确购买或结算需求后再准备确认卡。")
                if view.get("pending_checkout") and not args.get("preview_id") and not args.get("items") and not args.get("cart_ids"):
                    args = {**view["pending_checkout"], **{k: v for k, v in args.items() if v is not None}}
                if not args.get("preview_id") and not args.get("source"):
                    args = {**args, "source": "direct"}
                if not args.get("preview_id") and args.get("source", "direct") == "direct":
                    for line in args.get("items") or []:
                        detail = view.get("details", {}).get(str(line["goods_id"]))
                        if not detail or not any(s["id"] == line["sku_id"] for s in detail["skus"]):
                            raise GuideError("请先查看详情并确认规格。", "NEED_SPEC")
                        require_spec_choice(ctx, session, detail, line["sku_id"])
                data = clean(checkout.prepare(db, session, current, **args))
                view = {**view, "checkout_preview": data}
                view.pop("pending_checkout", None)
                event = {"type": "checkout_preview", "data": data}
            else:
                raise GuideError("不支持的导购操作。")
            session.view = clean(view)
            session.revision += 1
            events = [{**event, "id": new_id()}] if event else []
            model_data = data
            if name == "prepare_checkout":
                model_data = {k: data[k] for k in ("preview_id", "revision", "amount", "items", "address_id", "expires_at")}
            tool_result = {"ok": True, "code": "NEED_LOGIN" if name == "need_login" else "OK", "data": model_data}
            db.add(GuideOperation(session_id=session.id, request_id=ctx.request_id, action=action_key, result={"tool": clean(tool_result), "events": events}))
            db.commit()
            ctx.events.extend(events)
            return clean(tool_result)
        except (ServiceError, ValueError) as exc:
            db.rollback()
            code = getattr(exc, "code", "INVALID_REQUEST")
            if code == "ADDRESS_REQUIRED":
                session = db.query(GuideSession).filter_by(id=ctx.session_id).with_for_update().one()
                addresses = clean(address_service.list_addresses(db, current)["items"])
                address_batch = {"address_batch_id": new_id(), "items": [{"index": i, "address_id": a["id"],
                    "city": a["city_name"] or a["province_name"], "tag": a["tag"], "summary": a["region_text"],
                    "is_default": a["is_default"]} for i, a in enumerate(addresses, 1)]}
                session.view = {**session.view, "pending_checkout": args, "addresses": addresses, "address_batch": address_batch}
                session.revision += 1
                db.commit()
                ctx.events.append({"id": new_id(), "type": "address_required", "data": {"message": str(exc)}})
                if addresses:
                    ctx.events.append({"id": new_id(), "type": "address_options", "data": addresses})
            return {"ok": False, "code": code, "message": str(exc)}


def require_spec_choice(ctx, session, detail, sku_id):
    if ctx.action or len(detail["skus"]) == 1:
        return
    sku = next(s for s in detail["skus"] if s["id"] == sku_id)
    user_choices = " ".join([m["text"] for m in session.messages if m["role"] == "user"] + [ctx.text])
    if not all(str(value) in user_choices for value in (sku.get("specs") or {}).values()):
        raise GuideError("请明确选择颜色、尺码等完整规格，或在商品卡中选择。", "NEED_SPEC")


def make_tools():
    from langchain.tools import ToolRuntime, tool
    from typing import Annotated, Literal
    from pydantic import Field

    @tool
    def search_goods(runtime: ToolRuntime, keyword: str | None = None, category_id: int | None = None,
                     min_price: Annotated[float | None, Field(ge=0)] = None, max_price: Annotated[float | None, Field(ge=0)] = None,
                     attrs: dict[str, str] | None = None, sort: Literal["default", "sales", "new"] = "default",
                     limit: Annotated[int, Field(ge=3, le=6)] = 4, next_batch: bool = False) -> dict:
        """按需求找真实在售有货商品，每批3～6件。换一批传next_batch。"""
        return execute(runtime.context, "search_goods", dict(keyword=keyword, category_id=category_id, min_price=min_price, max_price=max_price, attrs=attrs, sort=sort, limit=limit, next_batch=next_batch))

    @tool
    def get_goods_detail(runtime: ToolRuntime, goods_id: int | None = None, index: int | None = None, batch_id: str | None = None) -> dict:
        """用户选中/说第几件或要求对比后查询真实详情、SKU、现价与库存。"""
        return execute(runtime.context, "get_goods_detail", dict(goods_id=goods_id, index=index, batch_id=batch_id))

    @tool
    def add_to_cart(runtime: ToolRuntime, goods_id: int, sku_id: int, quantity: Annotated[int, Field(ge=1, le=999)] = 1) -> dict:
        """用户明确加购且确认唯一SKU后，真正加入本人购物车。"""
        return execute(runtime.context, "add_to_cart", dict(goods_id=goods_id, sku_id=sku_id, quantity=quantity))

    @tool
    def prepare_checkout(runtime: ToolRuntime, source: Literal["direct", "cart"] | None = None,
                         items: list[dict] | None = None, cart_ids: list[int] | None = None,
                         address_id: int | None = None, remark: str | None = None, preview_id: str | None = None) -> dict:
        """准备确认卡，不下单不扣款。直接买用direct+items，购物车用cart+非空cart_ids。改地址必须再次传preview_id和真实address_id。"""
        return execute(runtime.context, "prepare_checkout", dict(source=source, items=items, cart_ids=cart_ids, address_id=address_id, remark=remark, preview_id=preview_id))

    @tool
    def need_login(runtime: ToolRuntime, reason: Literal["cart", "checkout", "address"] = "checkout") -> dict:
        """未登录时提供真实登录入口。"""
        return execute(runtime.context, "need_login", dict(reason=reason))

    @tool
    def search_kb(runtime: ToolRuntime, query: str, goods_id: int | None = None, category_id: int | None = None, top_k: Annotated[int, Field(ge=1, le=5)] = 3) -> dict:
        """检索卖点、材质、使用方法、搭配；不能查询售后政策或价格库存。"""
        return execute(runtime.context, "search_kb", dict(query=query, goods_id=goods_id, category_id=category_id, top_k=top_k))

    @tool
    def list_addresses(runtime: ToolRuntime) -> dict:
        """读取本人地址的序号和城市，改地址前确定真实address_id，同城多条先追问。"""
        return execute(runtime.context, "list_addresses", {})

    @tool
    def get_cart(runtime: ToolRuntime) -> dict:
        """读取本人真实购物车行ID、规格、数量和有效性，再确定结算范围。"""
        return execute(runtime.context, "get_cart", {})

    return [search_goods, get_goods_detail, add_to_cart, prepare_checkout, need_login, search_kb, list_addresses, get_cart]
