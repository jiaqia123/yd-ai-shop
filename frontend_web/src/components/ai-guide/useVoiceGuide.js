/* 语音导购：麦克风 ⇄ 文字 ⇄ 播报

   听写有两条通道，页面对用户表现一样（点一下就能说话）：
     · 实时：WebSocket 把 16kHz PCM 分片发给后端，边说边出字，静音由服务端 VAD 判断；
     · 兜底：实时模型没开通时后端会回 unavailable，页面切成「说完自动断句」，
       本地做静音检测，整段 wav 上传识别（当前账号就是这条）。

   播报用 qwen3-tts 合成的 wav。打断靠麦克风能量：播报中一旦检测到有人说话，
   立刻停音频并继续听 —— 这就是「播报中也能插话」的实现，不依赖模型本身。

   两条通道都要对外报「现在有没有人在说话」（hearing）和当前音量（levelRef），
   页面拿它画跳动的波形条，没人说话时整条隐藏。
*/
import { useCallback, useEffect, useRef, useState } from "react";
import { VoiceApi, voiceSocketUrl } from "../../api/ai-guide";

const RATE = 16000;          // 送出去的采样率
const SPEECH_LEVEL = 0.02;   // 判断「有人说话」的音量（RMS）
const BARGE_LEVEL = 0.06;    // 播报中打断的门槛，比识别门槛高，免得被喇叭自己的声音触发
const QUIET_MS = 260;        // 连续安静这么久才算「说完了」，句中换气不该让提示闪
const SILENCE_MS = 900;      // 兜底通道：静音这么久算这句说完
const MIN_SPEECH_MS = 300;   // 太短的杂音不送识别

function resample(input, fromRate) {
  if (fromRate === RATE) return input;
  const ratio = fromRate / RATE;
  const out = new Float32Array(Math.max(1, Math.round(input.length / ratio)));
  for (let i = 0; i < out.length; i++) {
    const idx = i * ratio;
    const i0 = Math.floor(idx);
    const i1 = Math.min(i0 + 1, input.length - 1);
    out[i] = input[i0] * (1 - (idx - i0)) + input[i1] * (idx - i0);
  }
  return out;
}

