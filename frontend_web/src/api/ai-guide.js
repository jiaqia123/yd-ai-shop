import http from "./client";

const root = "/api/ai";
export const GuideApi = {
  status: () => http.get(`${root}/status`),
  create: () => http.post(`${root}/sessions`),
  claim: (session_id) => http.post(`${root}/sessions/claim`, { session_id }),
  read: (id) => http.get(`${root}/sessions/${id}`),
  send: (id, payload) => http.post(`${root}/sessions/${id}/messages`, payload, { timeout: 100000 }),
  confirm: (payload) => http.post(`${root}/checkout/confirm`, payload),
};

export const requestId = () => crypto.randomUUID().replaceAll("-", "");
export const GUIDE_SESSION_KEY = "yd_guide_session";

/** 语音导购：听写走 WebSocket（实时）/ 上传（兜底），播报拿回一个 wav 地址 */
export const VoiceApi = {
  tts: (text) => http.post(`${root}/voice/tts`, { text }),
  asr: (blob) => {
    const form = new FormData();
    form.append("file", blob, "speech.wav");
    return http.post(`${root}/voice/asr`, form);
  },
};

/** 实时听写的地址：与页面同源，dev 下由 vite 代理到 8000 */
export const voiceSocketUrl = () =>
  `${location.protocol === "https:" ? "wss:" : "ws:"}//${location.host}${root}/voice/asr`;
