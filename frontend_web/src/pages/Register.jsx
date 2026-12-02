import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { App as AntApp, Input } from "antd";

import { AuthApi } from "../api";
import { useAuth } from "../auth/AuthContext";
import "./auth.css";

export default function Register() {
  const navigate = useNavigate();
  const { login } = useAuth();
  const { message } = AntApp.useApp();

  const [form, setForm] = useState({
    username: "",
    nickname: "",
    password: "",
    phone: "",
  });
  const [busy, setBusy] = useState(false);

  const set = (key) => (e) => setForm((p) => ({ ...p, [key]: e.target.value }));

  async function submit(e) {
    e?.preventDefault();
    const username = form.username.trim();

    // 前端只做"明显不合规"的提示，真正的规则在后端（长度、重名、手机号格式）
    if (username.length < 3) {
      message.warning("用户名至少 3 位");
      return;
    }
    if (form.password.length < 6) {
      message.warning("密码至少 6 位");
      return;
    }

    setBusy(true);
    try {
      await AuthApi.register({
        username,
        password: form.password,
        nickname: form.nickname.trim() || null,
        phone: form.phone.trim() || null,
      });
      // 注册接口不返回 token，注册完直接用同一份凭证登录，少一步手工输入
      await login({ username, password: form.password });
      message.success("注册成功，已为你登录");
      navigate("/home", { replace: true });
    } catch {
      // 拦截器已提示（用户名被占用 / 手机号格式不对…）
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="wrap">
      <div className="auth-card">
        <aside className="auth-side">
          <h2>加入云东</h2>
          <p>新鲜 · 亲民 · 快捷。注册即可浏览、收藏、充值并完成一次完整体验。</p>
        </aside>

        <form className="auth-form" onSubmit={submit}>
          <h3>创建账号</h3>

          <Input
            size="large"
            placeholder="用户名（登录用，至少 3 位）"
            value={form.username}
            onChange={set("username")}
            autoComplete="username"
          />
          <Input
            size="large"
            placeholder="昵称（前台展示，可不填）"
            value={form.nickname}
            onChange={set("nickname")}
          />
          <Input.Password
            size="large"
            placeholder="密码（至少 6 位）"
            value={form.password}
            onChange={set("password")}
            autoComplete="new-password"
          />
          <Input
            size="large"
            placeholder="手机号（可选）"
            value={form.phone}
            onChange={set("phone")}
            onPressEnter={submit}
          />

          <button type="submit" className="auth-submit" disabled={busy}>
            {busy ? "注册中…" : "注册并登录"}
          </button>

          <div className="auth-foot">
            已有账号？
            <Link to="/login">去登录</Link>
          </div>
        </form>
      </div>
    </div>
  );
}
