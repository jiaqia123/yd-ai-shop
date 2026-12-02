import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { App as AntApp, InputNumber, Modal, Spin } from "antd";
import { CheckCircleFilled } from "@ant-design/icons";

import { MemberApi, OrderApi } from "../api";
import { useAuth } from "../auth/AuthContext";
import { track } from "../track";
import { money } from "./member/order-status";
import "./checkout.css";

const QUICK = [100, 500, 1000, 5000];

export default function Pay() {
  const { orderNo } = useParams();
  const navigate = useNavigate();
  const { patchUser } = useAuth();
  const { message } = AntApp.useApp();

  const [order, setOrder] = useState(null);
  const [balance, setBalance] = useState(0);
  const [loading, setLoading] = useState(true);
  const [paying, setPaying] = useState(false);
  const [done, setDone] = useState(false);

  const [topUpOpen, setTopUpOpen] = useState(false);
  const [topUpAmount, setTopUpAmount] = useState(500);
  const [topping, setTopping] = useState(false);

  // 支付方式：balance=余额 / alipay=支付宝（沙箱学习版）
  const [method, setMethod] = useState("balance");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      // 订单和余额一起拉：判断"够不够付"需要两个数
      const [o, s] = await Promise.all([OrderApi.detail(orderNo), MemberApi.summary()]);
      setOrder(o);
      setBalance(Number(s.balance || 0));
      // 汇总接口给的是权威余额，顺手校准一下本地那份（可能在别处充过/花过）
      patchUser({ balance: s.balance });
    } catch {
      setOrder(null);
    } finally {
      setLoading(false);
    }
  }, [orderNo, patchUser]);

  useEffect(() => {
    load();
  }, [load]);

  const amount = Number(order?.amount || 0);
  const enough = balance >= amount;

  async function pay() {
    setPaying(true);
    try {
      if (method === "alipay") {
        // 支付宝：后端返回「跳到哪去付」的收银台链接，不是「付完没有」。
        // 付没付成功等支付宝把浏览器跳回 return_url，后端验签 + 查单后改订单状态。
        const res = await OrderApi.pay(orderNo, "alipay");
        if (res.pay_url) {
          window.location.href = res.pay_url;
          return;
        }
        message.info(res.message || "支付宝支付暂未开通");
        return;
      }

      // 余额支付
      const res = await OrderApi.pay(orderNo, "balance");
      setBalance(Number(res.balance_after ?? balance));
      patchUser({ balance: res.balance_after });
      setOrder(res);
      setDone(true);
      // 支付埋点只记余额支付；支付宝走跳转，付款结果由回跳后的页面状态体现，
      // 在这里记会是"跳走了"而不是"付成了"，口径就脏了
      track("pay_success", { order_no: orderNo, method: "balance" });
      message.success("支付成功");
    } catch {
      // 拦截器已提示（余额不足会说明还差多少 / 支付宝暂未开通）
    } finally {
      setPaying(false);
    }
  }

  async function topUp() {
    if (!topUpAmount || topUpAmount <= 0) return message.warning("请输入正确的金额");
    setTopping(true);
    try {
      const res = await MemberApi.recharge(topUpAmount);
      setBalance(Number(res.balance));
      patchUser({ balance: res.balance });
      setTopUpOpen(false);
      message.success(`充值成功，当前余额 ¥${money(res.balance)}`);
    } finally {
      setTopping(false);
    }
  }

  if (loading) {
    return (
      <div className="wrap">
        <div className="page-loading">
          <Spin />
        </div>
      </div>
    );
  }

  if (!order) {
    return (
      <div className="wrap">
        <div className="pay-box">
          <div className="pay-status">
            <h2>订单不存在</h2>
            <p>订单号 {orderNo} 查不到，可能已被删除或不属于你</p>
            <div className="pay-actions">
              <Link className="btn-solid" to="/member/orders">
                我的订单
              </Link>
            </div>
          </div>
        </div>
      </div>
    );
  }

  /* ---- 已付款 / 已完成：不再显示支付按钮 ---- */
  const paid = done || order.status !== "pending_pay";

  return (
    <div className="wrap">
      <h1 className="page-title">订单支付</h1>

      <div className="pay-box">
        {paid ? (
          <div className="pay-status">
            <div className="icon">
              <CheckCircleFilled />
            </div>
            <h2>{done ? "支付成功" : "这笔订单已经处理过了"}</h2>
            <p>
              订单 {order.order_no} · 实付 ¥{money(order.amount)}
              {order.paid_at ? ` · 付款时间 ${order.paid_at.slice(0, 19).replace("T", " ")}` : ""}
            </p>
            <div className="pay-actions">
              <Link className="btn-solid" to="/member/orders">
                查看我的订单
              </Link>
              <Link className="btn-outline" to="/home">
                继续购物
              </Link>
            </div>
          </div>
        ) : (
          <>
            <div className="pay-head">
              <div>
                <div style={{ fontSize: 15, fontWeight: 600 }}>待付款</div>
                <div className="muted" style={{ fontSize: 12, marginTop: 4 }}>
                  订单号 {order.order_no}
                </div>
              </div>
              <div className="amt">
                应付金额
                <em>¥{money(order.amount)}</em>
              </div>
            </div>

            <div className="pay-method">
              <h3>支付方式</h3>

              <div
                className={`pay-option ${method === "balance" ? "on" : ""}`}
                onClick={() => setMethod("balance")}
              >
                <span className="pay-ico">¥</span>
                <div className="info">
                  <b>账户余额</b>
                  <div className="muted" style={{ fontSize: 12 }}>
                    可用余额 ¥{money(balance)}
                    {!enough && (
                      <span style={{ color: "var(--brand)", marginLeft: 8 }}>
                        还差 ¥{money(amount - balance)}
                      </span>
                    )}
                  </div>
                </div>
                {method === "balance" && (
                  <button
                    type="button"
                    className="btn-outline"
                    style={{ marginLeft: "auto" }}
                    onClick={(e) => {
                      e.stopPropagation();
                      setTopUpOpen(true);
                    }}
                  >
                    充值
                  </button>
                )}
              </div>

              <div
                className={`pay-option ${method === "alipay" ? "on" : ""}`}
                style={{ marginTop: 10 }}
                onClick={() => setMethod("alipay")}
              >
                <span className="pay-ico pay-ico-alipay">支</span>
                <div className="info">
                  <b>支付宝</b>
                  <div className="muted" style={{ fontSize: 12 }}>
                    跳转支付宝沙箱收银台支付
                  </div>
                </div>
              </div>

              <button
                type="button"
                className="ck-submit"
                disabled={paying || (method === "balance" && !enough)}
                onClick={pay}
              >
                {paying
                  ? "支付中…"
                  : method === "balance"
                    ? enough
                      ? `余额支付 ¥${money(amount)}`
                      : "余额不足，请先充值"
                    : `支付宝支付 ¥${money(amount)}`}
              </button>

              <div className="ck-hint">
                支付成功后订单进入「待发货」，可在「我的订单」里查看物流状态。
                余额充值不接真实支付渠道，确认后立即到账；支付宝走沙箱环境，付款为虚拟资金。
              </div>
            </div>
          </>
        )}
      </div>

      <Modal
        open={topUpOpen}
        title="余额充值"
        okText="确认充值"
        cancelText="取消"
        confirmLoading={topping}
        onOk={topUp}
        onCancel={() => setTopUpOpen(false)}
      >
        <div style={{ display: "flex", gap: 8, marginBottom: 12, flexWrap: "wrap" }}>
          {QUICK.map((v) => (
            <button
              key={v}
              type="button"
              className="btn-outline"
              style={{ height: 32, padding: "0 16px", fontSize: 13 }}
              onClick={() => setTopUpAmount(v)}
            >
              ¥{v}
            </button>
          ))}
        </div>
        <InputNumber
          min={0.01}
          max={50000}
          precision={2}
          value={topUpAmount}
          onChange={(v) => setTopUpAmount(v ?? 0)}
          addonBefore="¥"
          style={{ width: "100%" }}
        />
      </Modal>
    </div>
  );
}
