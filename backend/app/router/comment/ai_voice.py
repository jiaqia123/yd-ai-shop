"""语音导购：听写通道 + 文本播报。

聊天内容仍然走 ai_guide 的文字接口 —— 语音只是它的输入输出方式：
    说 → /api/ai/voice/asr 出文字 → 页面照常用 GuideApi.send 发出去（商品卡片照旧）
    回复文字 → /api/ai/voice/tts 出 wav URL → 页面播报

为什么免登录：导购页游客也能聊（ai_guide 的 session 允许 guest），
真正的门槛在会话校验里，这里不重复拦，只限长度和大小。
"""
import logging

from fastapi import APIRouter, Depends, File, UploadFile, WebSocket, WebSocketDisconnect

from app.router.comment.ai_guide import verify_origin
from app.schemas.ai_guide import GuideSpeech
from app.service import voice_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/ai/voice", tags=["AI导购·语音"])


@router.websocket("/asr")
async def realtime_asr(websocket: WebSocket):
    """实时听写：浏览器把 16kHz PCM 分片发上来，识别文本用 final 事件回推。

    实时模型不可用时服务端会回一条 unavailable，页面自动切到下面的整段识别。
    """
    await websocket.accept()
    if not voice_service.enabled():
        await websocket.send_json({"type": "unavailable", "reason": "未配置模型密钥"})
        await websocket.close()
        return
    try:
        await voice_service.relay_asr(websocket.receive_text, websocket.send_json)
    except WebSocketDisconnect:
        pass
    except Exception as exc:  # 页面已关、上游断开都不该冒成 500
        logger.warning("实时听写中断：%s", exc)
    finally:
        try:
            await websocket.close()
        except Exception:
            pass


@router.post("/asr", summary="整段录音识别", dependencies=[Depends(verify_origin)])
async def upload_asr(file: UploadFile = File(...)):
    """兜底听写：页面把一段 16k 单声道 wav 传上来，返回识别文字。"""
    return {"text": voice_service.transcribe(await file.read())}


@router.post("/tts", summary="文字播报", dependencies=[Depends(verify_origin)])
def tts(data: GuideSpeech):
    """把导购回复合成成语音，返回可直接播放的 wav 地址。"""
    return {"url": voice_service.synthesize(data.text)}
