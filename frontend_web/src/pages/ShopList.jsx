import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Empty, Pagination, Spin } from "antd";

import GoodsCard from "../components/GoodsCard";
import { ShopApi } from "../api";
import { track } from "../track";
import { useShop } from "../context/ShopContext";
import "./shop-list.css";

const PAGE_SIZE = 20;

const SORTS = [
  { key: "default", label: "综合" },
  { key: "sales", label: "销量" },
];

/** 筛选按钮：选中态是红框红字（对照效果图） */
function Chip({ active, children, onClick, ghost }) {
  return (
    <button
      type="button"
      className={`chip${active ? " active" : ""}${ghost ? " ghost" : ""}`}
      onClick={onClick}
    >
      {children}
    </button>
  );
}

export default function ShopList() {
  const { tree } = useShop();
  const [searchParams, setSearchParams] = useSearchParams();

  const catId = Number(searchParams.get("category_id")) || null;
  const keyword = searchParams.get("q") || "";
  const sort = searchParams.get("sort") || "default";
  const page = Math.max(1, Number(searchParams.get("page")) || 1);
  // 多个规格：?attr=颜色:黑色&attr=尺码:M
  const attrList = searchParams.getAll("attr");

  const [data, setData] = useState({ total: 0, items: [] });
  const [loading, setLoading] = useState(true);

  /* ---------- 分类索引：一级、二级都查得到，二级还记着它的爹 ---------- */
  const catMap = useMemo(() => {
    const map = new Map();
    tree.forEach((p) => {
      map.set(p.id, { ...p, parent: null });
      (p.children || []).forEach((c) => map.set(c.id, { ...c, parent: p }));
    });
    return map;
  }, [tree]);

  const current = catId ? catMap.get(catId) : null;
  /** 当前看的这一层：选了二级就定位到它的一级，否则是"全部" */
  const branch = current?.parent || (current && !current.parent_id ? current : null);

  /** 规格筛选只对二级分类有意义（filter_attrs 只配在二级上） */
  const filterAttrs = current?.parent_id ? current.filter_attrs || [] : [];

  /* ---------- 拉数据：URL 变了就重新请求 ---------- */
  useEffect(() => {
    let alive = true;
    setLoading(true);
    ShopApi.goods({
      page,
      limit: PAGE_SIZE,
      keyword,
      category_id: catId,
      sort,
      attr: attrList,
    })
      .then((res) => {
        if (alive) setData(res || { total: 0, items: [] });
      })
      .catch(() => alive && setData({ total: 0, items: [] }))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
    // attrList 是每次渲染新建的数组，用 join 当依赖才不会被"引用变了"反复触发
  }, [page, keyword, catId, sort, attrList.join("|")]); // eslint-disable-line react-hooks/exhaustive-deps

  // 搜索埋点：keyword 作为触发源，改一次 URL 只打一次（天然防抖）。
  // 翻页/切排序不改 keyword，不会重复上报同一个词。
  useEffect(() => {
    if (keyword) track("search", { keyword: keyword.slice(0, 50) });
  }, [keyword]);

  /* ---------- URL 更新工具 ---------- */
  /** 保留条件、重置分页（筛选一变就回第 1 页，否则会停在空白页） */
  function goto(patch, { keepPage = false } = {}) {
    const next = new URLSearchParams(searchParams);
    Object.entries(patch).forEach(([k, v]) => {
      next.delete(k);
      if (v === null || v === undefined || v === "") return;
      if (Array.isArray(v)) v.forEach((x) => next.append(k, x));
      else next.set(k, String(v));
    });
    if (!keepPage) next.delete("page");
    setSearchParams(next, { replace: false });
  }

  function pickCategory(id) {
    // 切分类时清掉规格筛选：新分类的属性和旧的可能完全不同
    goto({ category_id: id, attr: [] });
  }

  function toggleAttr(name, value) {
    const token = `${name}:${value}`;
    const next = attrList.includes(token)
      ? attrList.filter((t) => t !== token)
      : // 同一个属性只留一个值：颜色选了黑色再点白色，应该是替换而不是叠加
        [...attrList.filter((t) => t.split(":")[0] !== name), token];
    goto({ attr: next });
  }

  const activeAttr = (name, value) => attrList.includes(`${name}:${value}`);

  /* ---------- 面包屑 ---------- */
  const crumb = (
    <div className="crumb">
      <Link to="/home">首页</Link>
      {keyword && (
        <>
          <span className="sep">/</span>
          <span className="cur">搜索「{keyword}」</span>
        </>
      )}
      {!keyword && branch && (
        <>
          <span className="sep">/</span>
          {current.parent ? (
            <>
              <Link to={`/shop/list?category_id=${branch.id}`}>{branch.name}</Link>
              <span className="sep">/</span>
              <span className="cur">{current.name}</span>
            </>
          ) : (
            <span className="cur">{branch.name}</span>
          )}
        </>
      )}
      <span className="muted" style={{ marginLeft: 8 }}>
        共 {data.total} 件
      </span>
    </div>
  );

  return (
    <div className="wrap">
      {crumb}

      {/* ===== 筛选条 ===== */}
      <div className="filter-panel">
        {/* 分类行：没选二级时列一级；选了二级时列「父 + 兄弟」 */}
        <div className="filter-row">
          <span className="filter-label">分类</span>
          <div className="filter-opts">
            {branch ? (
              <>
                <Chip
                  ghost
                  active={catId === branch.id}
                  onClick={() => pickCategory(branch.id)}
                >
                  {branch.name}
                </Chip>
                {(branch.children || []).map((c) => (
                  <Chip key={c.id} active={catId === c.id} onClick={() => pickCategory(c.id)}>
                    {c.name}
                  </Chip>
                ))}
              </>
            ) : (
              <>
                <Chip ghost active={!catId} onClick={() => pickCategory(null)}>
                  全部
                </Chip>
                {tree.map((p) => (
                  <Chip key={p.id} active={false} onClick={() => pickCategory(p.id)}>
                    {p.name}
                  </Chip>
                ))}
              </>
            )}
          </div>
        </div>

        {/* 规格行：只有二级分类配了 filter_attrs 才有；由后端的数据决定，不是写死的 */}
        {filterAttrs.map((attr) => (
          <div className="filter-row" key={attr.name}>
            <span className="filter-label">{attr.name}</span>
            <div className="filter-opts">
              {(attr.options || []).map((opt) => (
                <Chip
                  key={opt}
                  active={activeAttr(attr.name, opt)}
                  onClick={() => toggleAttr(attr.name, opt)}
                >
                  {opt}
                </Chip>
              ))}
            </div>
          </div>
        ))}

        {/* 排序：固定项，不随分类变 */}
        <div className="filter-row">
          <span className="filter-label">排序</span>
          <div className="filter-opts">
            {SORTS.map((s) => (
              <Chip
                key={s.key}
                active={sort === s.key}
                onClick={() => goto({ sort: s.key === "default" ? null : s.key })}
              >
                {s.label}
              </Chip>
            ))}
          </div>
        </div>

        {attrList.length > 0 && (
          <div className="filter-row filter-clear">
            <span className="filter-label" />
            <button type="button" className="link-btn" onClick={() => goto({ attr: [] })}>
              清空规格筛选（{attrList.length}）
            </button>
          </div>
        )}
      </div>

      {/* ===== 商品网格 ===== */}
      {loading ? (
        <div className="page-loading">
          <Spin />
        </div>
      ) : data.items.length ? (
        <>
          <div className="goods-grid list-grid">
            {data.items.map((g) => (
              <GoodsCard key={g.id} goods={g} />
            ))}
          </div>
          {data.total > PAGE_SIZE && (
            <div className="list-pager">
              <Pagination
                current={page}
                pageSize={PAGE_SIZE}
                total={data.total}
                showSizeChanger={false}
                onChange={(p) => {
                  goto({ page: p > 1 ? p : null }, { keepPage: true });
                  window.scrollTo({ top: 0, behavior: "smooth" });
                }}
              />
            </div>
          )}
        </>
      ) : (
        <Empty
          style={{ padding: "60px 0" }}
          description={
            attrList.length ? "没有符合这些规格的商品，试试去掉一两个条件" : "没有找到商品"
          }
        />
      )}
    </div>
  );
}
