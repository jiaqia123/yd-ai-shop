import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Empty, Spin } from "antd";

import GoodsCard from "../components/GoodsCard";
import HeroCarousel from "../components/HeroCarousel";
import { ShopApi } from "../api";
import "./home.css";

export default function Home() {
  const [banners, setBanners] = useState([]);
  const [hot, setHot] = useState([]);
  const [fresh, setFresh] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    Promise.all([
      ShopApi.banners("home").catch(() => []),
      ShopApi.goods({ sort: "sales", limit: 8 }).catch(() => ({ items: [] })),
      ShopApi.goods({ sort: "new", limit: 8 }).catch(() => ({ items: [] })),
    ])
      .then(([bs, hotRes, freshRes]) => {
        if (!alive) return;
        setBanners(bs || []);
        setHot(hotRes.items || []);
        setFresh(freshRes.items || []);
      })
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, []);

  // 分类不再常驻在首页左侧 —— 统一挂在导航栏「全部分类」上，hover 才出现
  // （见 WebLayout 的 .nav-all-flyout）。常驻面板会和轮播图抢首屏空间。

  return (
    <div className="wrap">
      {/* ===== 首屏：轮播占满（全部分类在导航栏 hover 出现） ===== */}
      <div className="hero">
        {banners.length > 0 ? (
          <HeroCarousel items={banners} />
        ) : (
          <div className="hero-carousel">
            <div className="hero-empty">
              {loading ? <Spin /> : <Empty description="还没有配置轮播图" />}
            </div>
          </div>
        )}
      </div>

      {/* ===== 热销榜 ===== */}
      <section className="sec">
        <div className="sec-head">
          <h2>热销榜</h2>
          <span className="sec-sub">人气爆款 不容错过</span>
          <Link className="sec-more" to="/shop/list?sort=sales">
            查看全部 &gt;
          </Link>
        </div>
        {loading ? (
          <div className="page-loading">
            <Spin />
          </div>
        ) : hot.length ? (
          <div className="goods-grid">
            {hot.map((g) => (
              <GoodsCard key={g.id} goods={g} />
            ))}
          </div>
        ) : (
          <Empty description="暂无商品" />
        )}
      </section>

      {/* ===== 新品上架 ===== */}
      <section className="sec">
        <div className="sec-head">
          <h2>新品上架</h2>
          <span className="sec-sub">新鲜出炉 品质靠谱</span>
          <Link className="sec-more" to="/shop/list?sort=new">
            查看全部 &gt;
          </Link>
        </div>
        {loading ? (
          <div className="page-loading">
            <Spin />
          </div>
        ) : fresh.length ? (
          <div className="goods-grid">
            {fresh.map((g) => (
              <GoodsCard key={g.id} goods={g} />
            ))}
          </div>
        ) : (
          <Empty description="暂无商品" />
        )}
      </section>
    </div>
  );
}
