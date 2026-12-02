import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { App as AntApp, Empty, Input, Spin } from "antd";

import { AddressApi, CartApi, OrderApi } from "../api";
import { useShop } from "../context/ShopContext";
import { track } from "../track";
import { money } from "./member/order-status";
import "./checkout.css";

export default function Checkout() {
  const { state } = useLocation();
  const navigate = useNavigate();
  const { message } = AntApp.useApp();
  const { refreshCartCount } = useShop();

  // 购物车页把勾选的行 id 通过路由 state 传过来；直接从地址栏进来就是"全部有效行"
  const cartIds = state?.cartIds || null;

  const [items, setItems] = useState([]);
  const [addresses, setAddresses] = useState([]);
  const [addressId, setAddressId] = useState(null);
  const [remark, setRemark] = useState("");
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      // 购物车和地址并发拉：结算页两块信息互不依赖
      const [cart, addrPage] = await Promise.all([
        CartApi.list(),
        AddressApi.list().catch(() => ({ items: [] })),
      ]);

      const all = (cart.items || []).filter((i) => i.is_valid);
      // 只展示要结算的那几行；没传 cartIds 就是全部有效行
      const picked = cartIds ? all.filter((i) => cartIds.includes(i.id)) : all;
      setItems(picked);

      const addrList = addrPage.items || [];
      setAddresses(addrList);
      const def = addrList.find((a) => a.is_default) || addrList[0];
      setAddressId(def ? def.id : null);
    } finally {
      setLoading(false);
    }
  }, [cartIds]);

  useEffect(() => {
    load();
  }, [load]);

  const totalQty = useMemo(
    () => items.reduce((s, i) => s + i.quantity, 0),
    [items]
  );
  const goodsAmount = useMemo(
    () => items.reduce((s, i) => s + Number(i.price) * i.quantity, 0),
    [items]
  );
  const freight = 0;

  async function submit() {
    if (!addressId) {
      message.warning("请先选择收货地址");
      return;
    }
    setSubmitting(true);
    try {
      const order = await OrderApi.checkout({
        address_id: addressId,
        // 只有从购物车勾选进来才限制行；否则交给后端"全部有效行"
        cart_ids: cartIds || undefined,
        remark: remark.trim() || undefined,
      });
      // 下单会删掉已结算的购物车行，顶栏角标要跟着变
      await refreshCartCount();
      // 下单埋点：接口成功返回才算下单（失败重试不会多记）
      track("order_create", {
        order_no: order.order_no,
        amount: Number((goodsAmount + freight).toFixed(2)),
      });
      message.success("下单成功，请完成支付");
      navigate(`/pay/${order.order_no}`, { replace: true });
    } catch {
      // 拦截器已提示（库存变了、地址被删了等）
    } finally {
      setSubmitting(false);
    }
  }

  if (loading) {
    return (
      <div className="wrap">
        <h1 className="page-title">确认订单</h1>
        <div className="page-loading">
          <Spin />
        </div>
      </div>
    );
  }

  if (!items.length) {
    return (
      <div className="wrap">
        <h1 className="page-title">确认订单</h1>
        <div className="cart-empty">
          <Empty description="没有要结算的商品，回购物车看看" />
          <Link to="/cart" className="btn-solid">
            回购物车
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="wrap">
      <h1 className="page-title">确认订单</h1>

      <div className="checkout">
        {/* ============ 左：地址 + 商品 + 备注 ============ */}
        <div>
          <div className="card">
            <h3 className="card-title">
              收货地址
              <Link className="more" to="/member/address">
                管理地址 &gt;
              </Link>
            </h3>

            {addresses.length === 0 ? (
              <div className="ck-addr-empty">
                还没有收货地址，
                <Link to="/member/address" style={{ color: "var(--brand)" }}>
                  去新增一个
                </Link>
                才能下单
              </div>
            ) : (
              <div className="ck-addr-list">
                {addresses.map((a) => (
                  <div
                    key={a.id}
                    className={`ck-addr${addressId === a.id ? " on" : ""}`}
                    onClick={() => setAddressId(a.id)}
                    role="button"
                    tabIndex={0}
                    onKeyDown={(e) => e.key === "Enter" && setAddressId(a.id)}
                  >
                    <span className="dot" />
                    <div className="ck-addr-main">
                      <div>
                        <b>{a.receiver}</b>
                        {a.phone}
                        {a.is_default && (
                          <span className="badge brand" style={{ marginLeft: 8 }}>
                            默认
                          </span>
                        )}
                      </div>
                      <div>{a.full_address}</div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="card">
            <h3 className="card-title">商品清单</h3>
            <table className="ck-items">
              <thead>
                <tr>
                  <th>商品</th>
                  <th className="num">单价</th>
                  <th className="num">数量</th>
                  <th className="num">小计</th>
                </tr>
              </thead>
              <tbody>
                {items.map((i) => (
                  <tr key={i.id}>
                    <td>
                      <div className="goods-cell">
                        {i.cover_url ? (
                          <img src={i.cover_url} alt={i.goods_name} />
                        ) : (
                          <span className="ph">无图</span>
                        )}
                        <div>
                          <Link to={`/goods/${i.goods_id}`}>{i.goods_name}</Link>
                          <div className="spec">{i.spec_text}</div>
                        </div>
                      </div>
                    </td>
                    <td className="num">¥{money(i.price)}</td>
                    <td className="num">×{i.quantity}</td>
                    <td className="num price">¥{money(Number(i.price) * i.quantity)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="card">
            <h3 className="card-title">订单备注</h3>
            <Input.TextArea
              value={remark}
              rows={2}
              maxLength={200}
              showCount
              placeholder="选填，比如「放门口快递柜」「工作日白天送」"
              onChange={(e) => setRemark(e.target.value)}
            />
          </div>
        </div>

        {/* ============ 右：金额与提交 ============ */}
        <div className="ck-side">
          <h3>结算信息</h3>
          <div className="ck-line">
            <span>商品件数</span>
            <span>{totalQty} 件</span>
          </div>
          <div className="ck-line">
            <span>商品金额</span>
            <span>¥{money(goodsAmount)}</span>
          </div>
          <div className="ck-line">
            <span>运费</span>
            <span>{freight === 0 ? "包邮" : `¥${money(freight)}`}</span>
          </div>
          <div className="ck-line total">
            <span>应付总额</span>
            <em>¥{money(goodsAmount + freight)}</em>
          </div>

          <button
            type="button"
            className="ck-submit"
            disabled={submitting || !addressId}
            onClick={submit}
          >
            {submitting ? "提交中…" : "提交订单"}
          </button>

          <div className="ck-hint">
            提交后进入「待付款」，30 分钟内未支付可在「我的订单」里取消。
            下单即锁定库存，取消后库存自动释放。
          </div>
        </div>
      </div>
    </div>
  );
}
