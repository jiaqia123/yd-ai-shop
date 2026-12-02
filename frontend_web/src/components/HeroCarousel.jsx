/* 首页主轮播
 *
 * 为什么不用 antd 的 <Carousel>：
 * 它底层是 slick，把 N 张图横排在一个 width = N × 980px 的 .slick-track 上，
 * 再用 translate3d 平移。这层超宽合成层在部分环境下不参与光栅化，
 * 表现就是整块区域纯黑但 DOM/网络/CDN 全部正常（实测 naturalWidth=1600、HTTP 200）。
 *
 * 这里改成「全部 slide 绝对定位堆叠，只切换 opacity」：
 * 没有横向长轨道、没有 translate3d，每个 slide 都是普通层，绘制行为确定。
 * 顺带把左右箭头、圆点、页码都收进来自己画，不再依赖 slick 的类名。
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { LeftOutlined, RightOutlined } from "@ant-design/icons";

import { track } from "../track";

const AUTOPLAY_MS = 4500;

// 把后台填的跳转地址（link_url）映射成前台能跳的目标。
//
// 为什么要做这层转换：早期存的 link_url 是整页链接 /home.html?cat=N，
// React 化后前台是 HashRouter，首页 /home、分类列表 /shop/list、商品详情
// /goods/:id，/home.html 已不存在，直接 <a href="/home.html?cat=1"> 会整页
// 跳到后端 404。这里统一转成 HashRouter 路由，站内用 <Link> 跳（不刷新），
// 外部 http(s) 才开新标签。
function resolveTarget(url) {
  if (!url) return null;
  if (/^https?:\/\//i.test(url)) return { external: true, href: url };

  // 旧站内链接：/home.html?cat=N -> 分类列表；/home.html（或 ?act=xxx）-> 首页
  if (url.startsWith("/home.html")) {
    const cat = new URLSearchParams(url.split("?")[1] || "").get("cat");
    return cat
      ? { external: false, to: `/shop/list?category_id=${cat}` }
      : { external: false, to: "/home" };
  }

  // 其余站内绝对路径（/goods/1、/shop/list?...）原样交给 HashRouter
  return { external: false, to: url };
}

export default function HeroCarousel({ items = [] }) {
  const [index, setIndex] = useState(0);
  const [paused, setPaused] = useState(false);
  const timer = useRef(null);

  const total = items.length;

  const go = useCallback(
    (next) => {
      if (!total) return;
      // 取模要处理负数：-1 % 4 在 JS 里是 -1，不是 3
      setIndex(((next % total) + total) % total);
    },
    [total]
  );

  // 自动播放：鼠标移入暂停，移出恢复；items 变化时重建（数据是异步来的）
  useEffect(() => {
    if (total <= 1 || paused) return undefined;
    timer.current = setTimeout(() => go(index + 1), AUTOPLAY_MS);
    return () => clearTimeout(timer.current);
  }, [index, paused, total, go]);

  // 数据刷新后总数变少时，防止 index 越界停在空白页
  useEffect(() => {
    if (index >= total) setIndex(0);
  }, [index, total]);

  if (!total) return null;

  return (
    <div
      className="hero-carousel"
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
    >
      {items.map((b, i) => {
        const active = i === index;
        const target = resolveTarget(b.link_url);
        const inner = (
          <>
            <img className="hero-img" src={b.image_url} alt={b.title} />
            <div className="hero-caption">
              <span className="hero-kicker">云东甄选</span>
              <strong>{b.title}</strong>
            </div>
          </>
        );
        return (
          <div
            key={b.id ?? i}
            className={`hero-slide${active ? " is-active" : ""}`}
            aria-hidden={!active}
          >
            {target ? (
              target.external ? (
                <a
                  href={target.href}
                  target="_blank"
                  rel="noreferrer"
                  onClick={() => track("banner_click", { banner_id: b.id })}
                >
                  {inner}
                </a>
              ) : (
                <Link to={target.to} onClick={() => track("banner_click", { banner_id: b.id })}>
                  {inner}
                </Link>
              )
            ) : (
              <div>{inner}</div>
            )}
          </div>
        );
      })}

      {total > 1 && (
        <>
          <button
            type="button"
            className="hero-arrow left"
            onClick={() => go(index - 1)}
            aria-label="上一张"
          >
            <LeftOutlined />
          </button>
          <button
            type="button"
            className="hero-arrow right"
            onClick={() => go(index + 1)}
            aria-label="下一张"
          >
            <RightOutlined />
          </button>

          <div className="hero-dots">
            {items.map((b, i) => (
              <button
                key={b.id ?? i}
                type="button"
                className={i === index ? "is-active" : ""}
                onClick={() => go(i)}
                aria-label={`第 ${i + 1} 张`}
              />
            ))}
          </div>

          <div className="hero-pager">
            {index + 1} / {total}
          </div>
        </>
      )}
    </div>
  );
}
