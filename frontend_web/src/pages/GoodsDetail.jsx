import { useEffect, useMemo, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { App as AntApp, Empty, Spin } from "antd";
import { MinusOutlined, PlusOutlined } from "@ant-design/icons";

import { CartApi, FavoriteApi, ShopApi } from "../api";
import { useAuth } from "../auth/AuthContext";
import { useShop } from "../context/ShopContext";
import { track } from "../track";
import "./goods-detail.css";

/**
 * 从 SKU 表里反推出「有哪些规格维度、每个维度有哪些可选值」。
 *
 * 为什么不直接用分类的 filter_attrs：
 *   filter_attrs 是"这个分类允许有哪些维度"，但某件商品可能只做了其中一部分组合。
 *   详情页要的是"这件商品实际在卖的规格"，所以从 sku.spec_key 反推更准。
 *
 * 维度顺序也从 spec_key 拿 —— JSONB 的 specs 不保证 key 顺序（PostgreSQL 按 key 长度存），
 * 直接 Object.keys 会出现「M / 白色」和「白色 / M」两种展示顺序。
 */
function buildDims(skus) {
  const order = [];
  const values = new Map();

  skus.forEach((sku) => {
    const pairs = String(sku.spec_key || "")
      .split("|")
      .filter((p) => p.includes("="))
      .map((p) => {
        const i = p.indexOf("=");
        return [p.slice(0, i), p.slice(i + 1)];
      });
    pairs.forEach(([name, value]) => {
      if (!order.includes(name)) {
        order.push(name);
        values.set(name, new Set());
      }
      values.get(name).add(value);
    });
  });

  return order.map((name) => ({ name, options: [...values.get(name)] }));
}

export default function GoodsDetail() {
  const { id } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const { user } = useAuth();
  const { applyCount } = useShop();
  const { message } = AntApp.useApp();

  const [goods, setGoods] = useState(null);
  const [loading, setLoading] = useState(true);
  const [selected, setSelected] = useState({});
  const [qty, setQty] = useState(1);
  const [busy, setBusy] = useState(false);
  /** 收藏状态：只有登录了才去查，未登录一律显示"未收藏" */
  const [fav, setFav] = useState(false);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setSelected({});
    setQty(1);
    ShopApi.goodsDetail(id)
      .then((data) => {
        if (!alive) return;
        setGoods(data);
        // 默认选中第一个有货的 SKU，没有有货的就选第一个
        const skus = data.skus || [];
        const first = skus.find((s) => s.stock > 0) || skus[0];
        if (first?.specs) setSelected({ ...first.specs });
      })
      .catch(() => alive && setGoods(null))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [id]);

  const skus = goods?.skus || [];
  const dims = useMemo(() => buildDims(skus), [skus]);
  const hasSpec = dims.length > 0;

  /** 当前选中的 SKU：所有维度都要对上 */
  const sku = useMemo(() => {
    if (!hasSpec) return skus[0] || null;
    if (dims.some((d) => !selected[d.name])) return null;
    return (
      skus.find((s) => dims.every((d) => (s.specs || {})[d.name] === selected[d.name])) || null
    );
  }, [skus, dims, selected, hasSpec]);

  /**
   * 某个值能不能点：把它代入当前选择，看还有没有 SKU 能匹配。
   * 比如 M 只有白色，选中"黑色"时 M 就该灰掉。
   */
  function valueEnabled(name, value) {
    const probe = { ...selected, [name]: value };
    return skus.some((s) =>
      dims.every((d) => !probe[d.name] || (s.specs || {})[d.name] === probe[d.name])
    );
  }

  const stock = sku ? Number(sku.stock) : 0;
  const soldOut = hasSpec ? !sku || stock <= 0 : goods?.is_sold_out;

  function step(delta) {
    const max = Math.max(1, stock);
    setQty((q) => Math.min(max, Math.max(1, q + delta)));
  }

  function onQtyInput(e) {
    const n = Number(String(e.target.value).replace(/\D/g, ""));
    if (!n) {
      setQty(1);
      return;
    }
    setQty(Math.min(Math.max(1, stock || 1), n));
  }

  // 商品加载好之后再问"我收藏过没有"：goods 还没有时问也没意义
  useEffect(() => {
    if (!user || !goods?.id) {
      setFav(false);
      return;
    }
    let alive = true;
    FavoriteApi.check(goods.id)
      .then((res) => alive && setFav(Boolean(res.is_favorited)))
      .catch(() => alive && setFav(false));
    return () => {
      alive = false;
    };
  }, [user, goods?.id]);

  // 浏览商品埋点：详情数据真的拿到了才算"看过"（404/下架不算）
  useEffect(() => {
    if (goods?.id) track("goods_view", {}, goods.id);
  }, [goods?.id]);

  async function toggleFav() {
    if (!user) {
      message.warning("请先登录再收藏");
      navigate("/login", { state: { from: location.pathname + location.search } });
      return;
    }
    try {
      // 加/删都幂等，直接按当前状态取反，不用先查再改
      const res = fav ? await FavoriteApi.remove(goods.id) : await FavoriteApi.add(goods.id);
      setFav(Boolean(res.is_favorited));
      track("favorite", { action: res.is_favorited ? "add" : "remove" }, goods.id);
      message.success(res.is_favorited ? "已收藏，可在会员中心查看" : "已取消收藏");
    } catch {
      // 拦截器已提示（比如商品刚被下架）
    }
  }

  async function handleCart(buyNow) {
    if (!user) {
      message.warning("请先登录再购买");
      navigate("/login", { state: { from: location.pathname + location.search } });
      return;
    }
    if (!sku) {
      message.warning("请先选好规格");
      return;
    }
    if (stock <= 0) {
      message.warning("这个规格已经卖完了");
      return;
    }

    setBusy(true);
    try {
      const res = await CartApi.add({
        goods_id: goods.id,
        sku_id: sku.id,
        quantity: qty,
      });
      applyCount(res.count);
      track("add_to_cart", { sku_id: sku.id, qty }, goods.id);
      message.success(buyNow ? "已加入购物车，去结算吧" : "已加入购物车");
      if (buyNow) navigate("/cart");
    } catch {
      // axios 拦截器已经弹过错误文案，这里不用重复提示
    } finally {
      setBusy(false);
    }
  }

  if (loading) {
    return (
      <div className="wrap page-loading">
        <Spin />
      </div>
    );
  }

  if (!goods) {
    return (
      <div className="wrap">
        <Empty style={{ padding: "80px 0" }} description="商品不存在或已下架" />
        <div style={{ textAlign: "center" }}>
          <Link to="/home" className="link-btn">
            回首页逛逛 &gt;
          </Link>
        </div>
      </div>
    );
  }

  const price = sku ? Number(sku.price) : Number(goods.min_price || 0);

  return (
    <div className="wrap">
      <div className="crumb">
        <Link to="/home">首页</Link>
        {goods.category_path && (
          <>
            <span className="sep">/</span>
            <span className="cur">{goods.category_path}</span>
          </>
        )}
        <span className="sep">/</span>
        <span className="cur">{goods.name}</span>
      </div>

      <article className="detail">
        {/* ===== 左：大图 ===== */}
        <div className="detail-media">
          <img
            src={(sku && sku.image_url) || goods.cover_url || ""}
            alt={goods.name}
            onError={(e) => {
              e.currentTarget.style.visibility = "hidden";
            }}
          />
        </div>

        {/* ===== 右：信息与操作 ===== */}
        <div className="detail-info">
          <span className="detail-cat">{goods.category_name || "未分类"}</span>
          <h1>{goods.name}</h1>
          {goods.description && <p className="detail-desc">{goods.description}</p>}

          <div className="detail-price">
            <span className="label">销售价</span>
            <em className="price big">
              <span className="yen">¥</span>
              {price.toFixed(2)}
            </em>
            {goods.max_price > goods.min_price && (
              <span className="range">最高 ¥{Number(goods.max_price).toFixed(2)}</span>
            )}
            <span className="sold">已售 {goods.total_sales}</span>
          </div>

          {/* ===== 规格选择 ===== */}
          {dims.map((dim) => (
            <div className="spec-row" key={dim.name}>
              <span className="spec-label">{dim.name}</span>
              <div className="spec-opts">
                {dim.options.map((opt) => {
                  const active = selected[dim.name] === opt;
                  const enabled = valueEnabled(dim.name, opt);
                  return (
                    <button
                      key={opt}
                      type="button"
                      disabled={!enabled}
                      className={`spec-chip${active ? " active" : ""}`}
                      onClick={() => {
                        setSelected((prev) => ({ ...prev, [dim.name]: opt }));
                        setQty(1);
                      }}
                    >
                      {opt}
                    </button>
                  );
                })}
              </div>
            </div>
          ))}

          {/* ===== 数量 ===== */}
          <div className="spec-row">
            <span className="spec-label">数量</span>
            <div className="qty-box">
              <button type="button" onClick={() => step(-1)} disabled={qty <= 1}>
                <MinusOutlined />
              </button>
              <input value={qty} onChange={onQtyInput} inputMode="numeric" />
              <button type="button" onClick={() => step(1)} disabled={soldOut || qty >= stock}>
                <PlusOutlined />
              </button>
            </div>
            <span className="stock-hint">
              {soldOut ? "已售罄" : `库存 ${stock}`}
            </span>
          </div>

          {/* ===== 操作 ===== */}
          <div className="detail-actions">
            <button
              type="button"
              className={`btn-fav${fav ? " on" : ""}`}
              onClick={toggleFav}
            >
              {fav ? "♥ 已收藏" : "♡ 收藏"}
            </button>
            <button
              type="button"
              className="btn-cart"
              disabled={busy || soldOut}
              onClick={() => handleCart(false)}
            >
              加入购物车
            </button>
            <button
              type="button"
              className="btn-buy"
              disabled={busy || soldOut}
              onClick={() => handleCart(true)}
            >
              立即购买
            </button>
          </div>

          <div className="detail-tip">
            支持 7 天无理由退换 · 满 99 包邮 · 云东自营发货
          </div>
        </div>
      </article>

      {/* ===== 详情正文 ===== */}
      <section className="detail-desc-block">
        <h2>商品详情</h2>
        <p>{goods.description || "商家还没有填写商品详情。"}</p>
        {goods.cover_url && (
          <img className="detail-desc-img" src={goods.cover_url} alt={goods.name} />
        )}
      </section>
    </div>
  );
}