function toPcm16(float32) {
  const pcm = new Int16Array(float32.length);
  for (let i = 0; i < float32.length; i++) {
    const s = Math.max(-1, Math.min(1, float32[i]));
    pcm[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  return pcm;
}

function toBase64(pcm) {
  const bytes = new Uint8Array(pcm.buffer);
  let binary = "";
  for (let i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i]);
  return btoa(binary);
}

/** 16k 单声道 16bit 的 wav 容器 */
function encodeWav(pcm, rate = RATE) {
  const buffer = new ArrayBuffer(44 + pcm.length * 2);
  const view = new DataView(buffer);
  const str = (offset, text) => {
    for (let i = 0; i < text.length; i++) view.setUint8(offset + i, text.charCodeAt(i));
  };
  str(0, "RIFF");
  view.setUint32(4, 36 + pcm.length * 2, true);
  str(8, "WAVEfmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, rate, true);
  view.setUint32(28, rate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  str(36, "data");
  view.setUint32(40, pcm.length * 2, true);
  new Int16Array(buffer, 44).set(pcm);
  return new Blob([buffer], { type: "audio/wav" });
}

function level(float32) {
  let sum = 0;
  for (let i = 0; i < float32.length; i++) sum += float32[i] * float32[i];
  return Math.sqrt(sum / float32.length);
}

export function useVoiceGuide({ onText }) {
  const [on, setOn] = useState(false);
  const [state, setState] = useState("idle"); // idle | listening | recognizing | speaking
  const [hint, setHint] = useState("");
  const [channel, setChannel] = useState(""); // realtime | upload
  const [hearing, setHearing] = useState(false); // 此刻是否有人正在说话（驱动波形条显隐）

  const textRef = useRef(onText);
  textRef.current = onText;
  const wsRef = useRef(null);
  const ctxRef = useRef(null);
  const streamRef = useRef(null);
  const nodeRef = useRef(null);
  const audioRef = useRef(null);
  const bufferRef = useRef([]);       // 兜底通道攒的 16k 采样
  const spokeRef = useRef(false);     // 这一句里是否已经出现过语音
  const silenceRef = useRef(0);       // 连续静音毫秒
  const loudRef = useRef(0);          // 连续超标帧数（打断用）
  const uploadingRef = useRef(false);
  const onRef = useRef(false);        // 用 ref 判断「还开着」，避免闭包拿到旧 state
  const channelRef = useRef("");      // 同上：录音回调里读不到最新的 channel state
  const levelRef = useRef(0);         // 平滑后的音量（0~1），波形条逐帧读它，不走 state
  const hearingRef = useRef(false);   // 同上的镜像，回调里判状态用
  const quietRef = useRef(0);         // 连续安静的毫秒数

  const stopAudio = useCallback(() => {
    if (audioRef.current) {
      audioRef.current.onended = null;
      audioRef.current.pause();
      audioRef.current = null;
    }
  }, []);

  /** 播报一段回复。播报期间麦克风继续采，用来做打断 */
  const speak = useCallback(
    async (text) => {
      const content = (text || "").trim();
      if (!onRef.current || !content) return;
      stopAudio();
      try {
        const { url } = await VoiceApi.tts(content);
        if (!onRef.current) return;
        const audio = new Audio(url);
        audioRef.current = audio;
        audio.onended = () => {
          if (audioRef.current === audio) audioRef.current = null;
          setState(onRef.current ? "listening" : "idle");
        };
        setState("speaking");
        await audio.play();
      } catch {
        setState("listening");
      }
    },
    [stopAudio]
  );

  const finishUpload = useCallback(async () => {
    if (uploadingRef.current) return;
    const samples = bufferRef.current;
    bufferRef.current = [];
    // 注意：bufferRef 装的是「分片数组」，时长要把各片采样数加起来算，
    // 直接用 samples.length 会得到「分片个数」，一句话会被当成几毫秒丢掉。
    const total = samples.reduce((n, chunk) => n + chunk.length, 0);
    const speechMs = (total / RATE) * 1000;
    spokeRef.current = false;
    silenceRef.current = 0;
    if (speechMs < MIN_SPEECH_MS) return;
    uploadingRef.current = true;
    setState("recognizing");
    try {
      const merged = new Float32Array(total);
      let offset = 0;
      for (const chunk of samples) {
        merged.set(chunk, offset);
        offset += chunk.length;
      }
      const { text } = await VoiceApi.asr(encodeWav(toPcm16(merged)));
      if (text) textRef.current?.(text);
    } catch {
      /* 错误提示由请求层统一弹 */
    } finally {
      uploadingRef.current = false;
      setState(onRef.current ? "listening" : "idle");
    }
  }, []);

  /** 每帧音频：实时通道直接发，兜底通道靠能量断句 */
  const handleChunk = useCallback(
    (input, fromRate) => {
      const ms = (input.length / fromRate) * 1000;
      const raw = level(input);

      // 音量与「有没有人在说话」对两条通道都要算，所以必须在分支之前。
      // 上升快、回落慢：条子跟着人声走，但不会被单帧毛刺带得乱跳。
      levelRef.current = raw > levelRef.current ? raw : levelRef.current * 0.75 + raw * 0.25;
      // 播报中门槛更高：此时麦克风会收到一点喇叭外放，按识别门槛会一直判成「有人说话」。
      const gate = audioRef.current ? BARGE_LEVEL : SPEECH_LEVEL;
      if (raw > gate) {
        quietRef.current = 0;
        if (!hearingRef.current) {
          hearingRef.current = true;
          setHearing(true);
        }
      } else if (hearingRef.current) {
        quietRef.current += ms;
        if (quietRef.current >= QUIET_MS) {
          hearingRef.current = false;
          setHearing(false);
        }
      }

      const ws = wsRef.current;
      const realtime = !!(ws && ws.readyState === WebSocket.OPEN && channelRef.current === "realtime");
      const push = () => ws.send(JSON.stringify({ type: "audio", data: toBase64(toPcm16(resample(input, fromRate))) }));

      // 播报中：只判打断，不采集 —— 否则会把喇叭里放出来的声音当成用户的话录进去。
      // 连续 3 帧超过打断门槛才动手，避免一声咳嗽就把回答掐了。
      if (audioRef.current) {
        loudRef.current = raw > BARGE_LEVEL ? loudRef.current + 1 : 0;
        if (loudRef.current < 3) {
          if (realtime) push();
          return;
        }
        loudRef.current = 0;
        stopAudio();
        setState("listening");
        // 打断后这一帧继续往下走，用户开口的第一个字不会丢
      }

      if (realtime) {
        push();
        return;
      }
      if (channelRef.current !== "upload") return;

      bufferRef.current.push(resample(input, fromRate));
      if (raw > SPEECH_LEVEL) {
        spokeRef.current = true;
        silenceRef.current = 0;
        setState("listening");
        return;
      }
      if (!spokeRef.current) return;
      silenceRef.current += ms;
      if (silenceRef.current >= SILENCE_MS) finishUpload();
    },
    [finishUpload, stopAudio]
  );

  const stop = useCallback(() => {
    onRef.current = false;
    setOn(false);
    setState("idle");
    setHint("");
    channelRef.current = "";
    setChannel("");
    stopAudio();
    wsRef.current?.close();
    wsRef.current = null;
    nodeRef.current?.disconnect();
    nodeRef.current = null;
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    ctxRef.current?.close();
    ctxRef.current = null;
    bufferRef.current = [];
    spokeRef.current = false;
    silenceRef.current = 0;
    loudRef.current = 0;
    quietRef.current = 0;
    levelRef.current = 0;
    hearingRef.current = false;
    setHearing(false);
  }, [stopAudio]);

  const start = useCallback(async () => {
    if (!navigator.mediaDevices?.getUserMedia) {
      setHint("当前浏览器不支持麦克风");
      return;
    }
    onRef.current = true;
    setOn(true);
    setHint("正在打开麦克风…");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 },
      });
      streamRef.current = stream;
      const ctx = new AudioContext();
      ctxRef.current = ctx;
      // 没有真实点击手势时 AudioContext 是 suspended，onaudioprocess 根本不跑 ——
      // 必须显式恢复，否则麦克风「打开了」却永远收不到音频。
      await ctx.resume();
      const source = ctx.createMediaStreamSource(stream);
      const node = ctx.createScriptProcessor(4096, 1, 1);
      const mute = ctx.createGain();
      mute.gain.value = 0; // 不把麦克风回放出来，否则会自己听自己
      source.connect(node);
      node.connect(mute);
      mute.connect(ctx.destination);
      nodeRef.current = node;
      channelRef.current = "upload";
      setChannel("upload");
      setState("listening");
      setHint("正在连接实时听写…");
      node.onaudioprocess = (ev) => handleChunk(ev.inputBuffer.getChannelData(0), ctx.sampleRate);

      // 实时通道：连上就切过去，连不上就一直用兜底那条
      const ws = new WebSocket(voiceSocketUrl());
      wsRef.current = ws;
      ws.onmessage = (ev) => {
        const msg = JSON.parse(ev.data);
        if (msg.type === "ready") {
          channelRef.current = "realtime";
          setChannel("realtime");
          setHint("我在听，直接说就行");
        } else if (msg.type === "unavailable") {
          ws.close();
          wsRef.current = null;
          channelRef.current = "upload";
          setChannel("upload");
          setHint("说完停顿一下，我自动识别");
        } else if (msg.type === "speech_started") {
          stopAudio(); // 用户在说话，先闭嘴
          setState("listening");
        } else if (msg.type === "partial") {
          setHint(`听到：${msg.text}`);
        } else if (msg.type === "final") {
          setHint("听到了，正在找商品…");
          textRef.current?.(msg.text);
        } else if (msg.type === "error") {
          setHint(msg.message || "语音服务出了点问题");
        }
      };
      ws.onclose = () => {
        if (channelRef.current === "realtime") return;
        channelRef.current = "upload";
        setChannel("upload");
        setHint("说完停顿一下，我自动识别");
      };
      ws.onerror = () => {
        channelRef.current = "upload";
        setChannel("upload");
        setHint("说完停顿一下，我自动识别");
      };
    } catch {
      setHint("没拿到麦克风权限，请在浏览器地址栏允许后重试");
      stop();
    }
  }, [handleChunk, stop, stopAudio]);

  const toggle = useCallback(() => {
    if (onRef.current) stop();
    else start();
  }, [start, stop]);

  useEffect(() => stop, [stop]); // 离开页面收掉麦克风和音频

  return { on, state, hint, channel, hearing, levelRef, toggle, stop, speak, stopSpeaking: stopAudio };
}
