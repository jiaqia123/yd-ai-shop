import React from "react";
import ReactDOM from "react-dom/client";
import { HashRouter } from "react-router-dom";
import { App as AntApp, ConfigProvider } from "antd";
import zhCN from "antd/locale/zh_CN";
import dayjs from "dayjs";
import "dayjs/locale/zh-cn";

import App from "./App";
import { AuthProvider } from "./auth/AuthContext";
import { ShopProvider } from "./context/ShopContext";
import theme from "./theme";
import "./styles/global.css";

dayjs.locale("zh-cn");

// 路由同样用 HashRouter，理由和后台一样且更硬：
//   /goods/{id}、/orders、/regions/tree 这些既是接口路径又是将来要用的页面路径，
//   浏览器路由一刷新就被 FastAPI 的接口吃掉（返回 JSON 而不是页面）。
//   hash 路由下浏览器只请求 "/"，路由全在 # 后面，永远撞不上。
ReactDOM.createRoot(document.getElementById("root")).render(
  <ConfigProvider locale={zhCN} theme={theme}>
    <AntApp>
      <HashRouter>
        <AuthProvider>
          {/* ShopProvider 依赖登录态（未登录不请求购物车角标），必须在 AuthProvider 之内 */}
          <ShopProvider>
            <App />
          </ShopProvider>
        </AuthProvider>
      </HashRouter>
    </AntApp>
  </ConfigProvider>
);
