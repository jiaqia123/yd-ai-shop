"""语音导购：听写（实时 / 整段）和文本播报。

三块能力各自独立，全部走**业务空间域名**（从 DASHSCOPE_BASE_URL 推出来）：

    · relay_asr   浏览器 16kHz PCM → 本服务 → qwen3.5-omni-flash-realtime
                  只开 input_audio_transcription、create_response=False —— 模型只当耳朵，
                  回答仍由项目自己的 qwen-plus 导购智能体产出，商品卡片才不会丢。
    · transcribe  整段录音 → qwen3-asr-flash。实时模型没开通时的兜底（当前账号就是这种）。
    · synthesize  文本 → qwen3-tts-flash 合成的 wav URL，前端直接用 Audio 播。

为什么不 import fastapi：router 只管收音频、转事件，规则和异常都在这一层。
"""
import asyncio
import json
import os
import uuid
from pathlib import Path
from urllib.parse import urlparse

import requests

from app.service.exceptions import BadRequestError, UpstreamError

REALTIME_MODEL = os.getenv("AI_VOICE_REALTIME_MODEL", "qwen3.5-omni-flash-realtime")
ASR_MODEL = os.getenv("AI_VOICE_ASR_MODEL", "qwen3-asr-flash")
TTS_MODEL = os.getenv("AI_VOICE_TTS_MODEL", "qwen3-tts-flash")
VOICE = os.getenv("AI_VOICE_NAME", "Cherry")
MAX_TTS_CHARS = 600          # qwen3-tts-flash 单次上限约 600 字
MAX_AUDIO_BYTES = 8 << 20    # 一段话 8MB 足够，超了直接拒，避免被当上传盘用
VOICE_DIR = Path(__file__).resolve().parents[2] / "data" / "voice"

# 只做听写的会话配置：不生成回答、不留 TTS 输出，省 token 也不会跟导购智能体抢话。
ASR_SESSION = {
    "type": "session.update",
    "session": {
        "modalities": ["text"],
        "input_audio_transcription": {"model": "qwen3-asr-flash-realtime"},
        "input_audio_format": "pcm",
        "audio": {"input": {"format": {"type": "pcm", "sample_rate": 16000}}},
        "turn_detection": {"type": "server_vad", "create_response": False, "interrupt_response": True},
    },
}


def enabled() -> bool:
    return bool(os.getenv("DASHSCOPE_API_KEY"))


def _host() -> str:
    """业务空间域名。用 sk-ws- 开头的 key 调实时接口必须走它，公共域名会报 AccessDenied。"""
    base = os.getenv("DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com").rstrip("/")
    parsed = urlparse(base)
    return f"{parsed.scheme}://{parsed.netloc}"


# 播报不能走业务空间域名：qwen3-tts-flash 在那里直接 400（实测），公共域名才通。
TTS_HOST = "https://dashscope.aliyuncs.com"


def _headers() -> dict:
    return {"Authorization": f"Bearer {os.environ.get('DASHSCOPE_API_KEY', '')}"}


def _post(path: str, payload: dict, timeout: int = 40, host: str | None = None) -> dict:
    """直连百炼（trust_env=False：本机代理会拦这类请求）"""
    session = requests.Session()
    session.trust_env = False
    resp = session.post(f"{host or _host()}{path}", headers=_headers(), json=payload, timeout=timeout)
    if resp.status_code != 200:
        raise UpstreamError(f"语音服务返回 {resp.status_code}：{resp.text[:120]}")
    return resp.json()


def synthesize(text: str) -> str:
    """文字 → 可播放的 wav URL（合成结果在 OSS 上，有效期约 24 小时）"""
    text = (text or "").strip()
    if not text:
        raise BadRequestError("没有可播报的内容")
    data = _post(
        "/api/v1/services/aigc/multimodal-generation/generation",
        {
            "model": TTS_MODEL,
            "input": {"text": text[:MAX_TTS_CHARS], "voice": VOICE, "language_type": "Chinese"},
        },
        host=TTS_HOST,
    )
    url = ((data.get("output") or {}).get("audio") or {}).get("url")
    if not url:
        raise UpstreamError("语音合成没有返回音频")
    return url


