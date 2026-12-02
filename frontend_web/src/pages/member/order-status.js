/* 订单状态的中文与配色只在这里写一份
 * 后端 /admin/orders/options 也有一份 STATUS_LABEL，那是给运营后台用的；
 * 前台的展示口径（徽标颜色、排序）本来就和后台不同，没必要强行共用。 */
export const ORDER_STATUS = {
  pending_pay: { label: "待付款", cls: "brand" },
  pending_ship: { label: "待发货", cls: "warn" },
  pending_receive: { label: "待收货", cls: "brand" },
  completed: { label: "已完成", cls: "muted" },
  refunded: { label: "已退款", cls: "muted" },
  cancelled: { label: "已取消", cls: "muted" },
};

export function statusOf(status) {
  return ORDER_STATUS[status] || { label: status, cls: "" };
}

/** 「我的订单」页签顺序：待付款排最前，因为那是唯一需要用户现在动手的 */
export const ORDER_TABS = [
  { key: "all", label: "全部" },
  { key: "pending_pay", label: "待付款" },
  { key: "pending_ship", label: "待发货" },
  { key: "pending_receive", label: "待收货" },
  { key: "completed", label: "已完成" },
  { key: "cancelled", label: "已取消" },
];

/** 金额统一两位小数，避免 0.1+0.2 那种小数尾巴露出来 */
export function money(value) {
  return Number(value || 0).toFixed(2);
}
