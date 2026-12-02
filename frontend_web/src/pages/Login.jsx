import { useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { App as AntApp, Input } from "antd";

import { useAuth } from "../auth/AuthContext";
import { track } from "../track";
import "./auth.css";

export default function Login() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const { message } = AntApp.useApp();

  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);

  // 来路：被 RequireLogin 拦下来时塞进 state 的原始地址
  const from = location.state?.from || "/home";
  const expired = new URLSearchParams(location.search).get("expired");

  async function submit(e) {
    e?.preventDefault();
    if (!username.trim() || !password) {
      message.warning("用户名和密码都要填");
      return;
    }
    setBusy(true);
    try {
      const me = await login({ username: username.trim(), password });
      // 登录埋点：漏斗里「游客 -> 可成交用户」的转折点
      track("login", { role: me?.role || "user" });

      // 管理员在前台登录，意图几乎一定是「我要去管理后台」。
      // 前后台是两个独立的 React 应用（各挂 /admin/ 和 /），
      // react-router 的 navigate 到不了对方，只能整页跳。
      if (me?.role === "admin" && !from.startsWith("/ai-guide")) {
        message.success("管理员登录成功，正在进入运营后台…");
        window.location.replace("/admin/#/dashboard");
        return;
      }

      message.success("登录成功");
      navigate(from, { replace: true });
    } catch {
      // 拦截器已弹出后端的具体原因（密码错误 / 账号被冻结）
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="wrap">
      <div className="auth-card">
        {/* 左：品牌块 */}
        <aside className="auth-side">
          <h2>欢迎回来</h2>
          <p>新鲜 · 亲民 · 快捷。登录后即可充值、收藏和下单。</p>
        </aside>

        {/* 右：表单 */}
        <form className="auth-form" onSubmit={submit}>
          <h3>账户登录</h3>

          {expired && <div className="auth-alert">登录已过期，请重新登录</div>}

          <Input
            size="large"
            placeholder="用户名"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            autoComplete="username"
          />
          <Input.Password
            size="large"
            placeholder="密码"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            onPressEnter={submit}
            autoComplete="current-password"
          />

          <button type="submit" className="auth-submit" disabled={busy}>
            {busy ? "登录中…" : "登录"}
          </button>

          <div className="auth-foot">
            还没有账号？
            <Link to="/register">立即注册</Link>
          </div>
        </form>
      </div>
    </div>
  );
}
