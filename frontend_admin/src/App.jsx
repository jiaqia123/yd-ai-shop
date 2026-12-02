import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { Spin } from "antd";

import AdminLayout from "./layout/AdminLayout";
import { useAuth } from "./auth/AuthContext";
import Login from "./pages/Login";
import Dashboard from "./pages/Dashboard";
import Users from "./pages/Users";
import Banners from "./pages/Banners";
import Categories from "./pages/Categories";
import Goods from "./pages/Goods";
import Orders from "./pages/Orders";
import Regions from "./pages/Regions";
import ServiceDesk from "./pages/ServiceDesk";
import Knowledge from "./pages/Knowledge";
import Analysis from "./pages/Analysis";
import Track from "./pages/Track";

/** 登录守卫：没登录或不是管理员，一律赶回登录页，并记住原本想去的页面 */
function RequireAdmin({ children }) {
  const { user, checking } = useAuth();
  const location = useLocation();

  if (checking) {
    return (
      <div style={{ display: "grid", placeItems: "center", minHeight: "100vh" }}>
        <Spin tip="正在校验登录状态…" size="large">
          <div style={{ width: 120, height: 60 }} />
        </Spin>
      </div>
    );
  }
  if (!user) {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }
  // 普通用户登进后台没有意义，所有接口都会 403
  if (user.role !== "admin") {
    return <Navigate to="/login" replace state={{ denied: true }} />;
  }
  return children;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route
        element={
          <RequireAdmin>
            <AdminLayout />
          </RequireAdmin>
        }
      >
        <Route index element={<Navigate to="/dashboard" replace />} />
        <Route path="/dashboard" element={<Dashboard />} />
        <Route path="/users" element={<Users />} />
        <Route path="/banners" element={<Banners />} />
        <Route path="/categories" element={<Categories />} />
        <Route path="/goods" element={<Goods />} />
        <Route path="/orders" element={<Orders />} />
        <Route path="/regions" element={<Regions />} />
        <Route path="/service" element={<ServiceDesk />} />
        <Route path="/knowledge" element={<Knowledge />} />
        <Route path="/analysis" element={<Analysis />} />
        <Route path="/track" element={<Track />} />
      </Route>
      <Route path="*" element={<Navigate to="/dashboard" replace />} />
    </Routes>
  );
}
