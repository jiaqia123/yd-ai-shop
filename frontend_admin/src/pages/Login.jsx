import { useEffect, useState } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { Alert, App as AntApp, Button, Card, Form, Input, Typography } from "antd";
import { LockOutlined, UserOutlined } from "@ant-design/icons";

import { useAuth } from "../auth/AuthContext";
import "./login.css";

export default function Login() {
  const { user, login, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [params] = useSearchParams();
  const { message } = AntApp.useApp();
  const [form] = Form.useForm();
  // 被守卫踢回来的普通账号。两个前端同源，共用同一份 localStorage 的 yd_token/yd_user，
  // 所以「在前台逛过商城」和「在后台挂着普通账号」是同一件事 —— 不说明白，
  // 用户只会看到一个干净的登录框，以为后台坏了或者变成了普通用户界面。
  const [stranger, setStranger] = useState(null);

  // 已登录的管理员不用再看登录框
  useEffect(() => {
    if (user && user.role === "admin") {
      navigate(location.state?.from || "/dashboard", { replace: true });
    }
  }, [user, navigate, location.state]);

  // token 过期跳回来时给一句提示，否则用户不知道为什么被踢
  useEffect(() => {
    if (params.get("expired")) message.warning("登录状态已过期，请重新登录");
  }, [params, message]);

  // 挂着的账号不是管理员：常驻提示 + 一键退出。
  // 用 toast 不够 —— 3 秒后消失，用户回来只看到登录框，问题就等于没解释。
  useEffect(() => {
    if (user && user.role !== "admin") setStranger(user);
  }, [user]);

  function handleLogoutPressed() {
    logout();
    setStranger(null);
    form.resetFields();
  }

  async function onFinish(values) {
    const me = await login({
      username: values.username.trim(),
      password: values.password,
    });
    if (me.role !== "admin") {
      message.error("当前账号不是管理员，无法进入后台");
      return;
    }
    setStranger(null);
    message.success(`欢迎回来，${me.nickname || me.username}`);
    navigate(location.state?.from || "/dashboard", { replace: true });
  }

  return (
    <div className="login-wrap">
      <Card className="login-card" bordered={false}>
        <div className="login-brand">
          <div className="login-logo">云</div>
          <h1>云东AI购</h1>
          <p>运营后台 · 仅管理员可进</p>
        </div>

        {stranger && (
          <Alert
            type="warning"
            showIcon
            style={{ marginBottom: 18 }}
            message={`当前登录的是普通账号「${stranger.nickname || stranger.username}」`}
            description={
              <div>
                <div style={{ marginBottom: 8 }}>
                  后台和商城共用同一份登录状态，请先用管理员账号登录。
                </div>
                <Button size="small" onClick={handleLogoutPressed}>
                  退出该账号
                </Button>
              </div>
            }
          />
        )}

        <Form form={form} layout="vertical" requiredMark={false} onFinish={onFinish} size="large">
          <Form.Item
            name="username"
            label="用户名"
            rules={[{ required: true, message: "请输入用户名" }]}
          >
            <Input prefix={<UserOutlined />} placeholder="请输入用户名" autoComplete="username" />
          </Form.Item>
          <Form.Item
            name="password"
            label="密码"
            rules={[{ required: true, message: "请输入密码" }]}
          >
            <Input.Password
              prefix={<LockOutlined />}
              placeholder="请输入密码"
              autoComplete="current-password"
            />
          </Form.Item>
          <Form.Item style={{ marginBottom: 12 }}>
            <Button type="primary" htmlType="submit" block>
              登 录
            </Button>
          </Form.Item>
        </Form>

        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          演示管理员：<b>admin</b> / <b>admin123</b>
        </Typography.Text>
      </Card>
    </div>
  );
}
