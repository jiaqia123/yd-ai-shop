import { useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { App as AntApp, Badge, Dropdown, Input, message } from "antd";
import { DownOutlined, SearchOutlined, ShoppingCartOutlined } from "@ant-design/icons";

import { useAuth } from "../auth/AuthContext";
import { useShop } from "../context/ShopContext";
import "./layout.css";
import FloatingAssist from "../components/FloatingAssist";

/** 搜索框下方的热词，点击直接搜 */
const HOT_WORDS = ["数码电器", "服饰鞋包", "食品生鲜", "美妆个护", "家居生活"];

export default function WebLayout() {
  const { user, logout } = useAuth();
  const { tree, cartCount } = useShop();
  const { modal } = AntApp.useApp();
  const navigate = useNavigate();
  const location = useLocation();

  // 顶栏搜索框的本地值：只在提价时同步到 URL，不跟着路由变（避免列表页翻页时输入框被重置）
  const [kw, setKw] = useState("");
  useEffect(() => {
    const q = new URLSearchParams(location.search).get("q") || "";
    setKw(q);
  }, [location.search]);

  function submitSearch(value) {
    const text = (value ?? kw).trim();
    if (!text) {
      message.info("输入点什么再搜吧");
      return;
    }
    navigate(`/shop/list?q=${encodeURIComponent(text)}`);
  }

  function confirmLogout() {
    modal.confirm({
      title: "确认退出登录？",
      content: "购物车里的东西还在，重新登录就能接着买。",
      okText: "退出",
      cancelText: "再想想",
      onOk: () => {
        logout();
        navigate("/home", { replace: true });
      },
    });
  }

  // 管理员逛前台时，得有条明显的路回后台。
  // 前后台是两个独立应用（/ 和 /admin/），不能用 react-router 的 Link/navigate，
  // 必须用原生 <a> 或 location 整页跳，否则会被 HashRouter 当成前台自己的路由。
  const isAdmin = user?.role === "admin";

  // 导航条该高亮哪个一级分类：URL 的 category_id 是一级就用它，
  // 是二级就高亮它的父级（点「箱包」导航亮「服饰鞋包」）。
  // 注意必须解析成数字再比较 —— 用字符串 includes 会把 category_id=11
  // 误判成 category_id=1（数码电器跟着家居生活一起变红就是这么来的）。
  const catId = Number(new URLSearchParams(location.search).get("category_id")) || null;
  const activeTopId = catId == null
    ? null
    : tree.some((p) => p.id === catId)
      ? catId
      : tree.find((p) => (p.children || []).some((c) => c.id === catId))?.id ?? null;

  const userMenu = {
    items: [
      ...(isAdmin
        ? [
            { key: "admin", label: "进入运营后台" },
            { type: "divider" },
          ]
        : []),
      { key: "center", label: "会员中心" },
      { key: "orders", label: "我的订单" },
      { key: "favorite", label: "我的收藏" },
      { type: "divider" },
      { key: "logout", label: "退出登录", danger: true },
    ],
    onClick: ({ key }) => {
      if (key === "logout") confirmLogout();
      else if (key === "admin") window.location.href = "/admin/#/dashboard";
      else if (key === "center") navigate("/member/profile");
      else if (key === "orders") navigate("/member/orders");
      else if (key === "favorite") navigate("/member/favorites");
    },
  };

  /** 全部分类浮层：hover 才出来，点分类跳列表 */
  const allCats = (
    <div className="allcat-panel">
      {tree.map((p) => (
        <div className="allcat-item" key={p.id}>
          <Link to={`/shop/list?category_id=${p.id}`} className="allcat-top">
            {p.name}
          </Link>
          <div className="allcat-subs">
            {(p.children || []).map((c) => (
              <Link key={c.id} to={`/shop/list?category_id=${c.id}`}>
                {c.name}
              </Link>
            ))}
          </div>
        </div>
      ))}
      {tree.length === 0 && <div className="allcat-empty">分类加载中…</div>}
    </div>
  );

  return (
    <div className="web-shell">
      {/* ===== 1. 顶部深色条 ===== */}
      <div className="topbar">
        <div className="wrap topbar-inner">
          <span className="topbar-brand">云东AI购智能体</span>
          <span className="topbar-right">
            {isAdmin && (
              <a href="/admin/#/dashboard" className="topbar-admin">
                运营后台
              </a>
            )}
            {user ? (
              <>
                <Dropdown menu={userMenu} trigger={["click"]} placement="bottomRight">
                  <button type="button" className="topbar-user">
                    {user.nickname || user.username}
                    <DownOutlined style={{ fontSize: 9, marginLeft: 4 }} />
                  </button>
                </Dropdown>
                <Link to="/member/orders">我的订单</Link>
                <Link to="/member/favorites">我的收藏</Link>
                <button type="button" className="topbar-link" onClick={confirmLogout}>
                  退出
                </button>
              </>
            ) : (
              <>
                <Link to="/login">请先登录</Link>
                <Link to="/register">免费注册</Link>
              </>
            )}
          </span>
        </div>
      </div>

      {/* ===== 2. 头部：logo + 搜索 + 购物车 ===== */}
      <header className="site-head">
        <div className="wrap head-inner">
          <Link to="/home" className="brand">
            <span className="brand-logo">云东</span>
            <span className="brand-text">
              <strong>云东AI购</strong>
              <em>云聚万千好物，乐享美好生活</em>
            </span>
          </Link>

          <div className="head-search">
            <div className="search-box">
              <Input
                value={kw}
                onChange={(e) => setKw(e.target.value)}
                onPressEnter={() => submitSearch()}
                placeholder="搜一搜好物"
                variant="borderless"
                allowClear
              />
              <button type="button" className="search-btn" onClick={() => submitSearch()}>
                <SearchOutlined />
                搜索
              </button>
            </div>
            <div className="hot-words">
              {HOT_WORDS.map((w) => (
                <button key={w} type="button" onClick={() => submitSearch(w)}>
                  {w}
                </button>
              ))}
            </div>
          </div>

          <Link to="/cart" className="cart-btn">
            <ShoppingCartOutlined />
            购物车
            {cartCount > 0 && <Badge count={cartCount} size="small" className="cart-badge" />}
          </Link>
        </div>
      </header>

      {/* ===== 3. 导航条：全部分类 + 一级分类 ===== */}
      <nav className="site-nav">
        <div className="wrap nav-inner">
          <div className="nav-all">
            <span className="nav-all-btn">全部分类</span>
            <div className="nav-all-flyout">{allCats}</div>
          </div>
          <div className="nav-links">
            <NavLink to="/home" end className={({ isActive }) => (isActive ? "active" : "")}>
              首页
            </NavLink>
            {tree.map((p) => (
              <NavLink
                key={p.id}
                to={`/shop/list?category_id=${p.id}`}
                className={() => (activeTopId === p.id ? "active" : "")}
              >
                {p.name}
              </NavLink>
            ))}
          </div>
        </div>
      </nav>

      <main className="web-main">
        <Outlet />
      </main>

      <FloatingAssist />
      <footer className="web-footer">
        <div className="wrap">
          <span>云东AI购 · 演示项目</span>
          <span className="muted">接口文档 /docs · 运营后台 /admin/</span>
        </div>
      </footer>
    </div>
  );
}
