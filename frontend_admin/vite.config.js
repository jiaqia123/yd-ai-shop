import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// 后端接口没有 /api 前缀（/auth、/admin、/goods 都在根上），
// 所以 dev 时把这些前缀整体代理过去，前端页面本身只占 "/"。
const BACKEND = "http://127.0.0.1:8000";
const API_PREFIXES = [
  "/auth",
  "/users",
  "/admin",
  "/upload",
  "/banners",
  "/categories",
  "/goods",
  "/regions",
  "/orders",
  "/books",
  "/api",
];

export default defineConfig(({ mode }) => ({
  // 生产：由 FastAPI 挂在 /admin 下，资源要带前缀；
  // 开发：页面在 /，接口靠 proxy，不冲突（路由是 hash 的，浏览器只请求 "/"）。
  base: mode === "production" ? "/admin/" : "/",
  plugins: [react()],
  server: {
    // 显式绑 127.0.0.1：默认的 localhost 在 macOS 上只监听 [::1]，
    // 用 http://127.0.0.1:5173 打开会连不上，排查半天以为服务没起
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    proxy: Object.fromEntries(
      API_PREFIXES.map((p) => [p, { target: BACKEND, changeOrigin: true }])
    ),
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
    chunkSizeWarningLimit: 1200,
  },
}));
