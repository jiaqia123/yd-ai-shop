"""支付宝支付（学习版：本地沙箱可跑，无异步通知）

老师教的四样信息分别用在哪儿：
    appid        放进请求参数，告诉支付宝「是哪个应用在发起支付」
    应用私钥      对请求做 RSA2 签名，证明「这个请求确实是我发的」（防伪造）
    支付宝公钥    验签 return 回跳参数，确认「这确实是支付宝跳回来的」（防伪造）
    return_url   发起支付时传给支付宝，付完款它把浏览器跳回这里

为什么没有 notify_url（异步通知）也能跑、而且本地就能跑：
    支付宝的 notify_url 是**可选参数**。不传它，付完款就不会有服务器回调，
    支付结果靠 return_url 回跳来确认。
    return 回跳是**浏览器**发起的跳转（本地 127.0.0.1 浏览器能访问 → 本地可跑）；
    notify 回调是**支付宝服务器**主动 POST（它够不到 127.0.0.1 → 本地跑不了）。
    这正是老师版能在本地沙箱跑通的原因。

完整链路：
    前端选支付宝 -> 后端 create_alipay_payment() 生成 pay_url（签名）
    -> 前端 location.href 跳到支付宝沙箱收银台 -> 用户用沙箱买家账号付款
    -> 支付宝把浏览器跳回 ALIPAY_RETURN_URL -> handle_return() 验签 + 查单 + 改状态
    -> 重定向回前台支付结果页。

安全要点（学习时也要知道）：
    · return 回跳可以被伪造（别人直接访问你的 return 地址），所以必须**验签**；
    · return 回跳**不带交易状态**，所以验签通过后还要调 alipay.trade.query 查一次，
      确认 trade_status 是 TRADE_SUCCESS 才算真的付了款。
"""
import base64
import json
import os
from datetime import datetime
from urllib.parse import quote_plus

import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from sqlalchemy.orm import Session

from app.models.orders import Order
from app.service.exceptions import BadRequestError


# ==================== 配置 ====================

def _cfg(name: str) -> str:
    return (os.getenv(name) or "").strip()


def is_configured() -> bool:
    """学习版需要的五项配置（notify_url 不用填）"""
    required = (
        "ALIPAY_APP_ID",
        "ALIPAY_PRIVATE_KEY",
        "ALIPAY_PUBLIC_KEY",
        "ALIPAY_GATEWAY",
        "ALIPAY_RETURN_URL",
    )
    return all(_cfg(k) for k in required)


# ==================== RSA2 签名 / 验签 ====================

def _load_private_key(pem: str):
    """加载应用私钥。兼容两种贴法：带 -----BEGIN 头的 PEM，或裸 base64（DER）。"""
    s = (pem or "").strip()
    if "-----BEGIN" in s:
        return serialization.load_pem_private_key(s.encode("utf-8"), password=None)
    return serialization.load_der_private_key(base64.b64decode(s), password=None)


def _load_public_key(pem: str):
    """加载支付宝公钥。兼容带头的 PEM 和裸 base64（DER）两种贴法。"""
    s = (pem or "").strip()
    if "-----BEGIN" in s:
        return serialization.load_pem_public_key(s.encode("utf-8"))
    return serialization.load_der_public_key(base64.b64decode(s))


def _sign_string(unsigned: str, private_key) -> str:
    """RSA2 = SHA256withRSA：对字符串做 SHA256 摘要后用私钥签，再 base64"""
    sig = private_key.sign(
        unsigned.encode("utf-8"), padding.PKCS1v15(), hashes.SHA256()
    )
    return base64.b64encode(sig).decode()


def _verify_string(unsigned: str, signature: str, public_key) -> bool:
    """验签：signature 是 base64，验不过说明参数被改过或不是支付宝发的"""
    try:
        public_key.verify(
            base64.b64decode(signature),
            unsigned.encode("utf-8"),
            padding.PKCS1v15(),
            hashes.SHA256(),
        )
        return True
    except Exception:
        return False


def _build_sign_content(params: dict, *, drop_sign_type: bool = False) -> str:
    """拼待签名字符串：剔除 sign（+可选 sign_type）和空值，按 key ASCII 升序，用 & 连接

    官方规则（opendocs.alipay.com/common/02khjm）—— 两个场景剔除规则**不一样**，别共用：
        1. 下单签名：只剔 `sign`，`sign_type=RSA2` 要**保留**参与签名；
        2. 回调验签：剔 `sign` 和 `sign_type` 两个，其余（含 url_decode 后的值）参与验签。
        其它：剔除值为空的参数；按 key 首字符 ASCII 递增排序；组合成 参数=参数值 用 & 连接。

    drop_sign_type=True 用于「验签支付宝回跳/通知」，False 用于「给自己要发的请求签名」。
    注意 value 用**原始值**（不做 urlencode），urlencode 只发生在拼 URL / 发起请求那一步。
    """
    skip = {"sign", "sign_type"} if drop_sign_type else {"sign"}
    items = sorted(
        (k, v) for k, v in params.items() if k not in skip and v not in (None, "")
    )
    return "&".join(f"{k}={v}" for k, v in items)


# ==================== 发起支付 ====================

