/* 业务接口。命名和原生版 assets/api.js 一一对应，迁移时对照着看不会走神。
   分页参数统一走 clean()：后端把空串当成有值处理（keyword="" 会变成 ILIKE '%%'），
   传之前先剔掉空值更省事。

   ⚠️ frontend_web/src/api/index.js 里有一份对应的前台版本（AuthApi / MeApi / ShopApi）。
   两个工程各自独立安装依赖，没法共享一个源文件，改动时记得两边一起看。 */
import http from "./client";

/** 去掉 null / undefined / "" 三个"没填"的值 */
function clean(params = {}) {
  return Object.fromEntries(
    Object.entries(params).filter(([, v]) => v !== null && v !== undefined && v !== "")
  );
}

/* ===== 登录 ===== */
export const AuthApi = {
  login: (data) => http.post("/auth/login", data),
  me: () => http.get("/auth/me"),
  register: (data) => http.post("/auth/register", data),
};

/* ===== 看板 ===== */
export const DashboardApi = {
  overview: (days = 7) => http.get("/admin/dashboard", { params: { days } }),
};

/* ===== 经营分析（LangGraph 多智能体） =====
   建任务是异步的：POST 只返回 run_id，报告靠轮询 detail 拿。
   列表接口不带报告正文，避免 20 条报告把响应撑到几百 KB。 */
export const AnalysisApi = {
  create: (data) => http.post("/admin/analysis/runs", data),
  list: (params) => http.get("/admin/analysis/runs", { params: clean(params) }),
  detail: (id) => http.get(`/admin/analysis/runs/${id}`),
  latest: () => http.get("/admin/analysis/runs/latest"),
};

/* ===== 行为分析（埋点事件流） =====
   overview 一个接口拿全（对齐 /admin/dashboard 的做法）；
   events 是明细分页，筛选参数过 clean() 剔空值。 */
export const AdminTrackApi = {
  overview: (days = 7) => http.get("/admin/track/overview", { params: { days } }),
  events: (params) => http.get("/admin/track/events", { params: clean(params) }),
};

/* ===== 用户 ===== */
export const AdminUserApi = {
  list: (params) => http.get("/admin/users", { params: clean(params) }),
  detail: (id) => http.get(`/admin/users/${id}`),
  create: (data) => http.post("/admin/users", data),
  update: (id, data) => http.post(`/admin/users/${id}/update`, data),
  remove: (id) => http.post(`/admin/users/${id}/delete`),
};

/* ===== 轮播图 ===== */
export const AdminBannerApi = {
  list: (params) => http.get("/admin/banners", { params: clean(params) }),
  detail: (id) => http.get(`/admin/banners/${id}`),
  positions: () => http.get("/admin/banners/positions"),
  create: (data) => http.post("/admin/banners", data),
  update: (id, data) => http.post(`/admin/banners/${id}/update`, data),
  move: (id, direction) => http.post(`/admin/banners/${id}/move`, { direction }),
  remove: (id) => http.post(`/admin/banners/${id}/delete`),
};

/* ===== 分类 ===== */
export const AdminCategoryApi = {
  list: (params) => http.get("/admin/categories", { params: clean(params) }),
  tree: () => http.get("/admin/categories/tree"),
  options: () => http.get("/admin/categories/options"),
  detail: (id) => http.get(`/admin/categories/${id}`),
  create: (data) => http.post("/admin/categories", data),
  update: (id, data) => http.post(`/admin/categories/${id}/update`, data),
  remove: (id) => http.post(`/admin/categories/${id}/delete`),
};

/* ===== 商品 ===== */
export const AdminGoodsApi = {
  list: (params) => http.get("/admin/goods", { params: clean(params) }),
  detail: (id) => http.get(`/admin/goods/${id}`),
  create: (data) => http.post("/admin/goods", data),
  update: (id, data) => http.post(`/admin/goods/${id}/update`, data),
  setStatus: (id, isOnSale) => http.post(`/admin/goods/${id}/status`, { is_on_sale: isOnSale }),
  remove: (id) => http.post(`/admin/goods/${id}/delete`),
};

/* ===== 订单 ===== */
export const AdminOrderApi = {
  list: (params) => http.get("/admin/orders", { params: clean(params) }),
  options: () => http.get("/admin/orders/options"),
  detail: (id) => http.get(`/admin/orders/${id}`),
  create: (data) => http.post("/admin/orders", data),
  updateReceiver: (id, data) => http.post(`/admin/orders/${id}/update`, data),
  ship: (id) => http.post(`/admin/orders/${id}/ship`),
  receive: (id) => http.post(`/admin/orders/${id}/receive`),
  refund: (id) => http.post(`/admin/orders/${id}/refund`),
  cancel: (id) => http.post(`/admin/orders/${id}/cancel`),
  remove: (id) => http.post(`/admin/orders/${id}/delete`),
};

/* ===== 省市区 ===== */
export const AdminRegionApi = {
  list: (params) => http.get("/admin/regions", { params: clean(params) }),
  tree: () => http.get("/admin/regions/tree"),
  detail: (id) => http.get(`/admin/regions/${id}`),
  create: (data) => http.post("/admin/regions", data),
  update: (id, data) => http.post(`/admin/regions/${id}/update`, data),
  remove: (id) => http.post(`/admin/regions/${id}/delete`),
};

/* ===== 上传：七牛云直传，返回 { url } ===== */
function uploadFile(path, file) {
  const fd = new FormData();
  fd.append("file", file);
  // 不手写 Content-Type，交给浏览器带 boundary
  return http.post(path, fd, { headers: { "Content-Type": "multipart/form-data" } });
}

export const UploadApi = {
  avatar: (file) => uploadFile("/upload/avatar", file),
  banner: (file) => uploadFile("/upload/banner", file),
  category: (file) => uploadFile("/upload/category", file),
  goods: (file) => uploadFile("/upload/goods", file),
};

/* ===== 在线客服（坐席工作台 + 知识库）===== */
export const AdminCsApi = {
  stats: () => http.get("/admin/cs/stats"),
  sessions: (params) => http.get("/admin/cs/sessions", { params: clean(params) }),
  detail: (id) => http.get(`/admin/cs/sessions/${id}`),
  claim: (id) => http.post(`/admin/cs/sessions/${id}/claim`),
  reply: (id, text) => http.post(`/admin/cs/sessions/${id}/messages`, { text }),
  close: (id, remark) => http.post(`/admin/cs/sessions/${id}/close`, { remark }),
  kbDocs: () => http.get("/admin/cs/kb/docs"),
  // 重建索引要重新向量化 40+ 个片段，默认 25s 超时不够
  kbIngest: (rebuild = false) => http.post("/admin/cs/kb/ingest", null, { params: { rebuild }, timeout: 120000 }),
  kbSearch: (data) => http.post("/admin/cs/kb/search", data),
};
