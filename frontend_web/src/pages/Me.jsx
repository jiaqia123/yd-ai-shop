import { Avatar, Card, Descriptions, Empty, Tag } from "antd";
import { MailOutlined, MobileOutlined, WalletOutlined } from "@ant-design/icons";

import { useAuth } from "../auth/AuthContext";

/** 取昵称首字做头像占位 */
function firstChar(name) {
  return String(name || "?").trim().charAt(0).toUpperCase();
}

/**
 * 个人中心（骨架版）
 * 这一版只读：把 /auth/me 校准过的用户资料摊开给人看。
 * 下一轮补：改昵称/头像/手机号（POST /users/me/update）、改密码、我的订单。
 */
export default function Me() {
  const { user } = useAuth();

  if (!user) return <Empty description="还没登录" />;

  return (
    <div className="wrap">
      <Card size="small" title="个人中心">
        <div style={{ display: "flex", alignItems: "center", gap: 14, marginBottom: 16 }}>
          <Avatar
            size={56}
            src={user.avatar_url || undefined}
            style={{ background: "var(--brand)", fontSize: 22 }}
          >
            {firstChar(user.nickname || user.username)}
          </Avatar>
          <div>
            <div style={{ fontSize: 16, fontWeight: 600 }}>
              {user.nickname || user.username}
              {user.role === "admin" && (
                <Tag color="blue" style={{ marginInlineStart: 8 }}>
                  管理员
                </Tag>
              )}
            </div>
            <div className="muted">@{user.username}</div>
          </div>
        </div>

        <Descriptions
          size="small"
          column={2}
          bordered
          // 「账户余额」四个字在 88px 里会被折成两行，给到 96 并禁止换行
          labelStyle={{ width: 96, whiteSpace: "nowrap" }}
        >
          <Descriptions.Item label="手机号">
            {user.phone ? (
              <span className="num">
                <MobileOutlined /> {user.phone}
              </span>
            ) : (
              <span className="muted">未绑定</span>
            )}
          </Descriptions.Item>
          <Descriptions.Item label="邮箱">
            <span className="muted">
              <MailOutlined /> 还没做（后端没有这个字段）
            </span>
          </Descriptions.Item>
          <Descriptions.Item label="账户余额" span={2}>
            <b className="num">
              <WalletOutlined /> ¥{Number(user.balance || 0).toFixed(2)}
            </b>
          </Descriptions.Item>
        </Descriptions>

        <div className="page-tip" style={{ marginTop: 12 }}>
          改昵称 / 换头像 / 改手机号走 <code>POST /users/me/update</code>，和我的订单一起放到下一轮。
        </div>
      </Card>
    </div>
  );
}
