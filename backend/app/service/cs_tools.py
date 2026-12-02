"""客服多智能体的工具集：三个「会自己调工具」的智能体共用这一套。

分工（谁拿哪些工具由 cs_agent_service 决定）：

    goods_faq    search_goods / goods_detail / search_faq
    account      my_profile / my_addresses / search_faq
    after_sales  my_orders / order_detail / search_faq

为什么用闭包把 user_id 焊死在工具里，而不是让模型传：
    模型一旦能自己填 user_id，就等于把「查谁的订单」交给它随机决定 ——
    它编一个 77 就能看到别人的订单。这里的工具签名里**根本没有** user_id，
    模型只能查「当前这个登录用户」，越权在类型层面就不可能发生。

工具的返回值是**给模型读的中文文本**，不是 JSON：
    模型读格式化文本比读 JSON 更少出错，而且省 token。日期/金额都在这里排好。

不 import fastapi；工具内部自己开 SessionLocal，失败一律降级成一句提示，
不把异常抛给 LangGraph —— 客服场景里「一个工具挂了」不该让整轮对话崩掉。
"""
import logging
from contextlib import contextmanager

from langchain_core.tools import tool

from app.db.postgres import SessionLocal
from app.models.users import User
from app.service import address_service, cs_kb_service, goods_service, order_service

logger = logging.getLogger(__name__)

MAX_ROWS = 8           # 一次最多回给模型几条，多了它反而挑不出来
DESC_MAX = 240         # 商品描述截断：模型只需要判断「这是什么」，不需要读全文


@contextmanager
def _db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _money(value) -> str:
    return f"¥{float(value or 0):.2f}"


def _price_range(item: dict) -> str:
    low, high = float(item.get("min_price") or 0), float(item.get("max_price") or 0)
    return _money(low) if abs(high - low) < 0.005 else f"{_money(low)}~{_money(high)}"


# ---------------------------------------------------------------- 商品（goods_faq）

def _goods_line(item: dict) -> str:
    stock = "已售罄" if item.get("is_sold_out") else f"库存 {item.get('total_stock') or 0}"
    path = item.get("category_path") or item.get("category_name") or "未分类"
    return (f"- 商品ID {item['id']}｜{item['name']}｜{_price_range(item)}｜{stock}"
            f"｜销量 {item.get('total_sales') or 0}｜分类：{path}")


def _goods_error(exc: Exception) -> str:
    logger.warning("客服工具查商品失败（%s: %s）", type(exc).__name__, exc)
    return "商品查询暂时不可用，请先如实告诉用户稍后再试，或建议转人工。"


def build_goods_tools(user_id):
    """商品问答智能体的工具。user_id 用不上，签名保留是为了三个工厂长得一样。"""

    @tool
    def search_goods(keyword: str, limit: int = 5) -> str:
        """按关键字搜索在售商品，返回商品ID、名称、价格、库存、销量、分类。
        keyword 传品类或商品名（如「跑鞋」「衬衫」「耳机」），不要传整句问题。"""
        try:
            with _db() as db:
                total, items = goods_service.list_public(
                    db, keyword=keyword, limit=max(1, min(int(limit or 5), MAX_ROWS)))
        except Exception as exc:  # noqa: BLE001 - 工具不向外抛，模型看到的是文字
            return _goods_error(exc)

        if not items:
            return (f"没有搜到和「{keyword}」相关的在售商品。"
                    f"可以换更宽泛的词再搜一次（比如「鞋」「外套」），"
                    f"还搜不到就如实说没有，不要编造商品。")
        head = f"共 {total} 件在售，列出前 {len(items)} 件：\n"
        return head + "\n".join(_goods_line(i) for i in items)

    @tool
    def goods_detail(goods_id: int) -> str:
        """查某个商品的详情：各规格的价格与库存、商品描述。goods_id 用搜索结果里的商品ID。"""
        try:
            with _db() as db:
                item = goods_service.get_public(db, int(goods_id))
        except Exception as exc:  # 下架/不存在都会走到这里，按「查不到」说
            logger.info("客服工具查商品详情失败：%s", exc)
            return "这个商品查不到，可能已下架。可以重新搜一次同类商品。"

        lines = [_goods_line(item)]
        if item.get("description"):
            lines.append(f"描述：{str(item['description'])[:DESC_MAX]}")
        skus = item.get("skus") or []
        if not skus:
            lines.append("规格：暂无规格信息")
        else:
            lines.append("规格（规格｜价格｜库存）：")
            for sku in skus[:12]:
                lines.append(f"- {sku.get('spec_text') or '默认'}｜{_money(sku.get('price'))}"
                             f"｜库存 {sku.get('stock') or 0}")
        return "\n".join(lines)

    return [search_goods, goods_detail]


# ---------------------------------------------------------------- 账户（account）

