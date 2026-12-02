import { useState } from "react";
import { Link, Outlet, useLocation, useNavigate } from "react-router-dom";
import { App as AntApp, Avatar, Button, Dropdown, Layout, Menu, Space, Tag } from "antd";
import {
  ApartmentOutlined,
  AppstoreOutlined,
  BookOutlined,
  CustomerServiceOutlined,
  DashboardOutlined,
  DownOutlined,
  EnvironmentOutlined,
  FundOutlined,
  LineChartOutlined,
  LogoutOutlined,
  PictureOutlined,
  ProfileOutlined,
  ShoppingOutlined,
  UserOutlined,
} from "@ant-design/icons";

import { useAuth } from "../auth/AuthContext";
import { firstChar } from "../utils/format";
import "./layout.css";

// 原生版就是横向导航，这里保持一致：从 HTML 版切过来能一眼找到东西。
// key 直接用路由路径，选中态不用额外映射。
const NAV = [
  { key: "/dashboard", icon: <DashboardOutlined />, label: <Link to="/dashboard">看板</Link> },
  { key: "/users", icon: <UserOutlined />, label: <Link to="/users">用户管理</Link> },
  { key: "/banners", icon: <PictureOutlined />, label: <Link to="/banners">轮播图</Link> },
  { key: "/categories", icon: <ApartmentOutlined />, label: <Link to="/categories">分类管理</Link> },
  { key: "/goods", icon: <ShoppingOutlined />, label: <Link to="/goods">商品管理</Link> },
  { key: "/orders", icon: <ProfileOutlined />, label: <Link to="/orders">订单管理</Link> },
  { key: "/regions", icon: <EnvironmentOutlined />, label: <Link to="/regions">省市区</Link> },
  // 经营分析紧跟看板之后：它是"看完数字再问为什么"的下一步
  { key: "/analysis", icon: <LineChartOutlined />, label: <Link to="/analysis">经营分析</Link> },
  // 行为分析紧跟经营分析：先看结果，再看过程（数字从哪来）
  { key: "/track", icon: <FundOutlined />, label: <Link to="/track">行为分析</Link> },
  // 客服两项放最后：它们是"人盯"的功能，和日常商品运营不是一条动线
  { key: "/service", icon: <CustomerServiceOutlined />, label: <Link to="/service">坐席工作台</Link> },
  { key: "/knowledge", icon: <BookOutlined />, label: <Link to="/knowledge">知识库</Link> },
];

// 前台是另一个应用：开发时在 5174，生产打包后挂在根路径
const WEB_URL = import.meta.env.DEV ? "http://127.0.0.1:5174/" : "/";

export default function AdminLayout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const { modal } = AntApp.useApp();
  const [open, setOpen] = useState(false);

  const selected = NAV.find((n) => location.pathname.startsWith(n.key))?.key ?? "/dashboard";

  /** 退出要二次确认：按钮挨着账号信息，误触代价是重新登录一遍 */
  function confirmLogout() {
    modal.confirm({
      title: "确定要退出登录吗？",
      content: "退出后需要重新输入账号密码。",
      okText: "退出登录",
      okButtonProps: { danger: true },
      cancelText: "取消",
      onOk: () => {
        logout();
        navigate("/login", { replace: true });
      },
    });
  }

  return (
    <Layout style={{ minHeight: "100vh" }}>
      <Layout.Header className="admin-header">
        <div className="admin-brand">
          <span className="admin-logo">云</span>
          <span className="admin-title">云东运营后台</span>
        </div>

        <Menu
          className="admin-nav"
          mode="horizontal"
          selectedKeys={[selected]}
          items={NAV}
          disabledOverflow
        />

        <Space size={10} className="admin-actions">
          <Button size="small" href={WEB_URL} target="_blank">
            前台首页
          </Button>
          <Dropdown
            open={open}
            onOpenChange={setOpen}
            trigger={["click"]}
            menu={{
              items: [
                {
                  key: "who",
                  disabled: true,
                  label: (
                    <Space size={6}>
                      <span>{user?.nickname || user?.username}</span>
                      <Tag color="orange" style={{ marginInlineEnd: 0 }}>
                        管理员
                      </Tag>
                    </Space>
                  ),
                },
                { type: "divider" },
                { key: "logout", icon: <LogoutOutlined />, label: "退出登录", danger: true },
              ],
              onClick: ({ key }) => {
                setOpen(false);
                if (key === "logout") confirmLogout();
              },
            }}
          >
            <div className="admin-user">
              <Avatar
                size={26}
                src={user?.avatar_url || undefined}
                style={{ background: "#ff6b35", fontSize: 13 }}
              >
                {firstChar(user?.nickname || user?.username)}
              </Avatar>
              <span className="admin-username">{user?.nickname || user?.username}</span>
              <DownOutlined style={{ fontSize: 10, color: "#8f959e" }} />
            </div>
          </Dropdown>
        </Space>
      </Layout.Header>

      <Layout.Content className="admin-content">
        <Outlet />
      </Layout.Content>
    </Layout>
  );
}
