import re

POLICY = re.compile(r"退货|退款|退换|运费|包邮|保修|售后|质保")
POLICY_REPLY = "这类政策请到首页右侧「客服」入口咨询，我可以继续帮你选品和对比规格。"
NUMBER = r"(?:\d+(?:\.\d+)?|[一二两三四五六七八九十百千万]+)"
UNVERIFIED_TRANSACTION = re.compile(r"已.{0,5}(?:下单|扣款|支付|生成|加购|加入|购物车|找到)|下单成功|支付成功|扣款成功|提交订单|确认下单并支付|(?:确认卡|确认页).{0,5}(?:准备好|生成|出现|显示)")
UNVERIFIED_FACT = re.compile(
    rf"(?:售价|现价|价格是|价格为|单价|到手价|活动价|标价|库存|仅售|只要|只需|¥|￥)[^。？！?，,；;\n]{{0,10}}{NUMBER}"
    rf"|(?:剩余|还剩|只剩|有货)[^。？！?，,；;\n]{{0,5}}{NUMBER}\s*(?:件|台|个|套)"
    rf"|{NUMBER}\s*(?:件|台|个|套)[^。？！?，,；;\n]{{0,5}}(?:库存|现货)"
    rf"|(?:续航|蓝牙|重量|容量|功率|尺寸)[^。？！?，,；;\n]{{0,8}}{NUMBER}"
)


def safe_reply(text, events):
    types = {e["type"] for e in events}
    if "checkout_preview" in types:
        return "已准备好待确认订单，请核对商品、规格和地址，再点击「确认下单并支付」。"
    if "login_required" in types:
        return "请先登录，登录后可以继续加购或准备下单。"
    if "address_required" in types:
        return "请先选择收货地址；还没有地址可前往会员中心新增。"
    if "cart_updated" in types and any("item" in e.get("data", {}) for e in events if e["type"] == "cart_updated"):
        return "已加入购物车，可在商城购物车中查看。"
    if "recommendations" in types:
        items = next(e["data"]["items"] for e in reversed(events) if e["type"] == "recommendations")
        if not items:
            return "暂未找到符合条件的在售商品，可以调整品类、预算或规格。"
        prefix = f"本次只找到{len(items)}件符合条件的在售商品。" if len(items) < 3 else "已按需求找到以下商品。"
        return prefix + "可点选一件查看规格；卡片价格以匹配规格为准。"
    if "goods_detail" in types:
        return "商品规格和现价见下方卡片，请选择颜色、尺码等完整规格后加购或准备下单。"
    # 拦截未经工具核验的商品数字与交易成功；预算追问、序号等正常对话可保留。
    if POLICY.search(text):
        return POLICY_REPLY
    if UNVERIFIED_TRANSACTION.search(text) or UNVERIFIED_FACT.search(text):
        return "我先帮你查询商品信息。你更看重哪些用途或功能，有预算范围吗？"
    budget_context = False
    for clause in re.split(r"[。？！?，,；;\n]", text):
        is_budget_clause = bool(re.search(r"预算|价位|能接受|打算花|计划花", clause)) or (
            budget_context and bool(re.match(r"\s*(?:还是|或者|或|比如|例如)", clause)))
        if re.search(rf"{NUMBER}\s*元", clause) and not is_budget_clause:
            return "我先帮你查询商品信息。你更看重哪些用途或功能，有预算范围吗？"
        budget_context = is_budget_clause
    return text[:1200] or "请告诉我想买什么、预算和使用场景。"