def create_alipay_payment(order: Order) -> dict:
    """发起支付宝支付：组装参数 -> 签名 -> 拼跳转 URL

    返回的 pay_url 交给前端 location.href 跳过去，用户就进了支付宝沙箱收银台。
    这一步**不改订单状态、不扣款** —— 付没付成功要等 return 回跳回来确认。
    """
    if not is_configured():
        raise BadRequestError(
            "支付宝支付未配置完整，请检查 ALIPAY_APP_ID / ALIPAY_PRIVATE_KEY / "
            "ALIPAY_PUBLIC_KEY / ALIPAY_GATEWAY / ALIPAY_RETURN_URL"
        )

    # 业务参数。total_amount 必须两位小数字符串，金额用订单自己存的，不信前端。
    # subject 取订单第一件商品的快照名；Order 上没有 item_names（那是 _to_dict 的派生字段），
    # 真正的明细在 order.items 关系里，取 items[0].name。
    first_name = order.items[0].name if order.items else None
    subject = (first_name or "云东AI购订单")[:40]
    biz_content = {
        "out_trade_no": order.order_no,
        "product_code": "FAST_INSTANT_TRADE_PAY",   # 电脑网站支付固定值
        "total_amount": f"{float(order.amount or 0):.2f}",
        "subject": subject,
    }

    # 公共参数 + 业务参数一起签名
    params = {
        "app_id": _cfg("ALIPAY_APP_ID"),
        "method": "alipay.trade.page.pay",
        "charset": "utf-8",
        "sign_type": "RSA2",
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "version": "1.0",
        "biz_content": json.dumps(biz_content, ensure_ascii=False),
        "return_url": _cfg("ALIPAY_RETURN_URL"),
    }
    sign = _sign_string(
        _build_sign_content(params), _load_private_key(_cfg("ALIPAY_PRIVATE_KEY"))
    )
    params["sign"] = sign

    # 拼 URL：所有值（含 biz_content 和 sign）都要 urlencode
    query = "&".join(f"{k}={quote_plus(str(v))}" for k, v in params.items())
    pay_url = f"{_cfg('ALIPAY_GATEWAY')}?{query}"

    return {
        "order_no": order.order_no,
        "amount": float(order.amount or 0),
        "pay_url": pay_url,
        "message": "请在支付宝沙箱收银台完成支付",
    }


# ==================== 查单 ====================

def _query_trade_status(out_trade_no: str) -> str:
    """调 alipay.trade.query 查真实交易状态

    return 回跳不带 trade_status（只有异步通知才带），所以必须再问一次支付宝。
    学习版这里不验查询响应的签名（HTTPS 直连官方网关，风险低）；
    生产环境应对 alipay_trade_query_response 里的 sign 也验一次，这里留 TODO。
    """
    params = {
        "app_id": _cfg("ALIPAY_APP_ID"),
        "method": "alipay.trade.query",
        "charset": "utf-8",
        "sign_type": "RSA2",
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "version": "1.0",
        "biz_content": json.dumps({"out_trade_no": out_trade_no}),
    }
    sign = _sign_string(
        _build_sign_content(params), _load_private_key(_cfg("ALIPAY_PRIVATE_KEY"))
    )
    params["sign"] = sign

    # 直连支付宝网关，不走本机代理（否则可能被环境里的 HTTP_PROXY 拦到 502）
    session = requests.Session()
    session.trust_env = False
    resp = session.get(_cfg("ALIPAY_GATEWAY"), params=params, timeout=15)
    data = resp.json()

    inner = data.get("alipay_trade_query_response") or {}
    # TODO(生产)：验 inner 里的 sign，验不过要抛异常，不能信返回值
    return inner.get("trade_status", "")


# ==================== return 回跳处理 ====================

def handle_return(db: Session, params: dict) -> dict:
    """处理 return 回跳：验签 -> 查单 -> 改订单状态

    params 是支付宝跳回来时 URL 上的 query 参数（已 url_decode）。
    """
    # 1. 验签：确认这个回跳确实是支付宝发的、参数没被篡改。
    #    注意：回跳验签要**同时剔 sign 和 sign_type**（下单签名才只剔 sign）。
    sign = params.get("sign", "")
    if not _verify_string(
        _build_sign_content(params, drop_sign_type=True),
        sign,
        _load_public_key(_cfg("ALIPAY_PUBLIC_KEY")),
    ):
        raise BadRequestError("支付宝回跳验签失败，可能是伪造请求")

    out_trade_no = params.get("out_trade_no")
    if not out_trade_no:
        raise BadRequestError("回跳缺少订单号")

    # 2. 查单：确认交易真的成功（return 回跳可以被伪造，只验签还不够）
    trade_status = _query_trade_status(out_trade_no)

    order = db.query(Order).filter(Order.order_no == out_trade_no).first()
    if order is None:
        raise BadRequestError("订单不存在")

    # 3. 交易成功才改状态；已处理过的不重复改
    if trade_status in ("TRADE_SUCCESS", "TRADE_FINISHED"):
        if order.status == "pending_pay":
            order.status = "pending_ship"
            order.payment_method = "alipay"
            order.paid_at = datetime.now()
            db.commit()
            db.refresh(order)

    return {
        "order_no": out_trade_no,
        "status": order.status,
        "trade_status": trade_status,
    }
