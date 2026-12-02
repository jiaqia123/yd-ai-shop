import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { App as AntApp, Empty, InputNumber, Modal, Spin } from "antd";

import { MemberApi, OrderApi } from "../../api";
import { useAuth } from "../../auth/AuthContext";
import { money, statusOf } from "./order-status";

const QUICK_AMOUNTS = [100, 500, 1000, 5000];

export default function MemberHome() {
  const { user, patchUser } = useAuth();
  const { message } = AntApp.useApp();
  const navigate = useNavigate();

  const [summary, setSummary] = useState(null);
  const [recent, setRecent] = useState([]);
  const [loading, setLoading] = useState(true);

  const [rechargeOpen, setRechargeOpen] = useState(false);
  const [rechargeAmount, setRechargeAmount] = useState(500);
  const [recharging, setRecharging] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      // 两个请求并发：汇总和最近订单互不依赖
      const [s, page] = await Promise.all([
        MemberApi.summary(),
        OrderApi.mine({ page: 1, limit: 3 }).catch(() => ({ items: [] })),
      ]);
      setSummary(s);
      setRecent(page.items || []);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  async function submitRecharge() {
    const amount = Number(rechargeAmount);
    if (!amount || amount <= 0) {
      message.warning("请输入大于 0 的金额");
      return;
    }
    setRecharging(true);
    try {
      const res = await MemberApi.recharge(amount);
      message.success(`充值成功，当前余额 ¥${money(res.balance)}`);
      // 本地把余额同步给顶栏/其他页面，不用重新登录
      patchUser({ balance: res.balance });
      setRechargeOpen(false);
      await load();
    } catch {
      // 拦截器已提示
    } finally {
      setRecharging(false);
    }
  }

  if (loading && !summary) {
    return (
      <div className="page-loading">
        <Spin />
      </div>
    );
  }

  const counts = summary?.order_counts || {};

  return (
    <>
      {/* ===== 四个数字 ===== */}
      <div className="stat-row">
        <div className="stat">
          <span className="k">账户余额</span>
          <span className="v brand">
            ¥{money(summary?.balance)}
            <small>
              <button
                type="button"
                className="link-btn"
                onClick={() => setRechargeOpen(true)}
              >
                充值
              </button>
            </small>
          </span>
        </div>
        <div className="stat">
          <span className="k">待付款</span>
          <span className="v">{counts.pending_pay || 0}</span>
        </div>
        <div className="stat">
          <span className="k">待收货</span>
          <span className="v">{counts.pending_receive || 0}</span>
        </div>
        <div className="stat">
          <span className="k">我的收藏</span>
          <span className="v">{summary?.favorite_count || 0}</span>
        </div>
      </div>

      {/* ===== 待处理订单 ===== */}
      <div className="card" style={{ marginTop: 14 }}>
        <h3 className="card-title">
          我的订单
          <Link className="more" to="/member/orders">
            全部订单 &gt;
          </Link>
        </h3>
        <div className="todo-grid">
          {[
            ["pending_pay", "待付款"],
            ["pending_ship", "待发货"],
            ["pending_receive", "待收货"],
            ["completed", "已完成"],
          ].map(([key, label]) => (
            <Link className="todo-cell" key={key} to={`/member/orders?status=${key}`}>
              <b>{counts[key] || 0}</b>
              <span>{label}</span>
            </Link>
          ))}
        </div>
      </div>

      {/* ===== 最近订单 ===== */}
      <div className="card">
        <h3 className="card-title">
          最近订单
          <Link className="more" to="/member/orders">
            查看更多 &gt;
          </Link>
        </h3>
        {recent.length === 0 ? (
          <Empty description="还没有订单，去挑点好东西" image={Empty.PRESENTED_IMAGE_SIMPLE}>
            <Link className="btn-solid" to="/home">
              去逛逛
            </Link>
          </Empty>
        ) : (
          recent.map((o) => {
            const st = statusOf(o.status);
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
                      {o.item_count} 种商品，共 {o.total_quantity} 件
                    </div>
                    <div className="muted">收货人 {o.receiver_name}</div>
                  </div>
                  <div className="order-amount">
                    实付
                    <em className="price">¥{money(o.amount)}</em>
                  </div>
                  <div className="order-acts">
                    {o.status === "pending_pay" ? (
                      <button
                        type="button"
                        className="btn-solid"
                        onClick={() => navigate(`/pay/${o.order_no}`)}
                      >
                        去支付
                      </button>
                    ) : (
                      <Link className="btn-outline" to="/member/orders">
                        查看
                      </Link>
                    )}
                  </div>
                </div>
              </div>
            );
          })
        )}
      </div>

      {/* ===== 其它入口 ===== */}
      <div className="card">
        <h3 className="card-title">快捷入口</h3>
        <div className="todo-grid">
          <Link className="todo-cell" to="/member/address">
            <b>{summary?.address_count || 0}</b>
            <span>收货地址</span>
          </Link>
          <Link className="todo-cell" to="/cart">
            <b>{summary?.cart_count || 0}</b>
            <span>购物车</span>
          </Link>
          <Link className="todo-cell" to="/member/favorites">
            <b>{summary?.favorite_count || 0}</b>
            <span>我的收藏</span>
          </Link>
          <Link className="todo-cell" to="/member/profile">
            <b>{user?.username?.slice(0, 4)}</b>
            <span>账户安全</span>
          </Link>
        </div>
      </div>

      {/* ===== 充值弹窗 ===== */}
      <Modal
        open={rechargeOpen}
        title="余额充值"
        okText="确认充值"
        cancelText="取消"
        confirmLoading={recharging}
        onOk={submitRecharge}
        onCancel={() => setRechargeOpen(false)}
      >
        <p className="muted" style={{ marginTop: 0 }}>
          演示环境：不接真实支付渠道，确认后余额立即到账。
        </p>
        <div style={{ display: "flex", gap: 8, marginBottom: 12, flexWrap: "wrap" }}>
          {QUICK_AMOUNTS.map((v) => (
            <button
              key={v}
              type="button"
              className={`btn-outline${rechargeAmount === v ? " on" : ""}`}
              style={{ height: 32, padding: "0 16px", fontSize: 13 }}
              onClick={() => setRechargeAmount(v)}
            >
              ¥{v}
            </button>
          ))}
        </div>
        <InputNumber
          min={0.01}
          max={50000}
          precision={2}
          value={rechargeAmount}
          onChange={(v) => setRechargeAmount(v ?? 0)}
          addonBefore="¥"
          style={{ width: "100%" }}
        />
      </Modal>
    </>
  );
}
