import { useMemo, useState } from "react";
import { Link } from "react-router-dom";

const money = (n) => Number(n || 0).toFixed(2);
const policy = /退货|退款|运费|保修|包邮|退换|售后/;

export function Recommendations({ data, onAction, busy }) {
  return <div className="guide-recommendations">{data.items.map((g) => <button className="guide-product" key={g.goods_id} disabled={busy}
    onClick={() => onAction({ type: "select_goods", goods_id: g.goods_id, batch_id: data.batch_id })}>
    <span className="guide-number">{g.index}</span>
    {g.cover_url && <img src={g.cover_url} alt={g.name} />}
    <span className="guide-product-info"><b>{g.name}</b><em>¥{money(g.matched_min_price)}{g.matched_min_price !== g.matched_max_price ? " 起" : ""}</em>
      <small>{g.description && !policy.test(g.description) ? g.description.slice(0, 70) : "符合本次筛选条件，可查看详细规格。"}</small></span>
    <span className="guide-product-arrow">›</span>
  </button>)}</div>;
}

export function GoodsSelection({ goods, onAction, busy }) {
  const [selected, setSelected] = useState({});
  const [qty, setQty] = useState(1);
  const skus = goods.skus || [];
  const dims = useMemo(() => {
    const map = new Map();
    skus.forEach((s) => Object.entries(s.specs || {}).forEach(([k, v]) => { if (!map.has(k)) map.set(k, new Set()); map.get(k).add(v); }));
    return [...map].map(([key, values]) => ({ key, values: [...values] }));
  }, [skus]);
  const sku = dims.length ? skus.find((s) => dims.every(({ key }) => selected[key] && s.specs?.[key] === selected[key])) : skus.length === 1 ? skus[0] : null;
  const act = (type) => onAction({ type, goods_id: goods.id, sku_id: sku.id, quantity: qty });
  return <section className="guide-goods-card">
    <div className="guide-goods-header">{goods.cover_url && <img src={goods.cover_url} alt={goods.name} />}<div><b>{goods.name}</b>
      <p>{goods.description && !policy.test(goods.description) ? goods.description.slice(0, 120) : "请选择适合你的规格。"}</p>
      <strong className="guide-price">¥{money(sku ? sku.price : goods.min_price)}{sku ? "" : " 起"}</strong></div></div>
    {dims.map(({ key, values }) => <div className="guide-spec" key={key}><span>{key}</span><div>{values.map((value) => <button key={value}
      className={selected[key] === value ? "active" : ""} disabled={busy} onClick={() => { setSelected((p) => ({ ...p, [key]: value })); setQty(1); }}>{value}</button>)}</div></div>)}
    <div className="guide-spec"><span>数量</span><input aria-label="商品数量" type="number" min="1" max={Math.min(999, sku?.stock || 1)} value={qty}
      onChange={(e) => setQty(Math.max(1, Math.min(999, sku?.stock || 1, Number(e.target.value) || 1)))} />
      <small>{sku ? `库存 ${sku.stock}` : "请先选好规格"}</small></div>
    <div className="guide-goods-actions"><button disabled={busy || !sku || !sku.stock} onClick={() => act("add_to_cart")}>加入购物车</button>
      <button className="guide-primary" disabled={busy || !sku || !sku.stock} onClick={() => act("buy_now")}>立即购买</button></div>
  </section>;
}

export function CheckoutCard({ preview, onAddress, onConfirm, busy, now }) {
  const active = preview.status === "prepared" && Date.parse(preview.expires_at) > now;
  const address = preview.selected_address;
  return <section className="guide-checkout">
    <span className="guide-status">{preview.status === "confirmed" ? "已转入支付流程" : active ? "待你确认" : "请重新准备结算"}</span>
    {preview.items.map((x) => <div className="guide-checkout-line" key={x.sku_id}><b>{x.name}</b><small>{x.spec || "默认规格"} × {x.quantity}</small><span>¥{x.subtotal}</span></div>)}
    <label className="guide-address-label">收货地址<select value={preview.address_id} disabled={busy || !active} onChange={(e) => onAddress(Number(e.target.value))}>
      {preview.address_options.map((a, i) => <option key={a.id} value={a.id}>{i + 1}. {a.region_text} {a.tag || ""} · {a.receiver}</option>)}
    </select></label>
    <p className="guide-address">{address.receiver} · {address.phone}<br />{address.full_address}</p>
    <Link className="guide-text-link" to="/member/address">管理收货地址</Link>
    <div className="guide-checkout-total"><span>应付金额</span><strong>¥{preview.amount}</strong></div>
    <button className="guide-primary guide-confirm" disabled={busy || !active} onClick={onConfirm}>确认下单并支付</button>
    <small className="guide-hint">确认后进入支付页面，由你完成付款。</small>
  </section>;
}
