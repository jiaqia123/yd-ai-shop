"""支付宝支付回调（学习版：本地沙箱，只有 return 回跳，无异步通知）

老师教的两条回传路径，先分清谁是谁：
    · return_url —— 付完款支付宝把**浏览器**跳回这里。浏览器发起的跳转，
      127.0.0.1 能访问 → 本地沙箱能跑通整条链路，这正是学习版只用它的原因。
    · notify_url —— 支付宝**服务器**主动 POST 回调。它够不到 127.0.0.1，
      本地跑不了 → 学习版不接（生产环境它是「已付款」的唯一可信信号）。

return 回跳到这里后要做的三步（都在 payment_service.handle_return 里）：
    1. 验签：用支付宝公钥验 RSA2，确认「这确实是支付宝跳回来的、参数没被篡改」；
    2. 查单：return 回跳不带交易状态，再调 alipay.trade.query 确认真的 TRADE_SUCCESS；
    3. 改状态：确认付款后把订单从待付款改成待发货。

为什么放 comment/（免登录）：支付宝回跳时浏览器可能没带 token，不能要求登录；
真正的身份校验是**验签**，不是 token。
"""
import logging

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.service import payment_service

logger = logging.getLogger("yd_ai_shop.pay")

router = APIRouter(prefix="/pay", tags=["支付回调"])


@router.get("/alipay/return", summary="支付宝同步回跳")
def alipay_return(request: Request, db: Session = Depends(get_db)):
    """用户付完款，支付宝把浏览器跳回这里（学习版的支付结果确认点）。

    处理顺序：验签 -> 查单 -> 改状态，做完把人导去「我的订单」列表
    （/#/member/orders），那里会重新拉一次订单、按订单真实状态显示。
    """
    params = dict(request.query_params)

    # 验签失败（伪造请求）、查单未成功等都会在 handle_return 里抛 BadRequestError，
    # 这里不把异常转成一屏 JSON 甩给浏览器，而是记到日志、照样跳去订单列表 ——
    # 订单状态本身就是答案。记日志是为了学习/排查时能看清「为什么没改状态」。
    try:
        payment_service.handle_return(db, params)
    except Exception as exc:  # noqa: BLE001 —— 这里就是要兜住所有回跳异常，让浏览器能正常落地
        db.rollback()
        logger.warning("支付宝回跳处理失败：%s", exc)

    return RedirectResponse("/#/member/orders", status_code=302)
