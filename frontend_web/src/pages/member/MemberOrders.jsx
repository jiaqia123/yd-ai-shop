import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { App as AntApp, Drawer, Empty, Pagination, Spin } from "antd";

import { OrderApi } from "../../api";
import { money, ORDER_TABS, statusOf } from "./order-status";

const PAGE_SIZE = 5;

export default function MemberOrders() {
  const { message, modal } = AntApp.useApp();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();

  // 状态页签放在 URL 里：从会员中心点「待收货」进来能直接落到对应页签，
  // 刷新也不会跳回「全部」
  const status = params.get("status") || "all";
  const page = Number(params.get("page") || 1);

  const [data, setData] = useState({ total: 0, items: [] });
  const [loading, setLoading] = useState(true);
  const [detail, setDetail] = useState(null);
  const [busy, setBusy] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await OrderApi.mine({ page, limit: PAGE_SIZE, status });
      setData(res || { total: 0, items: [] });
    } catch {
      setData({ total: 0, items: [] });
    } finally {
      setLoading(false);
    }
  }, [page, status]);

  useEffect(() => {
    load();
  }, [load]);

  function goto(nextStatus, nextPage = 1) {
    const q = {};
    if (nextStatus && nextStatus !== "all") q.status = nextStatus;
    if (nextPage > 1) q.page = String(nextPage);
    setParams(q);
  }

  async function openDetail(orderNo) {
    try {
      setDetail(await OrderApi.detail(orderNo));
    } catch {
      // 拦截器已提示
    }
  }

  async function cancel(order) {
    modal.confirm({
      title: "取消这笔订单？",
      content: `订单 ${order.order_no}，取消后库存会立即释放。`,
      okText: "取消订单",
      cancelText: "再想想",
      okButtonProps: { danger: true },
      onOk: async () => {
        setBusy(order.order_no);
        try {
          await OrderApi.cancel(order.order_no);
          message.success("订单已取消");
          await load();
        } finally {
          setBusy("");
        }
      },
    });
  }

  async function receive(order) {
    modal.confirm({
      title: "确认已经收到货了吗？",
      content: "确认后订单完成，无法再撤回。",
      okText: "确认收货",
      cancelText: "还没有",
      onOk: async () => {
        setBusy(order.order_no);
        try {
          await OrderApi.receive(order.order_no);
          message.success("已确认收货");
          await load();
        } finally {
          setBusy("");
        }
      },
    });
  }

  return (
    <>
      <div className="card">
        <div className="order-tabs">
          {ORDER_TABS.map((t) => (
            <button
              key={t.key}
              type="button"
              className={status === t.key ? "on" : ""}
              onClick={() => goto(t.key)}
            >
              {t.label}
            </button>
          ))}
        </div>

        {loading ? (
          <div className="page-loading">
            <Spin />
          </div>
        ) : data.items.length === 0 ? (
          <Empty description="这个分类下还没有订单" image={Empty.PRESENTED_IMAGE_SIMPLE}>
            <Link className="btn-solid" to="/home">
              去逛逛
            </Link>
          </Empty>
        ) : (
          <>
            {data.items.map((o) => {
              const st = statusOf(o.status);
              const preview = (o.item_names || []).join(" / ");
              return (
                <div className="order-card" key={o.id}>
                  <div className="order-card-head">
                    <span className="no">{o.order_no}</span>
                    <span>{o.created_at?.slice(0, 16).replace("T", " ")}</span>
                    <span className={`st${st.cls === "muted" ? " done" : ""}`}>{st.label}</span>
                  </div>
                  <div className="order-card-body">
                    <div className="order-summary">
                      <div className="name">
                        {preview}
                        {o.item_count > 2 ? ` 等 ${o.item_count} 种` : ""}
                      </div>
                      <div className="muted">
                        共 {o.total_quantity} 件 · 收货人 {o.receiver_name}
                      </div>
                    </div>
                    <div className="order-amount">
                      实付
                      <em className="price">¥{money(o.amount)}</em>
                    </div>
                    <div className="order-acts">
                      {o.status === "pending_pay" && (
                        <>
                          <button
                            type="button"
                            className="btn-solid"
                            disabled={busy === o.order_no}
                            onClick={() => navigate(`/pay/${o.order_no}`)}
                          >
                            去支付
                          </button>
                          <button
                            type="button"
                            className="btn-outline"
                            disabled={busy === o.order_no}
                            onClick={() => cancel(o)}
                          >
                            取消订单
                          </button>
                        </>
                      )}
                      {o.status === "pending_receive" && (
                        <button
                          type="button"
                          className="btn-solid"
                          disabled={busy === o.order_no}
                          onClick={() => receive(o)}
                        >
                          确认收货
                        </button>
                      )}
                      <button type="button" className="btn-outline" onClick={() => openDetail(o.order_no)}>
                        订单详情
                      </button>
                    </div>
                  </div>
                </div>
              );
            })}

            {data.total > PAGE_SIZE && (
              <div style={{ textAlign: "right" }}>
                <Pagination
                  current={page}
                  pageSize={PAGE_SIZE}
                  total={data.total}
                  showSizeChanger={false}
                  onChange={(p) => goto(status, p)}
                />
              </div>
            )}
          </>
        )}
      </div>

      {/* ===== 订单详情抽屉 ===== */}
      <Drawer
        open={Boolean(detail)}
        onClose={() => setDetail(null)}
        width={560}
        title={detail ? `订单 ${detail.order_no}` : ""}
      >
        {detail && <OrderDetailView order={detail} />}
      </Drawer>
    </>
  );
}

function OrderDetailView({ order }) {
  const st = statusOf(order.status);
  return (
    <>
      <dl className="drawer-meta">
        <dt>订单状态</dt>
        <dd>
          <span className={`badge ${st.cls}`}>{st.label}</span>
        </dd>
        <dt>下单时间</dt>
        <dd>{order.created_at?.slice(0, 19).replace("T", " ")}</dd>
        {order.paid_at && (
          <>
            <dt>付款时间</dt>
            <dd>
              {order.paid_at.slice(0, 19).replace("T", " ")}
              {order.payment_label ? `（${order.payment_label}）` : ""}
            </dd>
          </>
        )}
        <dt>收货人</dt>
        <dd>
          {order.receiver_name} · {order.address}
        </dd>
        {order.remark && (
          <>
            <dt>订单备注</dt>
            <dd>{order.remark}</dd>
          </>
        )}
      </dl>

      <table className="order-items">
        <thead>
          <tr>
            <th>商品</th>
            <th className="num">单价</th>
            <th className="num">数量</th>
            <th className="num">小计</th>
          </tr>
        </thead>
        <tbody>
          {(order.items || []).map((it) => (
            <tr key={it.id}>
              <td>
                {it.name}
                {it.spec && <div className="muted">{it.spec}</div>}
              </td>
              <td className="num">¥{money(it.unit_price)}</td>
              <td className="num">{it.quantity}</td>
              <td className="num">¥{money(it.subtotal)}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <div style={{ textAlign: "right", marginTop: 16 }}>
        合计 <em className="price" style={{ fontSize: 20 }}>¥{money(order.amount)}</em>
      </div>
    </>
  );
}
