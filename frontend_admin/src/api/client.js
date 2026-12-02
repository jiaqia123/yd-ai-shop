/* 请求层：token 注入、401 回登录、错误文案归一
   后端错误体统一是 {"detail": "..."}，Pydantic 422 的 detail 是数组，
   这里全部翻译成一句人话，页面 catch 到的一定是可以直接展示的 string。

   ⚠️ frontend_web/src/api/client.js 是本文件的对应拷贝。
   两个前端是两个独立的 npm 工程（各自的 node_modules 与构建），根目录再放一个 shared/
   会让 axios / antd 这些裸模块名解析不到依赖，所以只能各留一份 —— 改这里记得同步那边。
   下面 401 跳转用的是 import.meta.env.BASE_URL，后台是 /admin/、前台是 /，
   同一份逻辑在两边跳的自然是各自的登录页。 */
import axios from "axios";
import { message } from "antd";

const TOKEN_KEY = "yd_token";
const USER_KEY = "yd_user";

/** 登录态。键名沿用原生版，两个前端同源时能共用一份 */
export const tokenStore = {
  token() {
    return localStorage.getItem(TOKEN_KEY) || "";
  },
  user() {
    try {
      return JSON.parse(localStorage.getItem(USER_KEY) || "null");
    } catch {
      return null;
    }
  },
  save(token, user) {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    if (user) localStorage.setItem(USER_KEY, JSON.stringify(user));
  },
  clear() {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
  },
};

/** 把后端各种错误体拼成一句中文 */
export function extractError(data, status) {
  const d = data && data.detail;
  if (typeof d === "string") return d;
  // Pydantic 422：detail 是 [{loc:["body","phone"], msg:"..."}]
  if (Array.isArray(d)) {
    return d
      .map((e) => {
        const loc = Array.isArray(e.loc) ? e.loc.filter((x) => x !== "body").join(".") : "";
        return loc ? `${loc}：${e.msg}` : e.msg;
      })
      .join("；");
  }
  if (status === 422) return "提交的内容格式不正确，请检查后重试";
  if (status === 403) return "没有权限执行这个操作";
  if (status === 404) return "数据不存在或已被删除";
  return `请求失败（HTTP ${status}）`;
}

const http = axios.create({
  timeout: 25000,
  // 让错误直接进 catch，而不是 4xx 也走 then
  validateStatus: () => true,
});

http.interceptors.request.use((cfg) => {
  const t = tokenStore.token();
  if (t) cfg.headers.Authorization = `Bearer ${t}`;
  return cfg;
});

http.interceptors.response.use((res) => {
  const { status, data } = res;

  if (status >= 200 && status < 300) {
    return data;
  }

  // 401 要分两种：
  //   /auth/login 的 401 是「账号或密码不对」—— 得把原因弹给用户看，否则静默没提示；
  //   其它接口的 401 才是「token 过期/失效」—— 清态、回登录页。
  if (status === 401) {
    const isLogin = (res.config?.url || "").includes("/auth/login");
    const msg = extractError(data, status);
    if (isLogin) {
      message.error(msg);
    } else {
      tokenStore.clear();
      if (!location.hash.startsWith("#/login")) {
        location.replace(`${import.meta.env.BASE_URL}#/login?expired=1`);
      }
    }
    return Promise.reject(new Error(msg));
  }

  const msg = extractError(data, status);
  message.error(msg);
  return Promise.reject(new Error(msg));
});

export default http;
