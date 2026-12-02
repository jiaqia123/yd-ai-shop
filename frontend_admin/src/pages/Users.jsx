import { useCallback, useEffect, useState } from "react";
import {
  App as AntApp,
  Avatar,
  Button,
  Card,
  Form,
  Input,
  Modal,
  Popconfirm,
  Select,
  Space,
  Switch,
  Table,
  Tag,
  Tooltip,
  Upload,
} from "antd";
import { PlusOutlined, ReloadOutlined, SearchOutlined, UploadOutlined } from "@ant-design/icons";

import { AdminUserApi, UploadApi } from "../api";
import { useAuth } from "../auth/AuthContext";
import { firstChar, fmtTime, money, ROLE_LABEL } from "../utils/format";

export default function Users() {
  const { user: me } = useAuth();
  const { message } = AntApp.useApp();
  const [form] = Form.useForm();

  const [rows, setRows] = useState([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [limit, setLimit] = useState(10);
  const [keyword, setKeyword] = useState("");
  const [role, setRole] = useState(undefined);
  const [enabled, setEnabled] = useState(undefined);
  const [loading, setLoading] = useState(false);

  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(null);
  const [avatarUrl, setAvatarUrl] = useState("");
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await AdminUserApi.list({
        page,
        limit,
        keyword,
        role,
        is_enabled: enabled === undefined ? undefined : enabled,
      });
      setRows(res.items);
      setTotal(res.total);
    } catch {
      // 错误提示已经由拦截器弹过
    } finally {
      setLoading(false);
    }
  }, [page, limit, keyword, role, enabled]);

  useEffect(() => {
    load();
  }, [load]);

  function openCreate() {
    setEditing(null);
    setAvatarUrl("");
    form.setFieldsValue({
      username: "",
      password: "",
      nickname: "",
      phone: "",
      role: "user",
      balance: 0,
      is_enabled: true,
    });
    setOpen(true);
  }

  function openEdit(row) {
    setEditing(row);
    setAvatarUrl(row.avatar_url || "");
    form.setFieldsValue({
      username: row.username,
      password: "",
      nickname: row.nickname || "",
      phone: row.phone || "",
      role: row.role,
      balance: row.balance,
      is_enabled: row.is_enabled,
    });
    setOpen(true);
  }

  async function submit() {
    const v = await form.validateFields();
    setSaving(true);
    try {
      const payload = {
        nickname: v.nickname || "",
        phone: v.phone || "",
        avatar_url: avatarUrl || "",
        role: v.role,
        balance: v.balance,
        is_enabled: v.is_enabled,
      };
      // 密码留空表示"不修改"：后端收到 "" 会当成改密码，必须整条剔除
      if (v.password) payload.password = v.password;

      if (editing) {
        await AdminUserApi.update(editing.id, payload);
        message.success("已保存");
      } else {
        await AdminUserApi.create({ ...payload, username: v.username, password: v.password });
        message.success("已创建");
      }
      setOpen(false);
      load();
    } catch {
      // 校验失败或接口报错，保持弹窗开着让用户改
    } finally {
      setSaving(false);
    }
  }

  async function toggleEnabled(row, next) {
    try {
      await AdminUserApi.update(row.id, { is_enabled: next });
      message.success(next ? "已启用" : "已冻结");
      load();
    } catch {
      load();
    }
  }

  async function remove(row) {
    try {
      await AdminUserApi.remove(row.id);
      message.success("已删除");
      // 删掉当页最后一条时回退一页，否则会停在空页
      if (rows.length === 1 && page > 1) setPage(page - 1);
      else load();
    } catch {
      // 后端会拦：不能删自己、不能删最后一个管理员
    }
  }

  const isSelf = (row) => row.id === me?.id;

  return (
    <>
      <Card
        styles={{ body: { padding: 0 } }}
        title={
          <Space size={8}>
            <span>用户管理</span>
            <Tag color="default" style={{ fontWeight: 400 }}>
              共 {total} 人
            </Tag>
          </Space>
        }
        extra={
          <Space size={8}>
            <Input
              allowClear
              size="small"
              style={{ width: 180 }}
              placeholder="用户名 / 昵称 / 手机号"
              prefix={<SearchOutlined />}
              value={keyword}
              onChange={(e) => {
                setKeyword(e.target.value);
                setPage(1);
              }}
            />
            <Select
              allowClear
              size="small"
              style={{ width: 110 }}
              placeholder="全部角色"
              value={role}
              onChange={(v) => {
                setRole(v);
                setPage(1);
              }}
              options={[
                { value: "admin", label: "管理员" },
                { value: "user", label: "普通用户" },
              ]}
            />
            <Select
              allowClear
              size="small"
              style={{ width: 110 }}
              placeholder="全部状态"
              value={enabled}
              onChange={(v) => {
                setEnabled(v);
                setPage(1);
              }}
              options={[
                { value: true, label: "已启用" },
                { value: false, label: "已冻结" },
              ]}
            />
            <Button size="small" icon={<ReloadOutlined />} onClick={load}>
              刷新
            </Button>
            <Button size="small" type="primary" icon={<PlusOutlined />} onClick={openCreate}>
              新增用户
            </Button>
          </Space>
        }
      >
        <Table
          rowKey="id"
          size="small"
          loading={loading}
          dataSource={rows}
          pagination={{
            current: page,
            pageSize: limit,
            total,
            size: "small",
            showSizeChanger: true,
            showTotal: (t) => `共 ${t} 条`,
            onChange: (p, s) => {
              setPage(p);
              setLimit(s);
            },
          }}
          columns={[
            {
              title: "用户",
              dataIndex: "username",
              render: (_, row) => (
                <Space size={8}>
                  <Avatar size={28} src={row.avatar_url || undefined} style={{ background: row.role === "admin" ? "#ff6b35" : "#8f959e" }}>
                    {firstChar(row.nickname || row.username)}
                  </Avatar>
                  <div style={{ lineHeight: 1.35 }}>
                    <div>
                      {row.nickname || row.username}
                      {isSelf(row) && (
                        <Tag color="orange" style={{ marginInlineStart: 6, transform: "scale(0.85)" }}>
                          自己
                        </Tag>
                      )}
                    </div>
                    <div className="muted" style={{ fontSize: 12 }}>
                      @{row.username}
                    </div>
                  </div>
                </Space>
              ),
            },
            { title: "手机号", dataIndex: "phone", width: 130, render: (v) => v || <span className="muted">—</span> },
            {
              title: "角色",
              dataIndex: "role",
              width: 100,
              render: (v) => <Tag color={v === "admin" ? "orange" : "default"}>{ROLE_LABEL[v] || v}</Tag>,
            },
            {
              title: "余额",
              dataIndex: "balance",
              width: 100,
              align: "right",
              render: (v) => <span className="num">¥{money(v)}</span>,
            },
            {
              title: "状态",
              dataIndex: "is_enabled",
              width: 90,
              render: (v, row) => (
                <Tooltip title={isSelf(row) ? "不能冻结自己" : v ? "点击冻结" : "点击启用"}>
                  <Switch
                    size="small"
                    checked={v}
                    disabled={isSelf(row)}
                    onChange={(next) => toggleEnabled(row, next)}
                  />
                </Tooltip>
              ),
            },
            {
              title: "注册时间",
              dataIndex: "created_at",
              width: 150,
              render: (v) => <span className="muted num">{fmtTime(v)}</span>,
            },
            {
              title: "操作",
              width: 120,
              align: "right",
              render: (_, row) => (
                <Space size={2}>
                  <Button type="link" size="small" onClick={() => openEdit(row)}>
                    编辑
                  </Button>
                  <Popconfirm
                    title="确定删除这个用户？"
                    description="删除后不可恢复"
                    okText="删除"
                    okButtonProps={{ danger: true }}
                    cancelText="取消"
                    disabled={isSelf(row)}
                    onConfirm={() => remove(row)}
                  >
                    <Button type="link" size="small" danger disabled={isSelf(row)}>
                      删除
                    </Button>
                  </Popconfirm>
                </Space>
              ),
            },
          ]}
        />
      </Card>

      <Modal
        open={open}
        title={editing ? `编辑用户 · ${editing.username}` : "新增用户"}
        onCancel={() => setOpen(false)}
        onOk={submit}
        confirmLoading={saving}
        okText={editing ? "保存" : "创建"}
        cancelText="取消"
        width={520}
        destroyOnClose
      >
        <Form form={form} layout="vertical" requiredMark={false} style={{ marginTop: 12 }}>
          <div style={{ display: "flex", gap: 14, alignItems: "flex-start" }}>
            <Upload
              showUploadList={false}
              accept="image/*"
              customRequest={async ({ file, onSuccess, onError }) => {
                try {
                  const res = await UploadApi.avatar(file);
                  setAvatarUrl(res.url);
                  onSuccess(res);
                } catch (e) {
                  onError(e);
                }
              }}
            >
              <div style={{ cursor: "pointer", textAlign: "center", marginTop: 22 }}>
                <Avatar size={64} src={avatarUrl || undefined} style={{ background: "#ff6b35", fontSize: 22 }}>
                  {avatarUrl ? null : firstChar(form.getFieldValue("nickname") || form.getFieldValue("username"))}
                </Avatar>
                <div style={{ fontSize: 12, color: "#8f959e", marginTop: 4 }}>
                  <UploadOutlined /> 上传头像
                </div>
              </div>
            </Upload>

            <div style={{ flex: 1, minWidth: 0 }}>
              <Form.Item name="username" label="用户名" rules={[{ required: true, message: "请输入用户名" }, { min: 3, max: 50, message: "3-50 个字符" }]}>
                <Input placeholder="登录账号，创建后不可修改" disabled={!!editing} />
              </Form.Item>
              <Form.Item
                name="password"
                label={editing ? "密码（留空不修改）" : "密码"}
                rules={editing ? [{ min: 6, max: 64, message: "6-64 位" }] : [{ required: true, message: "请输入密码" }, { min: 6, max: 64, message: "6-64 位" }]}
              >
                <Input.Password placeholder={editing ? "不填则保持原密码" : "6-64 位"} autoComplete="new-password" />
              </Form.Item>
            </div>
          </div>

          <Space size={12} style={{ display: "flex" }}>
            <Form.Item name="nickname" label="昵称" style={{ flex: 1, marginBottom: 12 }}>
              <Input placeholder="显示名，可空" maxLength={50} />
            </Form.Item>
            <Form.Item
              name="phone"
              label="手机号"
              style={{ flex: 1, marginBottom: 12 }}
              rules={[{ pattern: /^1[3-9]\d{9}$/, message: "11 位手机号" }]}
            >
              <Input placeholder="可空" maxLength={11} />
            </Form.Item>
          </Space>

          <Space size={12} style={{ display: "flex" }}>
            <Form.Item name="role" label="角色" style={{ flex: 1, marginBottom: 12 }}>
              <Select
                options={[
                  { value: "user", label: "普通用户" },
                  { value: "admin", label: "管理员" },
                ]}
              />
            </Form.Item>
            <Form.Item name="balance" label="余额（元）" style={{ flex: 1, marginBottom: 12 }}>
              <Input type="number" min={0} step="0.01" />
            </Form.Item>
            <Form.Item name="is_enabled" label="状态" valuePropName="checked" style={{ marginBottom: 12 }}>
              <Switch checkedChildren="启用" unCheckedChildren="冻结" />
            </Form.Item>
          </Space>
        </Form>
      </Modal>
    </>
  );
}
