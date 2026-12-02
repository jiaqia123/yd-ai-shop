import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// 后端接口没有 /api 前缀（/auth、/goods、/regions 都在根上），
// 所以 dev 时把这些前缀整体代理过去，页面本身只占 "/"。
const BACKEND = "http://127.0.0.1:8000";
const API_PREFIXES = [
  "/auth",
  "/users",
  "/upload",
  "/banners",
  "/categories",
  "/goods",
  "/regions",
  "/orders",
  "/api",
  "/track",
];

export default defineConfig({
  // 前台由 FastAPI 挂在 "/" 上，生产和开发同基址（这点和后台不一样）
  base: "/",
  plugins: [react()],
  server: {
    // 显式绑 127.0.0.1：默认的 localhost 在 macOS 上只监听 [::1]，用 IP 打不开
    host: "127.0.0.1",
    // 后台占 5173，前台占 5174，两个一起开着调也不用改端口
    port: 5174,
    strictPort: true,
    // ws: true —— /api/ai/voice/asr 是 WebSocket，代理不转发升级请求就会 400
    proxy: Object.fromEntries(
      API_PREFIXES.map((p) => [p, { target: BACKEND, changeOrigin: true, ws: true }])
    ),
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
    chunkSizeWarningLimit: 1200,
  },
});