def build_account_tools(user_id):

    @tool
    def my_profile() -> str:
        """查当前登录用户的账户信息：昵称、手机号、余额、注册时间。"""
        if not user_id:
            return "用户当前未登录，查不到账户信息。请提示用户先在右上角登录，或建议转人工核对。"
        try:
            with _db() as db:
                user = db.get(User, int(user_id))
                if user is None:
                    return "该账号已不存在。"
                return (f"昵称：{user.nickname or '未设置'}；账号：{user.username}；"
                        f"手机：{user.phone or '未绑定'}；余额：{_money(user.balance)}；"
                        f"注册时间：{str(user.created_at)[:10]}")
        except Exception as exc:  # noqa: BLE001
            logger.warning("客服工具查账户失败（%s: %s）", type(exc).__name__, exc)
            return "账户信息暂时查不到，请建议用户稍后再试或转人工。"

    @tool
    def my_addresses() -> str:
        """查当前用户保存的收货地址（收件人、电话、完整地址、是否默认）。"""
        if not user_id:
            return "用户当前未登录，查不到收货地址。请提示用户先登录，或建议转人工。"
        try:
            with _db() as db:
                user = db.get(User, int(user_id))
                if user is None:
                    return "该账号已不存在。"
                data = address_service.list_addresses(db, user)
        except Exception as exc:  # noqa: BLE001
            logger.warning("客服工具查地址失败（%s: %s）", type(exc).__name__, exc)
            return "收货地址暂时查不到，请建议用户稍后再试或转人工。"

        items = data.get("items") or []
        if not items:
            return "该用户还没有保存收货地址。可以在「个人中心 → 收货地址」里新增。"
        lines = [f"共 {len(items)} 个收货地址："]
        for row in items[:MAX_ROWS]:
            mark = "（默认）" if row.get("is_default") else ""
            lines.append(f"- {row.get('receiver')}｜{row.get('phone')}｜{row.get('full_address')}{mark}")
        return "\n".join(lines)

    return [my_profile, my_addresses]


# ---------------------------------------------------------------- 售后（after_sales）

def _status_key(value: str) -> str:
    """模型可能传中文（待发货）也可能传英文键，两种都认。"""
    value = (value or "").strip()
    if not value or value.lower() == "all":
        return "all"
    if value in order_service.STATUS_LABEL:
        return value
    for key, label in order_service.STATUS_LABEL.items():
        if value == label:
            return key
    return "all"


def build_after_sales_tools(user_id):

    @tool
    def my_orders(status: str = "all", limit: int = 5) -> str:
        """查当前用户自己的订单列表（订单号、商品、金额、状态、下单时间）。
        status 可传 all 或 待付款/待发货/待收货/已完成/已退款/已取消，不确定就传 all。"""
        if not user_id:
            return "用户当前未登录，查不到订单。请提示用户先在右上角登录，或建议转人工核对。"
        try:
            with _db() as db:
                user = db.get(User, int(user_id))
                if user is None:
                    return "该账号已不存在。"
                total, items = order_service.list_mine(
                    db, user, page=1, limit=max(1, min(int(limit or 5), MAX_ROWS)),
                    status=_status_key(status))
        except Exception as exc:  # noqa: BLE001
            logger.warning("客服工具查订单列表失败（%s: %s）", type(exc).__name__, exc)
            return "订单查询暂时不可用，请建议用户稍后再试或转人工。"

        if not items:
            return "该用户名下没有符合条件的订单。"
        lines = [f"共 {total} 单，列出最近 {len(items)} 单："]
        for order in items:
            names = "、".join(order.get("item_names") or []) or "商品"
            lines.append(f"- {order['order_no']}｜{names}｜{_money(order['amount'])}"
                         f"｜{order.get('status_label') or order['status']}"
                         f"｜下单 {str(order.get('created_at'))[:16]}")
        return "\n".join(lines)

    @tool
    def order_detail(order_no: str) -> str:
        """按订单号查当前用户这笔订单的明细：商品、规格、数量、金额、收货信息、状态。"""
        if not user_id:
            return "用户当前未登录，查不到订单详情。请提示用户先登录，或建议转人工。"
        try:
            with _db() as db:
                user = db.get(User, int(user_id))
                if user is None:
                    return "该账号已不存在。"
                order = order_service.get_mine(db, user, (order_no or "").strip())
        except Exception as exc:  # 不属于自己的订单号也是「查不到」，不要提示存在
            logger.info("客服工具查订单详情失败：%s", exc)
            return "没查到这笔订单，可能订单号不对，或不属于当前账号。不要猜测订单内容。"

        lines = [f"订单 {order['order_no']}｜{order.get('status_label') or order['status']}"
                 f"｜金额 {_money(order['amount'])}｜下单 {str(order.get('created_at'))[:16]}"]
        for item in order.get("items") or []:
            spec = f"（{item['spec']}）" if item.get("spec") else ""
            lines.append(f"- {item['name']}{spec} × {item['quantity']}"
                         f"｜单价 {_money(item['unit_price'])}")
        if order.get("receiver_name"):
            lines.append(f"收货：{order['receiver_name']}｜{order.get('address')}")
        if order.get("payment_label"):
            lines.append(f"支付：{order['payment_label']}")
        return "\n".join(lines)

    return [my_orders, order_detail]


# ---------------------------------------------------------------- 话术（三个智能体共用）

@tool
def search_faq(query: str) -> str:
    """检索客服话术库：退换货条件、退款时效、运费包邮、配送、发票、尺码、保修、
    账户余额等政策。query 传一句完整的独立问句，如「退货运费谁承担」。"""
    try:
        rows = cs_kb_service.search(query)
    except Exception as exc:  # noqa: BLE001 - Milvus 挂了当没命中，不要 500
        logger.warning("客服话术检索失败（%s: %s）", type(exc).__name__, exc)
        return "话术库暂时不可用。请如实说这个问题需要转人工确认，不要凭常识回答。"

    if not rows:
        return "话术库里没有找到相关内容。不要编造政策，直接说这个不太确定并建议转人工。"
    return "\n\n".join(
        f"【{r['doc']} › {r['section']}】\n{r['content']}" for r in rows)
