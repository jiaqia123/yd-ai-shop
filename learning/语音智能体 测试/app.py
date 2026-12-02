"""麦克风语音转给 qwen3.5-omni-flash-realtime，把文字和语音送回页面。

python app.py
打开 http://127.0.0.1:8765/app.html
"""

import asyncio
import json
import os
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from dotenv import load_dotenv
load_dotenv()

import websockets

ROOT = Path(__file__).resolve().parent
ROOT = Path(__file__).resolve().parent
URL = "wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3.5-omni-plus-realtime"

def api_key() -> str:
    key = os.getenv("DASHSCOPE_API_KEY", "").strip()
    if key:
        return key
    env_file = ROOT / "backend" / ".env"
    if not env_file.exists():
        return ""
    for line in env_file.read_text(encoding="utf-8").splitlines():
        if line.startswith("DASHSCOPE_API_KEY="):
            return line.split("=", 1)[1].strip()
    return ""

async def open_omni():
    headers = {"Authorization": f"Bearer {api_key()}"}
    try:
        return await websockets.connect(URL, additional_headers=headers, max_size=8 * 1024 * 1024)
    except TypeError:
        return await websockets.connect(URL, extra_headers=headers, max_size=8 * 1024 * 1024)

async def bridge(browser):
    if not api_key():
        await browser.send(json.dumps({"type": "error", "message": "缺少 DASHSCOPE_API_KEY"}))
        return
    omni = await open_omni()
    await omni.send(json.dumps({
        "type": "session.update",
        "session": {
            "modalities": ["text", "audio"],
            "voice": "Ethan",
            "instructions": "你是语音助手。用户说完后，用一句很短的中文回答。",
            "input_audio_format": "pcm16",
            "output_audio_format": "pcm16",
            "audio": {
                "input": {"format": {"type": "pcm", "sample_rate": 16000}},
                "output": {"format": {"type": "pcm", "sample_rate": 24000}},
            },
            "input_audio_transcription": {"model": "gummy-realtime-v1"},
            "turn_detection": {
                "type": "server_vad",
                "create_response": True,
                "interrupt_response": True,
            },
        },
    }))
    await browser.send(json.dumps({"type": "ready"}))

    async def to_omni():
        async for raw in browser:
            msg = json.loads(raw)
            if msg.get("type") == "interrupt":
                await omni.send(json.dumps({"type": "response.cancel"}))
            elif msg.get("type") == "audio" and msg.get("data"):
                await omni.send(json.dumps({"type": "input_audio_buffer.append", "audio": msg["data"]}))

    async def to_browser():
        async for raw in omni:
            event = json.loads(raw)
            kind = event.get("type") or ""
            if kind == "input_audio_buffer.speech_started":
                await browser.send(json.dumps({"type": "cut"}))
            elif kind == "response.created":
                await browser.send(json.dumps({"type": "listen"}))
            elif kind == "conversation.item.input_audio_transcription.completed":
                text = event.get("transcript") or ""
                if text:
                    await browser.send(json.dumps({"type": "user", "text": text}, ensure_ascii=False))
            elif kind == "response.audio_transcript.delta":
                if event.get("delta"):
                    await browser.send(json.dumps({"type": "bot", "text": event["delta"]}, ensure_ascii=False))
            elif kind in ("response.audio.delta", "response.output_audio.delta"):
                audio = event.get("delta") or event.get("audio")
                if audio:
                    await browser.send(json.dumps({"type": "audio", "data": audio}))
            elif kind in ("error", "invalid_request_error"):
                text = str(event.get("error") or event).lower()
                if "cancel" in text or "no active response" in text:
                    continue
                await browser.send(json.dumps({"type": "error", "message": str(event.get("error") or event)}, ensure_ascii=False))

    try:
        await asyncio.gather(to_omni(), to_browser())
    finally:
        await omni.close()

def serve_page():
    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(ROOT), **kwargs)

    ThreadingHTTPServer(("127.0.0.1", 8765), Handler).serve_forever()

async def main():
    print("打开 http://127.0.0.1:8765/app.html")
    async with websockets.serve(bridge, "127.0.0.1", 8766, max_size=8 * 1024 * 1024):
        await asyncio.Future()

if __name__ == "__main__":
    threading.Thread(target=serve_page, daemon=True).start()
    asyncio.run(main())
