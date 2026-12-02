import dayjs from "dayjs";

/** 千分位金额（卡片、合计用） */
export function money(v) {
  return Number(v || 0).toLocaleString("zh-CN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

/** 不带千分位的金额（表格里列宽紧张时用） */
export function fmtMoney(v) {
  return Number(v || 0).toFixed(2);
}

/** 时间：2026-10-20T07:23:37 -> 2026-10-20 15:23 */
export function fmtTime(s) {
  if (!s) return "-";
  const d = dayjs(s);
  return d.isValid() ? d.format("YYYY-MM-DD HH:mm") : String(s);
}

export function fmtDate(s) {
  if (!s) return "-";
  const d = dayjs(s);
  return d.isValid() ? d.format("YYYY-MM-DD") : String(s);
}

/** 头像占位：取昵称首字 */
export function firstChar(name) {
  return String(name || "?").trim().charAt(0).toUpperCase();
}

/**
 * 环比文案。
 * 基期为 0 时不能算百分比（除以 0 = 无穷大，写 ∞% 没人看得懂），
 * 直接说"昨日 0 单"，让读者自己判断这是从无到有。
 */
export function deltaText(cur, prev, unit) {
  if (!prev) return { text: `昨日 0 ${unit}`, type: "flat" };
  const pct = ((cur - prev) / prev) * 100;
  if (Math.abs(pct) < 0.05) return { text: "与昨日持平", type: "flat" };
  // 涨红跌绿是 A 股习惯
  return {
    text: `${pct > 0 ? "↑" : "↓"} ${Math.abs(pct).toFixed(1)}% 较昨日`,
    type: pct > 0 ? "up" : "down",
  };
}

/** 订单状态：中文名 + antd Tag 颜色。撤销/退款是终态，状态机在后端 */
export const ORDER_STATUS = {
  // 前台「下单即扣库存、再去付款」产生的中间态。中文名后端会给（status_label），
  // 这里补的是颜色：漏掉这一项时 Tag 会退化成灰的，和「已取消/已退款」混在一起看不出轻重。
  pending_pay: { label: "待付款", color: "red" },
  pending_ship: { label: "待发货", color: "processing" },
  pending_receive: { label: "待收货", color: "orange" },
  completed: { label: "已完成", color: "success" },
  refunded: { label: "已退款", color: "default" },
  cancelled: { label: "已取消", color: "default" },
};

export const ROLE_LABEL = { admin: "管理员", user: "普通用户" };
