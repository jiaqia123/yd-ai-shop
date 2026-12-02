import { Link } from "react-router-dom";

/** 封面兜底：七牛地址失效或商品没传图时，别让卡片塌成一条线 */
function Cover({ src, alt }) {
  if (!src) {
    return <div className="gcard-img gcard-img-empty">暂无图片</div>;
  }
  return (
    <img
      className="gcard-img"
      src={src}
      alt={alt}
      loading="lazy"
      onError={(e) => {
        e.currentTarget.replaceWith(
          Object.assign(document.createElement("div"), {
            className: "gcard-img gcard-img-empty",
            textContent: "暂无图片",
          })
        );
      }}
    />
  );
}

/**
 * 商品卡：首页热销/新品、列表页、收藏页共用。
 *
 * 价格显示 min_price（多规格取最低价），后面不跟"起"——
 * 效果图里就是「¥359.00」一个数，跟"起"会让卡片显得啰嗦。
 * 想看全价进详情页。
 */
export default function GoodsCard({ goods }) {
  const price = Number(goods.min_price || 0);

  return (
    <Link to={`/goods/${goods.id}`} className="gcard">
      <Cover src={goods.cover_url} alt={goods.name} />
      <div className="gcard-body">
        <div className="gcard-name" title={goods.name}>
          {goods.name}
        </div>
        <div className="gcard-foot">
          <span className="price">
            <span className="yen">¥</span>
            {price.toFixed(2)}
          </span>
          <span className="sold">已售 {goods.total_sales}</span>
        </div>
      </div>
    </Link>
  );
}
