import React from "react";
import ReactDOM from "react-dom/client";
import { HashRouter } from "react-router-dom";
import { App as AntApp, ConfigProvider } from "antd";
import zhCN from "antd/locale/zh_CN";
import dayjs from "dayjs";
import "dayjs/locale/zh-cn";

import App from "./App";
import { AuthProvider } from "./auth/AuthContext";
import theme from "./theme";
import "./styles/global.css";

dayjs.locale("zh-cn");

// 路由用 HashRouter：后端 API 的路径是 /admin/users、/admin/dashboard 这种，
// 和后台页面路由完全重合。用浏览器路由时直接访问 /admin/users 会被 FastAPI
// 的接口先吃掉（返回 JSON），刷新就白屏；hash 路由下浏览器只请求 /admin/，
// 页面路由全在 # 后面，永远撞不上。
ReactDOM.createRoot(document.getElementById("root")).render(
  <ConfigProvider locale={zhCN} theme={theme}>
    <AntApp>
      <HashRouter>
        <AuthProvider>
          <App />
        </AuthProvider>
      </HashRouter>
    </AntApp>
  </ConfigProvider>
);
