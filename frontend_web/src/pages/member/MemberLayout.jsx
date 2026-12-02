import { NavLink, Outlet } from "react-router-dom";

import { useAuth } from "../../auth/AuthContext";
import "./member.css";

/* 会员中心外壳：左侧菜单 + 右侧 <Outlet />
 *
 * 菜单用 NavLink 的 `end` 区分「/member 精确匹配」和「/member/orders 前缀匹配」，
 * 否则进订单页时首页那一项也会亮着（两个都会命中 /member 前缀）。
 */
const MENUS = [
  { to: "/member", label: "个人中心", end: true },
  { to: "/member/orders", label: "我的订单" },
  { to: "/member/favorites", label: "我的收藏" },
  { to: "/member/address", label: "收货地址" },
  { to: "/member/profile", label: "账户安全" },
];

export default function MemberLayout() {
  const { user } = useAuth();
  const name = user?.nickname || user?.username || "";
  const initial = name.slice(0, 1).toUpperCase();

  return (
    <div className="wrap">
      <h1 className="page-title">会员中心</h1>
      <div className="member">
        <nav className="member-nav">
          <div className="member-nav-head">
            <span className="avatar">
              {user?.avatar_url ? <img src={user.avatar_url} alt={name} /> : initial}
            </span>
            <div>
              <b title={name}>{name}</b>
              <span>普通会员</span>
            </div>
          </div>
          {MENUS.map((m) => (
            <NavLink key={m.to} to={m.to} end={m.end}>
              {m.label}
            </NavLink>
          ))}
        </nav>

        <div className="member-main">
          <Outlet />
        </div>
      </div>
    </div>
  );
}
