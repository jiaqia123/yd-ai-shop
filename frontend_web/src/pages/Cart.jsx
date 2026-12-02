import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { App as AntApp, Checkbox, Empty, Spin } from "antd";
import { MinusOutlined, PlusOutlined } from "@ant-design/icons";

import { CartApi } from "../api";
import { useAuth } from "../auth/AuthContext";
import { useShop } from "../context/ShopContext";
import { track } from "../track";
import "./cart.css";

export default function Cart() {
  const { user } = useAuth();
  const { applyCount, refreshCartCount } = useShop();
  const { message, modal } = AntApp.useApp();
  const navigate = useNavigate();

  const [data, setData] = useState({ items: [], total_quantity: 0, total_amount: 0 });
  const [loading, setLoading] = useState(true);
  /** 勾选状态只存在于前端 —— 数据库里购物车表没有"勾选"字段，
      勾选是"这次打算买哪些"的临时意图，没必要落库（也免得下次进来还残留上次的选择） */
  const [checked, setChecked] = useState([]);
  const [busyId, setBusyId] = useState(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await CartApi.list();
      setData(res || { items: [], total_quantity: 0, total_amount: 0 });
      // 默认全勾有效行；已勾选但已失效的要剔掉
      setChecked((prev) => {
        const validIds = (res.items || []).filter((i) => i.is_valid).map((i) => i.id);
        const kept = prev.filter((id) => validIds.includes(id));
        return kept.length ? kept : validIds;
      });
    } catch {
      setData({ items: [], total_quantity: 0, total_amount: 0 });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!user) {
      setLoading(false);
      return;
    }
    load();
  }, [user, load]);

  /* ---------- 勾选 ---------- */
  const validItems = useMemo(() => data.items.filter((i) => i.is_valid), [data.items]);
  const allChecked = validItems.length > 0 && checked.length === validItems.length;
  const someChecked = checked.length > 0 && checked.length < validItems.length;

  const toggleAll = (on) => setChecked(on ? validItems.map((i) => i.id) : []);
  const toggleOne = (id, on) =>
    setChecked((prev) => (on ? [...new Set([...prev, id])] : prev.filter((x) => x !== id)));

  /* ---------- 合计（只算勾选且有效的） ---------- */
  const picked = data.items.filter((i) => checked.includes(i.id) && i.is_valid);
  const pickedQty = picked.reduce((s, i) => s + i.quantity, 0);
  const pickedAmount = picked.reduce((s, i) => s + Number(i.price) * i.quantity, 0);

  /* ---------- 改数量 ---------- */
  async function changeQty(item, next) {
    const max = Math.max(1, item.stock);
    const qty = Math.min(max, Math.max(1, next));
    if (qty === item.quantity) return;

    setBusyId(item.id);
    try {
      const res = await CartApi.update(item.id, qty);
      applyCount(res.count);
      // 就地更新这一行，不整页重拉：行数多的时候整页刷新会闪
      setData((prev) => ({
        ...prev,
        items: prev.items.map((i) => (i.id === item.id ? res.item : i)),
      }));
    } catch {
      // 拦截器已提示（多半是库存不够）
    } finally {
      setBusyId(null);
    }
  }

  /* ---------- 删除 ---------- */
  function removeItem(item) {
    modal.confirm({
      title: "把这个商品移出购物车？",
      content: `${item.goods_name}（${item.spec_text}）`,
      okText: "移出",
      cancelText: "再想想",
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          const res = await CartApi.remove(item.id);
          applyCount(res.count);
          setChecked((prev) => prev.filter((x) => x !== item.id));
          await load();
          message.success("已移出购物车");
        } catch {
          await refreshCartCount();
        }
      },
    });
  }

  /* ---------- 结算 ---------- */
  function checkout() {
    if (!picked.length) {
      message.warning("先勾选要结算的商品");
      return;
    }
    // 进入结算埋点：漏斗第 2.5 级，能区分"加购了没结算"和"结算了没下单"
    track("checkout_start", {
      items: picked.length,
      amount: Number(pickedAmount.toFixed(2)),
    });
    // 勾选结果通过 state 带过去，结算页不需要再问一次"要买哪些"
    navigate("/checkout", { state: { cartIds: picked.map((i) => i.id) } });
  }

  /* ===== 未登录 ===== */
  if (!user) {
    return (
      <div className="wrap">
        <h1 className="page-title">购物车</h1>
        <div className="cart-empty">
          <Empty description="登录后才能看到购物车" />
          <button type="button" className="btn-solid" onClick={() => navigate("/login")}>
            去登录
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="wrap">
      <h1 className="page-title">购物车</h1>

      {loading ? (
        <div className="page-loading">
          <Spin />
        </div>
      ) : data.items.length === 0 ? (
        <div className="cart-empty">
          <Empty description="购物车还是空的" />
          <Link to="/home" className="btn-solid">
            去逛逛
          </Link>
        </div>
      ) : (
        <>
          {data.invalid_count > 0 && (
            <div className="cart-alert">
              有 {data.invalid_count} 件商品已失效（下架 / 售罄 / 库存不足），不计入合计。
            </div>
          )}

          <div className="cart-table">
            <div className="cart-head">
              <span className="c-check">
                <Checkbox
                  checked={allChecked}
                  indeterminate={someChecked}
                  onChange={(e) => toggleAll(e.target.checked)}
                />
                全选
              </span>
              <span className="c-goods">商品信息</span>
              <span className="c-price">单价</span>
              <span className="c-qty">数量</span>
              <span className="c-act">操作</span>
            </div>

            {data.items.map((item) => (
              <div className={`cart-row${item.is_valid ? "" : " invalid"}`} key={item.id}>
                <span className="c-check">
                  <Checkbox
                    checked={checked.includes(item.id)}
                    disabled={!item.is_valid}
                    onChange={(e) => toggleOne(item.id, e.target.checked)}
                  />
                </span>

                <span className="c-goods">
                  <Link to={`/goods/${item.goods_id}`} className="cart-thumb">
                    {item.cover_url ? (
                      <img src={item.cover_url} alt={item.goods_name} />
                    ) : (
                      <span className="thumb-empty">无图</span>
                    )}
                  </Link>
                  <span className="cart-text">
                    <Link to={`/goods/${item.goods_id}`} className="cart-name">
                      {item.goods_name}
                    </Link>
                    <span className="cart-spec">{item.spec_text}</span>
                    {item.is_valid ? (
                      item.stock <= 5 && <span className="cart-warn">仅剩 {item.stock} 件</span>
                    ) : (
                      <span className="cart-invalid">{item.invalid_reason}</span>
                    )}
                  </span>
                </span>

                <span className="c-price price">
                  <span className="yen">¥</span>
                  {Number(item.price).toFixed(2)}
                </span>

                <span className="c-qty">
                  <span className="qty-box">
                    <button
                      type="button"
                      disabled={!item.is_valid || busyId === item.id || item.quantity <= 1}
                      onClick={() => changeQty(item, item.quantity - 1)}
                    >
                      <MinusOutlined />
                    </button>
                    <input
                      value={item.quantity}
                      disabled={!item.is_valid || busyId === item.id}
                      inputMode="numeric"
                      onChange={(e) => {
                        const n = Number(String(e.target.value).replace(/\D/g, "")) || 1;
                        setData((prev) => ({
                          ...prev,
                          items: prev.items.map((i) =>
                            i.id === item.id ? { ...i, quantity: n } : i
                          ),
                        }));
                      }}
                      onBlur={(e) => changeQty(item, Number(e.target.value) || 1)}
                    />
                    <button
                      type="button"
                      disabled={
                        !item.is_valid || busyId === item.id || item.quantity >= item.stock
                      }
                      onClick={() => changeQty(item, item.quantity + 1)}
                    >
                      <PlusOutlined />
                    </button>
                  </span>
                </span>

                <span className="c-act">
                  <button type="button" className="cart-del" onClick={() => removeItem(item)}>
                    删除
                  </button>
                </span>
              </div>
            ))}
          </div>

          {/* ===== 结算条 ===== */}
          <div className="cart-bar">
            <span className="c-check">
              <Checkbox
                checked={allChecked}
                indeterminate={someChecked}
                onChange={(e) => toggleAll(e.target.checked)}
              >
                全选
              </Checkbox>
            </span>
            <span className="bar-sum">
              已选 <b>{picked.length}</b> 种，共 <b>{pickedQty}</b> 件，合计
              <em className="price bar-amount">
                <span className="yen">¥</span>
                {pickedAmount.toFixed(2)}
              </em>
            </span>
            <button type="button" className="btn-checkout" onClick={checkout}>
              下单结算
            </button>
          </div>
        </>
      )}
    </div>
  );
}
