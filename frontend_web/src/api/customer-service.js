import http from "./client";

const root = "/api/cs";

/** 在线客服：会话是「建或复用」，所以每次打开面板都可以无脑调 open() */
export const CsApi = {
  status: () => http.get(`${root}/status`),
  open: () => http.post(`${root}/sessions`),
  read: (id) => http.get(`${root}/sessions/${id}`),
  poll: (id, after) => http.get(`${root}/sessions/${id}/poll`, { params: { after } }),
  // 后端要跑一轮模型 + 检索，留足 90s；超时的话轮询还能把回复捞回来
  send: (id, text) => http.post(`${root}/sessions/${id}/messages`, { text }, { timeout: 90000 }),
  handoff: (id, reason) => http.post(`${root}/sessions/${id}/handoff`, { reason: reason || null }),
  close: (id) => http.post(`${root}/sessions/${id}/close`, {}),
};
