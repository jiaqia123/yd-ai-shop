import { Navigate, Outlet, Route, Routes, useLocation } from "react-router-dom";
import { useEffect } from "react";
import { Spin } from "antd";

import WebLayout from "./layout/WebLayout";
import { trackPageView } from "./track";
import { useAuth } from "./auth/AuthContext";
import AiGuide from "./pages/AiGuide";
import Login from "./pages/Login";
import Register from "./pages/Register";
import Home from "./pages/Home";
import ShopList from "./pages/ShopList";
import GoodsDetail from "./pages/GoodsDetail";
import Cart from "./pages/Cart";
import Checkout from "./pages/Checkout";
import Pay from "./pages/Pay";
import Me from "./pages/Me";
import MemberLayout from "./pages/member/MemberLayout";
import MemberHome from "./pages/member/MemberHome";
import MemberOrders from "./pages/member/MemberOrders";
import MemberFavorites from "./pages/member/MemberFavorites";
import MemberAddress from "./pages/member/MemberAddress";
import MemberProfile from "./pages/member/MemberProfile";

/** 需要登录才让看的页面（会员中心 / 结算 / 支付），没登录先去登录页并记住来路 */
function RequireLogin() {
  const { user, checking } = useAuth();
  const location = useLocation();

  if (checking) {
    return (
      <div className="page-loading">
        <Spin tip="正在校验登录状态…">
          <div style={{ width: 120, height: 40 }} />
        </Spin>
      </div>
    );
  }
  if (!user) {
    // 带上 search：从列表页带着筛选条件被踢去登录，登回来还能回到同一屏
    return (
      <Navigate
        to="/login"
        replace
        state={{ from: location.pathname + location.search }}
      />
    );
  }
  return <Outlet />;
}

export default function App() {
  // 埋点：任何路由变化都记一次 page_view（含首次进入）。
  // 放在 App 顶层而不是 WebLayout 里，/ai-guide 这类不走外壳的页面也能覆盖。
  const location = useLocation();
  useEffect(() => {
    trackPageView();
  }, [location.pathname]);

  return (
    <Routes>
      <Route path="/ai-guide" element={<AiGuide />} />
      {/* 全部页面共用商城外壳（顶部条 + 头部搜索 + 分类导航） */}
      <Route element={<WebLayout />}>
        <Route index element={<Navigate to="/home" replace />} />
        <Route path="/home" element={<Home />} />

        {/* 商品：列表（分类/搜索/规格筛选/排序/分页）、详情 */}
        <Route path="/shop/list" element={<ShopList />} />
        <Route path="/goods/:id" element={<GoodsDetail />} />

        {/* 购物车：未登录也能进，页面自己提示去登录 */}
        <Route path="/cart" element={<Cart />} />

        {/* 登录 / 注册 */}
        <Route path="/login" element={<Login />} />
        <Route path="/register" element={<Register />} />

        {/* ===== 以下都要登录 ===== */}
        <Route element={<RequireLogin />}>
          {/* 结算 → 支付：下单后直接跳 /pay/:orderNo */}
          <Route path="/checkout" element={<Checkout />} />
          <Route path="/pay/:orderNo" element={<Pay />} />

          {/* 会员中心：左侧菜单固定，右侧四个子页换 <Outlet /> */}
          <Route path="/member" element={<MemberLayout />}>
            <Route index element={<MemberHome />} />
            <Route path="orders" element={<MemberOrders />} />
            <Route path="favorites" element={<MemberFavorites />} />
            <Route path="address" element={<MemberAddress />} />
            <Route path="profile" element={<MemberProfile />} />
          </Route>

          {/* 老链接：/me 是早期的个人中心草稿页，/orders 曾经是占位 */}
          <Route path="/me" element={<Me />} />
          <Route path="/orders" element={<Navigate to="/member/orders" replace />} />
        </Route>
      </Route>

      <Route path="*" element={<Navigate to="/home" replace />} />
    </Routes>
  );
}