def transcribe(raw: bytes) -> str:
    """整段录音 → 文字。用 qwen3-asr-flash，本地文件经 SDK 以 data URL 送上去。"""
    if not raw:
        raise BadRequestError("没有收到录音")
    if len(raw) > MAX_AUDIO_BYTES:
        raise BadRequestError("录音太长了，请分段说")

    # 沙箱里 tempfile 探测会被拦，所以固定落在 data/voice 下，用完即删。
    VOICE_DIR.mkdir(parents=True, exist_ok=True)
    path = VOICE_DIR / f"{uuid.uuid4().hex}.wav"
    path.write_bytes(raw)
    try:
        import dashscope
        from dashscope import MultiModalConversation

        dashscope.base_http_api_url = f"{_host()}/api/v1"
        resp = MultiModalConversation.call(
            api_key=os.environ.get("DASHSCOPE_API_KEY", ""),
            model=ASR_MODEL,
            messages=[{"role": "user", "content": [{"audio": f"file://{path}"}]}],
        )
        if resp.status_code != 200:
            raise UpstreamError(f"语音识别失败：{resp.message or resp.code}")
        choices = (resp.output or {}).get("choices") or []
        content = (choices[0].get("message") or {}).get("content") or [] if choices else []
        return "".join(part.get("text", "") for part in content).strip()
    finally:
        path.unlink(missing_ok=True)


async def relay_asr(receive_text, send_json) -> None:
    """实时听写中继：浏览器 ⇄ 本服务 ⇄ omni-realtime。

    receive_text/send_json 由 router 传进来（分别是 websocket.receive_text 与
    websocket.send_json），这样本层不用知道 FastAPI 的存在。

    实时模型没开通时（AccessDenied.Unpurchased），发一条 unavailable 让页面
    自动切到「录一段再传」的兜底模式，而不是让麦克风直接哑掉。
    """
    import websockets

    url = f"wss://{urlparse(_host()).netloc}/api-ws/v1/realtime?model={REALTIME_MODEL}"
    try:
        omni = await websockets.connect(url, additional_headers=_headers(), max_size=8 << 20)
    except Exception as exc:  # 网络/鉴权失败都走兜底
        await send_json({"type": "unavailable", "reason": f"实时语音通道连接失败：{exc}"})
        return

    stop = asyncio.Event()

    async def to_omni():
        try:
            while True:
                msg = json.loads(await receive_text())
                if msg.get("type") == "audio" and msg.get("data"):
                    await omni.send(json.dumps({"type": "input_audio_buffer.append", "audio": msg["data"]}))
        except Exception:  # 浏览器断开 / 页面切走
            pass
        finally:
            stop.set()

    async def to_browser():
        try:
            async for raw in omni:
                event = json.loads(raw)
                kind = event.get("type") or ""
                # 模型未开通时上游只回一个 {code, message}，没有 type 字段 —— 按 code 兜住
                code = str(event.get("code") or (event.get("error") or {}).get("code") or "")
                if "AccessDenied" in code or "Unpurchased" in code:
                    await send_json({"type": "unavailable", "reason": "实时语音模型未开通，已切到录音识别"})
                    stop.set()
                    return
                if kind == "session.updated":
                    await send_json({"type": "ready"})
                elif kind == "input_audio_buffer.speech_started":
                    await send_json({"type": "speech_started"})
                elif kind == "conversation.item.input_audio_transcription.completed":
                    text = (event.get("transcript") or "").strip()
                    if text:
                        await send_json({"type": "final", "text": text})
                elif kind == "conversation.item.input_audio_transcription.text":
                    # 中间结果（边说边显示）
                    if event.get("text"):
                        await send_json({"type": "partial", "text": event["text"]})
                elif kind in ("error", "invalid_request_error"):
                    await send_json({"type": "error", "message": str(event.get("error") or event)[:200]})
        finally:
            stop.set()

    try:
        await omni.send(json.dumps(ASR_SESSION))
        receiver = asyncio.create_task(to_omni())
        sender = asyncio.create_task(to_browser())
        _, pending = await asyncio.wait({receiver, sender}, return_when=asyncio.FIRST_COMPLETED)
        # 一边结束就把另一边也收掉：浏览器关页面、上游拒绝模型都会走到这里。
        for task in pending:
            task.cancel()
    finally:
        await omni.close()
