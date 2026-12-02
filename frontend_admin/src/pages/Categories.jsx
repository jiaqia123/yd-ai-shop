import { useCallback, useEffect, useMemo, useState } from "react";
import {
  App as AntApp,
  Avatar,
  Button,
  Card,
  Empty,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Segmented,
  Select,
  Space,
  Switch,
  Table,
  Tag,
  Tooltip,
  Upload,
} from "antd";
import {
  DownOutlined,
  PlusOutlined,
  ReloadOutlined,
  SearchOutlined,
  UpOutlined,
  UploadOutlined,
} from "@ant-design/icons";

import { AdminCategoryApi, UploadApi } from "../api";
import { firstChar } from "../utils/format";

/** 保留匹配节点及其祖先链；父级命中时整枝保留，否则子级命中也会把父级带出来 */
function filterTree(nodes, pred) {
  const out = [];
  for (const n of nodes) {
    const kids = n.children || [];
    if (pred(n)) {
      out.push({ ...n, children: kids });
    } else {
      const kept = filterTree(kids, pred);
      if (kept.length) out.push({ ...n, children: kept });
    }
  }
  return out;
}

/** 收集所有一级节点 id，用来"全部展开" */
function topIds(nodes) {
  return nodes.map((n) => n.id);
}

export default function Categories() {
  const { message } = AntApp.useApp();
  const [form] = Form.useForm();

  const [tree, setTree] = useState([]);
  const [loading, setLoading] = useState(false);
  const [keyword, setKeyword] = useState("");
  const [enabledFilter, setEnabledFilter] = useState("all");
  const [expanded, setExpanded] = useState([]);

  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(null);
  const [parent, setParent] = useState(null); // 新增二级时固定父级
  const [iconUrl, setIconUrl] = useState("");
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await AdminCategoryApi.tree();
      setTree(res);
      setExpanded(topIds(res));
    } catch {
      /* 拦截器已提示 */
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  // 搜索和状态筛选都在前端做：一次拉整棵树（几十个节点），
  // 过滤后还能保持树形；走后端分页会把父子拆散，反而不像树
  const shown = useMemo(() => {
    const kw = keyword.trim().toLowerCase();
    return filterTree(tree, (n) => {
      const hitKw =
        !kw ||
        n.name.toLowerCase().includes(kw) ||
        (n.filter_attrs || []).some((a) => a.name.toLowerCase().includes(kw));
      const hitEnabled =
        enabledFilter === "all" ||
        (enabledFilter === "on" ? n.is_enabled : !n.is_enabled);
      return hitKw && hitEnabled;
    });
  }, [tree, keyword, enabledFilter]);

  const totalNodes = useMemo(() => {
    const walk = (nodes) => nodes.reduce((s, n) => s + 1 + walk(n.children || []), 0);
    return walk(tree);
  }, [tree]);

  const shownCount = useMemo(() => {
    const walk = (nodes) => nodes.reduce((s, n) => s + 1 + walk(n.children || []), 0);
    return walk(shown);
  }, [shown]);

  // 搜索时自动展开，否则搜到了也看不见（都折叠着）
  useEffect(() => {
    if (keyword.trim() || enabledFilter !== "all") setExpanded(topIds(tree));
  }, [keyword, enabledFilter, tree]);

  function openCreateTop() {
    setEditing(null);
    setParent(null);
    setIconUrl("");
    form.setFieldsValue({ name: "", sort: undefined, is_enabled: true, filter_attrs: [] });
    setOpen(true);
  }

  function openCreateChild(row) {
    setEditing(null);
    setParent(row);
    setIconUrl("");
    form.setFieldsValue({ name: "", sort: undefined, is_enabled: true, filter_attrs: [] });
    setOpen(true);
  }

  function openEdit(row) {
    setEditing(row);
    setParent(row.parent_id ? { id: row.parent_id, name: row.parent_name } : null);
    setIconUrl(row.image_url || "");
    form.setFieldsValue({
      name: row.name,
      sort: row.sort,
      is_enabled: row.is_enabled,
      filter_attrs: (row.filter_attrs || []).map((a) => ({ name: a.name, options: a.options })),
    });
    setOpen(true);
  }

  async function submit() {
    const v = await form.validateFields();
    const isChild = editing ? editing.level === 2 : !!parent;

    // 一级分类不许配筛选属性：前台只有二级做筛选，配了也永远不显示
    const filterAttrs = isChild
      ? (v.filter_attrs || [])
          .filter((a) => a && (a.name || "").trim())
          .map((a) => ({ name: a.name.trim(), options: a.options || [] }))
      : null;

    const payload = {
      name: v.name,
      image_url: iconUrl || null,
      is_enabled: v.is_enabled,
      filter_attrs: filterAttrs,
    };
    if (v.sort !== undefined && v.sort !== null) payload.sort = v.sort;

    setSaving(true);
    try {
      if (editing) {
        await AdminCategoryApi.update(editing.id, payload);
        message.success("已保存");
      } else {
        await AdminCategoryApi.create({ ...payload, parent_id: parent ? parent.id : null });
        message.success("已新增");
        if (parent) setExpanded((prev) => [...new Set([...prev, parent.id])]);
      }
      setOpen(false);
      load();
    } catch {
      /* 校验或接口错误，弹窗保持打开 */
    } finally {
      setSaving(false);
    }
  }

  async function toggle(row, next) {
    try {
      await AdminCategoryApi.update(row.id, { is_enabled: next });
      load();
    } catch {
      load();
    }
  }

  async function remove(row) {
    try {
      await AdminCategoryApi.remove(row.id);
      message.success("已删除");
      load();
    } catch {
      // 有子分类时后端会拒绝（不级联删除）
    }
  }

  const isChild = editing ? editing.level === 2 : !!parent;

  return (
    <>
      <Card
        styles={{ body: { padding: 0 } }}
        title={
          <Space size={8}>
            <span>分类管理</span>
            <Tag style={{ fontWeight: 400 }}>
              {shownCount === totalNodes ? `${totalNodes} 个` : `${shownCount} / ${totalNodes} 个`}
            </Tag>
          </Space>
        }
        extra={
          <Space size={8}>
            <Input
              allowClear
              size="small"
              style={{ width: 190 }}
              placeholder="分类名 / 属性名"
              prefix={<SearchOutlined />}
              value={keyword}
              onChange={(e) => setKeyword(e.target.value)}
            />
            <Segmented
              size="small"
              value={enabledFilter}
              onChange={setEnabledFilter}
              options={[
                { label: "全部", value: "all" },
                { label: "启用", value: "on" },
                { label: "停用", value: "off" },
              ]}
            />
            <Button
              size="small"
              icon={expanded.length ? <UpOutlined /> : <DownOutlined />}
              onClick={() => setExpanded(expanded.length ? [] : topIds(tree))}
            >
              {expanded.length ? "全部收起" : "全部展开"}
            </Button>
            <Button size="small" icon={<ReloadOutlined />} onClick={load}>
              刷新
            </Button>
            <Button size="small" type="primary" icon={<PlusOutlined />} onClick={openCreateTop}>
              新增一级分类
            </Button>
          </Space>
        }
      >
        <Table
          rowKey="id"
          size="small"
          loading={loading}
          dataSource={shown}
          pagination={false}
          expandable={{
            expandedRowKeys: expanded,
            onExpandedRowsChange: setExpanded,
            childrenColumnName: "children",
            // 二级分类的 children 是空数组，不关掉的话每行前面都会顶一个展不开的 "+"
            rowExpandable: (row) => (row.children || []).length > 0,
          }}
          locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="没有匹配的分类" /> }}
          columns={[
            {
              title: "分类",
              dataIndex: "name",
              render: (v, row) => (
                <Space size={8}>
                  <Avatar
                    size={26}
                    shape="square"
                    src={row.image_url || undefined}
                    style={{ background: row.level === 1 ? "#ff6b35" : "#f2f3f5", color: row.level === 1 ? "#fff" : "#646a73", fontSize: 12 }}
                  >
                    {row.image_url ? null : firstChar(v)}
                  </Avatar>
                  <span style={{ fontWeight: row.level === 1 ? 500 : 400 }}>{v}</span>
                  {row.level === 1 ? <Tag color="orange">一级</Tag> : <Tag>二级</Tag>}
                </Space>
              ),
            },
            {
              title: "上级",
              width: 130,
              render: (_, row) => row.parent_name || <span className="muted">—</span>,
            },
            {
              title: "筛选属性",
              width: 300,
              render: (_, row) => {
                if (row.level === 1) return <span className="muted">一级不参与筛选</span>;
                const attrs = row.filter_attrs || [];
                if (!attrs.length) return <span className="muted">未配置</span>;
                return (
                  <Tooltip
                    title={attrs
                      .map((a) => `${a.name}：${(a.options || []).join(" / ") || "（未设值）"}`)
                      .join("；")}
                  >
                    <Space size={4} wrap>
                      {attrs.map((a) => (
                        <Tag key={a.name} color="default" style={{ marginInlineEnd: 0 }}>
                          {a.name}
                        </Tag>
                      ))}
                    </Space>
                  </Tooltip>
                );
              },
            },
            {
              title: "排序",
              dataIndex: "sort",
              width: 70,
              align: "right",
              render: (v) => <span className="num muted">{v}</span>,
            },
            {
              title: "状态",
              dataIndex: "is_enabled",
              width: 80,
              render: (v, row) => (
                <Tooltip title={v ? "点击停用" : "点击启用"}>
                  <Switch size="small" checked={v} onChange={(next) => toggle(row, next)} />
                </Tooltip>
              ),
            },
            {
              title: "操作",
              width: 190,
              align: "right",
              render: (_, row) => (
                <Space size={2}>
                  {row.level === 1 && (
                    <Button type="link" size="small" onClick={() => openCreateChild(row)}>
                      加下级
                    </Button>
                  )}
                  <Button type="link" size="small" onClick={() => openEdit(row)}>
                    编辑
                  </Button>
                  <Popconfirm
                    title="确定删除这个分类？"
                    description={row.level === 1 ? "下面还有二级分类时不允许删除" : "删除后不可恢复"}
                    okText="删除"
                    okButtonProps={{ danger: true }}
                    cancelText="取消"
                    onConfirm={() => remove(row)}
                  >
                    <Button type="link" size="small" danger>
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
        title={
          editing
            ? `编辑分类 · ${editing.name}`
            : parent
            ? `新增二级分类 · ${parent.name} 下`
            : "新增一级分类"
        }
        onCancel={() => setOpen(false)}
        onOk={submit}
        confirmLoading={saving}
        okText={editing ? "保存" : "创建"}
        cancelText="取消"
        width={560}
        destroyOnClose
      >
        <Form form={form} layout="vertical" requiredMark={false} style={{ marginTop: 12 }}>
          <div style={{ display: "flex", gap: 14 }}>
            <Upload
              showUploadList={false}
              accept="image/*"
              customRequest={async ({ file, onSuccess, onError }) => {
                try {
                  const res = await UploadApi.category(file);
                  setIconUrl(res.url);
                  onSuccess(res);
                } catch (e) {
                  onError(e);
                }
              }}
            >
              <div style={{ cursor: "pointer", textAlign: "center", width: 76 }}>
                <Avatar
                  size={56}
                  shape="square"
                  src={iconUrl || undefined}
                  style={{ background: "#f2f3f5", color: "#646a73", fontSize: 20 }}
                >
                  {iconUrl ? null : <UploadOutlined />}
                </Avatar>
                <div style={{ fontSize: 12, color: "#8f959e", marginTop: 4 }}>图标</div>
              </div>
            </Upload>

            <div style={{ flex: 1 }}>
              <Form.Item
                name="name"
                label="分类名"
                rules={[{ required: true, message: "请输入分类名" }, { max: 50 }]}
              >
                <Input placeholder="同一父级下不能重名" maxLength={50} />
              </Form.Item>
              <Space size={12} style={{ display: "flex" }}>
                <Form.Item name="sort" label="排序（留空=排最后）" style={{ flex: 1, marginBottom: 0 }}>
                  <InputNumber min={0} max={9999} style={{ width: "100%" }} placeholder="越小越靠前" />
                </Form.Item>
                <Form.Item name="is_enabled" label="启用" valuePropName="checked" style={{ marginBottom: 0 }}>
                  <Switch checkedChildren="开" unCheckedChildren="关" />
                </Form.Item>
              </Space>
            </div>
          </div>

          {isChild ? (
            <Form.List name="filter_attrs">
              {(fields, { add, remove: removeField }) => (
                <div style={{ marginTop: 6 }}>
                  <div style={{ fontSize: 13, marginBottom: 6 }}>
                    筛选属性
                    <span className="page-tip" style={{ marginInlineStart: 8 }}>
                      前台筛选条按这些维度出选项，值可以用回车连续添加
                    </span>
                  </div>
                  {fields.map((field) => (
                    <Space key={field.key} align="baseline" style={{ display: "flex", marginBottom: 8 }}>
                      <Form.Item
                        name={[field.name, "name"]}
                        rules={[{ required: true, message: "属性名必填" }]}
                        style={{ marginBottom: 0, width: 110 }}
                      >
                        <Input placeholder="颜色" maxLength={20} />
                      </Form.Item>
                      <Form.Item name={[field.name, "options"]} style={{ marginBottom: 0, flex: 1 }}>
                        <SelectTags />
                      </Form.Item>
                      <Button type="text" danger size="small" onClick={() => removeField(field.name)}>
                        删除
                      </Button>
                    </Space>
                  ))}
                  <Button size="small" type="dashed" icon={<PlusOutlined />} onClick={() => add({ name: "", options: [] })}>
                    添加属性
                  </Button>
                </div>
              )}
            </Form.List>
          ) : (
            <div className="page-tip" style={{ marginTop: 8 }}>
              一级分类不配筛选属性 —— 前台只有二级分类做筛选，配了也不会显示。
            </div>
          )}
        </Form>
      </Modal>
    </>
  );
}

/** 可选值：tags 模式，回车或逗号分隔都能加一个值 */
function SelectTags({ value, onChange }) {
  return (
    <Select
      mode="tags"
      value={value || []}
      onChange={onChange}
      tokenSeparators={[",", "，"]}
      placeholder="输入后回车添加，如 黑 / 白 / 灰"
      style={{ width: "100%" }}
    />
  );
}
