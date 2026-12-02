/* 前台接口。后台那套 Admin* 在 frontend_admin/src/api/index.js，别混进来 ——
   这个包里的东西都应该能在浏览器里匿名调用，或者只操作"我自己的"数据。

   三处约定：
   1. 分页参数统一过 clean()：后端把空串当有值（keyword="" 变成 ILIKE '%%'），先剔掉更省事
   2. 自助接口路径里没有 id（/users/me、/cart），服务端用当前登录用户，前端传不了别人的
   3. 数组参数（如规格筛选 attr）用 paramsSerializer.indexes = null，
      序列化成 `attr=a&attr=b`；axios 默认会生成 `attr[]=a`，FastAPI 认不出来 */
import http from "./client";

/** 去掉 null / undefined / "" 三个"没填"的值（空数组也会被 axios 跳过，留着无妨） */
function clean(params = {}) {
  return Object.fromEntries(
    Object.entries(params).filter(([, v]) => v !== null && v !== undefined && v !== "")
  );
}

/** 数组参数的序列化方式：重复 key，不加 [] 后缀 */
const REPEAT_KEY = { indexes: null };

/* ===== 登录 / 注册 ===== */
export const AuthApi = {
  login: (data) => http.post("/auth/login", data),
  me: () => http.get("/auth/me"),
  register: (data) => http.post("/auth/register", data),
};

/* ===== 我的资料：路径里没有 id，越权参数在协议层就不存在 ===== */
export const MeApi = {
  profile: () => http.get("/users/me"),
  update: (data) => http.post("/users/me/update", data),
};

/* ===== 商城只读（全部免登录） ===== */
export const ShopApi = {
  banners: (position = "home") => http.get("/banners", { params: { position } }),
  categoryTree: () => http.get("/categories/tree"),
  /**
   * 商品列表
   * @param {object} params page/limit/keyword/category_id/sort/attr[]
   *   sort: default 综合 | sales 销量 | new 最新
   *   attr: ["颜色:黑色", "尺码:M"]，多个是 AND 且要求同一个 SKU 同时满足
   */
  goods: (params) =>
    http.get("/goods", { params: clean(params), paramsSerializer: REPEAT_KEY }),
  goodsDetail: (id) => http.get(`/goods/${id}`),
  regionTree: () => http.get("/regions/tree"),
};

/* ===== 购物车（全部要登录；用户编号从 token 取，不传） ===== */
export const CartApi = {
  list: () => http.get("/cart"),
  count: () => http.get("/cart/count"),
  /** @param {{goods_id:number, sku_id:number, quantity:number}} data */
  add: (data) => http.post("/cart", data),
  update: (id, quantity) => http.post(`/cart/${id}/update`, { quantity }),
  remove: (id) => http.post(`/cart/${id}/delete`),
  clear: () => http.post("/cart/clear"),
};

/* ===== 收货地址（全部要登录；用户编号从 token 取，路径里没有 user_id） ===== */
export const AddressApi = {
  list: () => http.get("/address"),
  /** 结算页默认地址；没有地址时返回 null，不报错 */
  default: () => http.get("/address/default"),
  detail: (id) => http.get(`/address/${id}`),
  /** @param {{receiver,phone,province_id,city_id?,district_id?,detail,is_default?,tag?}} data */
  create: (data) => http.post("/address", data),
  update: (id, data) => http.post(`/address/${id}/update`, data),
  setDefault: (id) => http.post(`/address/${id}/default`),
  remove: (id) => http.post(`/address/${id}/delete`),
};

/* ===== 收藏（要登录；加/删都幂等，用 goods_id 做 key） ===== */
export const FavoriteApi = {
  list: (params) => http.get("/favorites", { params: clean(params) }),
  check: (goodsId) => http.get("/favorites/check", { params: { goods_id: goodsId } }),
  add: (goodsId) => http.post("/favorites", { goods_id: goodsId }),
  remove: (goodsId) => http.post(`/favorites/${goodsId}/delete`),
  clear: () => http.post("/favorites/clear"),
};

/* ===== 我的订单（要登录；用订单号而不是自增 id） ===== */
export const OrderApi = {
  /** 结算下单：地址 + 要结算的购物车行（不传 = 全部有效行） */
  checkout: (data) => http.post("/orders/checkout", data),
  /** @param {{page,limit,status}} params status 用 all 表示全部 */
  mine: (params) => http.get("/orders/me", { params: clean(params) }),
  counts: () => http.get("/orders/me/counts"),
  detail: (orderNo) => http.get(`/orders/me/${orderNo}`),
  pay: (orderNo, method = "balance") =>
    http.post(`/orders/me/${orderNo}/pay`, { method }),
  cancel: (orderNo) => http.post(`/orders/me/${orderNo}/cancel`),
  receive: (orderNo) => http.post(`/orders/me/${orderNo}/receive`),
};

/* ===== 会员中心（要登录） ===== */
export const MemberApi = {
  /** 余额 + 各状态订单数 + 收藏/购物车/地址数量，一次拿全 */
  summary: () => http.get("/users/me/summary"),
  recharge: (amount) => http.post("/users/me/recharge", { amount }),
  /** 改密码必须给原密码（/users/me/update 已经不接受 password 了） */
  changePassword: (oldPassword, newPassword) =>
    http.post("/users/me/password", {
      old_password: oldPassword,
      new_password: newPassword,
    }),
};

/* ===== 上传头像：注册页还没登录就要能传，所以是公开接口 ===== */
export function uploadAvatar(file) {
  const fd = new FormData();
  fd.append("file", file);
  // 不手写 Content-Type，交给浏览器带 boundary
  return http.post("/upload/avatar", fd, { headers: { "Content-Type": "multipart/form-data" } });
}
