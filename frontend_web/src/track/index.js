/* 埋点 SDK —— 前台行为事件的唯一出口
 *
 * 页面只管调 track(event, props, goodsId)，不用关心队列 / 去重 / 离场补发：
 *
 *   import { track, trackPageView } from "../track";
 *   track("add_to_cart", { sku_id: 34, qty: 2 }, 12);
 *   trackPageView();                    // App.jsx 在路由变化时统一调
 *
 * 设计约定（规划文档第 6 节）：
 *   1. 失败静默：console.warn + 丢弃，绝不弹窗 —— 埋点不能影响购物主流程。
 *   2. visitor_id 存 localStorage["yd_visitor_id"]，游客也有；
 *      清缓存 = 新访客，这是可接受的口径（文档第 12 节决策 1）。
 *   3. 缓冲队列：满 10 条或 5 秒 flush 一次；pagehide / 页面隐藏时立即补发。
 *   4. 离场补发用 fetch(keepalive:true) 而不是 sendBeacon：
 *      sendBeacon 带不了 Authorization 头，keepalive 请求可以 —— 登录用户的
 *      最后几个事件不至于丢身份。浏览器不支持 keepalive 时退回 sendBeacon
 *      （那几条 user_id 会是 null，有 visitor_id，UV/漏斗口径不受影响）。
 *   5. 隐私红线：不读 DOM、不抓输入框内容、不采设备指纹。
 */

const VISITOR_KEY = "yd_visitor_id";
const TOKEN_KEY = "yd_token";
const FLUSH_SIZE = 10;
const FLUSH_MS = 5000;
const MAX_QUEUE = 200; // 队列上限：断网时别让内存被撑爆，丢最旧的

/** 访客 id：localStorage 里的 UUID，首次访问生成 */
function getVisitorId() {
  try {
    let v = localStorage.getItem(VISITOR_KEY);
    if (!v) {
      v =
        typeof crypto !== "undefined" && crypto.randomUUID
          ? `v_${crypto.randomUUID()}`
          : `v_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 10)}`;
      localStorage.setItem(VISITOR_KEY, v);
    }
    return v;
  } catch {
    // 隐身模式禁了 localStorage：退化为会话级随机 id
    return `v_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 10)}`;
  }
}

/** 当前路由 pathname（HashRouter：#/goods/12?x=1 -> /goods/12）。
 *  不含 query：搜索词走 props.keyword，别把脏查询串灌进 path 列 */
function currentPath() {
  const hash = window.location.hash || "#/";
  return hash.slice(1).split("?")[0] || "/";
}

const isDev = Boolean(import.meta.env && import.meta.env.DEV);

let queue = [];
let timer = null;

/** 发送一批。任何失败都静默 —— 上报没有"重试到成功"的义务 */
function send(batch) {
  const body = JSON.stringify({
    events: batch.map((e) => ({ ...e, visitor_id: getVisitorId() })),
  });
  let token = "";
  try {
    token = localStorage.getItem(TOKEN_KEY) || "";
  } catch {
    /* ignore */
  }

  try {
    fetch("/track", {
      method: "POST",
      keepalive: true, // 页面卸载后浏览器仍会把请求发完（≤64KB，一批事件远够）
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body,
    }).catch((err) => isDev && console.warn("[track] 上报失败（已丢弃）", err));
  } catch {
    // fetch 不可用（极老浏览器）：sendBeacon 兜底，代价是没有 Authorization 头
    try {
      navigator.sendBeacon?.(
        "/track",
        new Blob([body], { type: "application/json" })
      );
    } catch {
      /* 真的没办法了，丢就丢 */
    }
  }
}

/** 立即清空队列发送（定时到点 / 队列满 / 页面隐藏共用） */
function flush() {
  if (timer) {
    clearTimeout(timer);
    timer = null;
  }
  if (!queue.length) return;
  const batch = queue;
  queue = [];
  if (isDev) console.debug("[track] flush", batch.length, "条:", batch);
  send(batch);
}

function schedule() {
  if (timer || !queue.length) return;
  timer = setTimeout(flush, FLUSH_MS);
}

/**
 * 记一条行为事件。不 await、不返回值、内部全 try/catch —— 调用方零负担。
 * @param {string} event   白名单事件名（后端再校验一遍，写错只是被丢弃）
 * @param {object} [props] 附加信息，如 { keyword } / { sku_id, qty }
 * @param {number|null} [goodsId] 关联商品 id，热门商品统计靠它
 */
export function track(event, props = {}, goodsId = null) {
  try {
    if (queue.length >= MAX_QUEUE) queue.shift(); // 断网兜底：丢最旧的
    queue.push({
      event,
      path: currentPath(),
      goods_id: goodsId && goodsId > 0 ? goodsId : null,
      props: props && typeof props === "object" ? props : {},
    });
    if (isDev) console.debug("[track]", event, props, goodsId);
    if (queue.length >= FLUSH_SIZE) flush();
    else schedule();
  } catch (err) {
    if (isDev) console.warn("[track] 采集异常", err);
  }
}

/** 浏览页面：路由变化时由 App.jsx 统一调，页面自己不用管 */
export function trackPageView() {
  track("page_view");
}

// 页面隐藏/关闭时立即补发，防止"点了就跳走"的事件永远留在队列里
if (typeof window !== "undefined") {
  window.addEventListener("pagehide", flush);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") flush();
  });
}
