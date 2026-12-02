import { useCallback, useEffect, useMemo, useState } from "react";
import {
  App as AntApp,
  Button,
  Card,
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
} from "antd";
import {
  CompressOutlined,
  ExpandOutlined,
  PlusOutlined,
  ReloadOutlined,
  SearchOutlined,
} from "@ant-design/icons";

import { AdminRegionApi } from "../api";
import "./regions.css";

// 层级徽标：省最重、区最轻，扫列表时先看颜色再看字
const LEVEL = {
  1: { text: "省", color: "blue" },
  2: { text: "市", color: "orange" },
  3: { text: "区", color: "default" },
};

/** 摊平成带路径的列表，给「上级」下拉和层级校验用 */
function flatten(nodes, path = [], out = []) {
  (nodes || []).forEach((n) => {
    const here = path.concat(n.name);
    out.push({ ...n, path: here.join(" / ") });
    flatten(n.children, here, out);
  });
  return out;
}

/** 有下级的节点 id，用来算「全部展开」要展开哪些行 */
function expandableIds(nodes, out = []) {
  (nodes || []).forEach((n) => {
    if ((n.children || []).length) {
      out.push(n.id);
      expandableIds(n.children, out);
    }
  });
  return out;
}

/**
 * 过滤：自己命中 -> 整枝保留；自己没命中但有下级命中 -> 只留下命中那条枝。
 * 父行必须留着，否则子行会变成没有归属的孤儿。
 *
 * 在后端做分页会把父子拆散（省在第 1 页、市在第 3 页），
 * 所以这里一次拉整棵树，搜索在前端做。区划量级几百条，扛得住。
 */
function filterTree(nodes, keyword) {
  if (!keyword) return nodes;
  const kw = keyword.toLowerCase();
  const hit = (n) =>
    (n.name || "").toLowerCase().includes(kw) || (n.code || "").includes(keyword);

  const walk = (list) =>
    list
      .map((n) => {
        const kids = walk(n.children || []);
        if (hit(n)) return { ...n, children: n.children || [] };
        if (kids.length) return { ...n, children: kids };
        return null;
      })
      .filter(Boolean);

  return walk(nodes);
}

export default function Regions() {
  const { message } = AntApp.useApp();
  const [form] = Form.useForm();

  const [tree, setTree] = useState([]);
  const [keyword, setKeyword] = useState("");
  const [loading, setLoading] = useState(false);
  const [collapsed, setCollapsed] = useState(() => new Set());

  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(null); // null = 新增
  const [saving, setSaving] = useState(false);
  const [level, setLevel] = useState(1);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setTree(await AdminRegionApi.tree());
    } catch {
      /* 拦截器已提示 */
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const rows = useMemo(() => filterTree(tree, keyword), [tree, keyword]);
  const flat = useMemo(() => flatten(rows), [rows]);

  // 统计按「过滤后的全部节点」算，不按「渲染出来的行」算 ——
  // 否则一折叠，省 34 / 市 91 / 区 442 就变成 省 34 / 市 0 / 区 0，看着像数据丢了
  const levels = useMemo(() => {
    const acc = { 1: 0, 2: 0, 3: 0 };
    flat.forEach((n) => (acc[n.level] = (acc[n.level] || 0) + 1));
    return acc;
  }, [flat]);

  // 搜索时不认折叠状态：命中结果必须能看见
  const openIds = useMemo(() => expandableIds(rows), [rows]);
  const expandedRowKeys = useMemo(
    () => (keyword ? openIds : openIds.filter((id) => !collapsed.has(id))),
    [keyword, openIds, collapsed]
  );

  const allCollapsed = openIds.length > 0 && openIds.every((id) => collapsed.has(id));

  function toggleCollapse() {
    setCollapsed(allCollapsed ? new Set() : new Set(openIds));
  }

  function onExpand(expanded, record) {
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (expanded) next.delete(record.id);
      else next.add(record.id);
      return next;
    });
  }

  /** 上级候选：只给「层级比自己小」的区划，前端先筛一遍，别让人提交完再看后端报错 */
  function parentOptions(curLevel) {
    return flat
      .filter((n) => n.level < curLevel && n.id !== (editing && editing.id))
      .map((n) => ({ value: n.id, label: n.path }));
  }

  function openCreate(parent = null) {
    setEditing(null);
    form.resetFields();
    if (parent) {
      // 默认「跟兄弟同级」：北京市下面已经有区了，再点「加下级」不该默认成市；
      // 没有兄弟时退回「往下深一层」
      const siblings = parent.children || [];
      const guess = siblings.length
        ? Math.max(...siblings.map((s) => s.level))
        : parent.level + 1;
      const lv = Math.min(guess, 3);
      setLevel(lv);
      form.setFieldsValue({
        level: lv,
        parent_id: parent.id,
        is_enabled: true,
        sort: undefined,
      });
    } else {
      setLevel(1);
      form.setFieldsValue({ level: 1, is_enabled: true });
    }
    setOpen(true);
  }

  function openEdit(row) {
    setEditing(row);
    form.resetFields();
    setLevel(row.level);
    form.setFieldsValue({
      name: row.name,
      level: row.level,
      parent_id: row.parent_id || undefined,
      code: row.code || "",
      sort: row.sort,
      is_enabled: row.is_enabled,
    });
    setOpen(true);
  }

  function onLevelChange(v) {
    setLevel(v);
    // 省级没有上级，切过去就把已选的上父级清掉，免得表单里留个被忽略的值
    if (v === 1) form.setFieldsValue({ parent_id: undefined });
    const cur = form.getFieldValue("parent_id");
    if (cur && !parentOptions(v).some((o) => o.value === cur)) {
      form.setFieldsValue({ parent_id: undefined });
    }
  }

  async function submit() {
    const v = await form.validateFields();
    const parentId = v.level === 1 ? null : v.parent_id || null;
    if (v.level > 1 && !parentId) {
      message.error("请选择上级区划");
      return;
    }
    setSaving(true);
    try {
      const payload = {
        name: v.name.trim(),
        level: v.level,
        parent_id: parentId, // 省级传 null
        code: (v.code || "").trim() || null,
        is_enabled: v.is_enabled,
      };
      if (v.sort !== undefined && v.sort !== null) payload.sort = v.sort;

      if (editing) await AdminRegionApi.update(editing.id, payload);
      else await AdminRegionApi.create(payload);

      message.success(editing ? `已更新：${payload.name}` : `已新增：${payload.name}`);
      // 新增/移动后把上级展开，否则刚保存那条可能藏在折叠里
      if (parentId) {
        setCollapsed((prev) => {
          const next = new Set(prev);
          next.delete(parentId);
          return next;
        });
      }
      setOpen(false);
      load();
    } catch {
      /* 重名、代码重复等由拦截器提示 */
    } finally {
      setSaving(false);
    }
  }

  async function remove(row) {
    try {
      await AdminRegionApi.remove(row.id);
      message.success(`已删除：${row.name}`);
      load();
    } catch {
      /* 有下级时后端 400，拦截器已提示 */
    }
  }

  return (
    <>
      <Card
        styles={{ body: { padding: 0 } }}
        title={
          <Space size={8}>
            <span>省市区</span>
            <Tag style={{ fontWeight: 400 }}>
              共 {flat.length} 条　省 {levels[1]} / 市 {levels[2]} / 区 {levels[3]}
            </Tag>
          </Space>
        }
        extra={
          <Space size={8}>
            <Input
              allowClear
              size="small"
              style={{ width: 220 }}
              placeholder="搜索名称或区划代码"
              prefix={<SearchOutlined />}
              value={keyword}
              onChange={(e) => setKeyword(e.target.value)}
            />
            <Tooltip title={allCollapsed ? "展开所有省/市" : "收起所有省/市"}>
              <Button
                size="small"
                icon={allCollapsed ? <ExpandOutlined /> : <CompressOutlined />}
                onClick={toggleCollapse}
              >
                {allCollapsed ? "全部展开" : "全部收起"}
              </Button>
            </Tooltip>
            <Button size="small" icon={<ReloadOutlined />} onClick={load}>
              刷新
            </Button>
            <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => openCreate()}>
              新增区划
            </Button>
          </Space>
        }
      >
        <Table
          rowKey="id"
          size="small"
          loading={loading}
          dataSource={rows}
          pagination={false}
          expandable={{
            expandedRowKeys,
            onExpand,
            // 没有下级的行不给那个展不开的箭头
            rowExpandable: (row) => (row.children || []).length > 0,
          }}
          scroll={{ y: "calc(100vh - 260px)" }}
          columns={[
            {
              title: "名称",
              dataIndex: "name",
              render: (v, row) => (
                <Space size={6}>
                  <span>{v}</span>
                  <Tag color={LEVEL[row.level]?.color}>{LEVEL[row.level]?.text || row.level}</Tag>
                  {row.code && <span className="reg-code num">{row.code}</span>}
                  {(row.children || []).length > 0 && (
                    <span className="muted reg-count">{row.children.length} 个下级</span>
                  )}
                  {!row.is_enabled && <Tag color="default">已停用</Tag>}
                </Space>
              ),
            },
            {
              title: "上级",
              dataIndex: "parent_name",
              width: 180,
              render: (v) => v || <span className="muted">—</span>,
            },
            {
              title: "排序",
              dataIndex: "sort",
              width: 70,
              align: "right",
              render: (v) => <span className="num muted">{v}</span>,
            },
            {
              title: "启用",
              dataIndex: "is_enabled",
              width: 88,
              render: (v) => (
                <Tag color={v ? "success" : "default"}>{v ? "是" : "否"}</Tag>
              ),
            },
            {
              title: "操作",
              width: 190,
              align: "right",
              render: (_, row) => (
                <Space size={4}>
                  {row.level < 3 && (
                    <Button type="link" size="small" onClick={() => openCreate(row)}>
                      加下级
                    </Button>
                  )}
                  <Button type="link" size="small" onClick={() => openEdit(row)}>
                    编辑
                  </Button>
                  <Popconfirm
                    title={`确定删除「${row.name}」？`}
                    description={
                      (row.children || []).length
                        ? `下面还有 ${row.children.length} 个下级，删除前要先把它们删掉或移走`
                        : "删掉后收货地址里还写着这个名字，但后台再也选不到了"
                    }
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
        title={editing ? "编辑区划" : "新增区划"}
        onCancel={() => setOpen(false)}
        onOk={submit}
        confirmLoading={saving}
        okText="确定"
        cancelText="取消"
        width={520}
        destroyOnClose
      >
        <Form form={form} layout="vertical" requiredMark={false} style={{ marginTop: 12 }}>
          <Form.Item
            name="name"
            label="名称"
            rules={[{ required: true, whitespace: true, message: "区划名不能为空" }]}
          >
            <Input placeholder="例如：安徽省 / 马鞍山市 / 雨山区" maxLength={50} />
          </Form.Item>

          <Form.Item name="level" label="层级" rules={[{ required: true }]}>
            <Segmented
              block
              onChange={onLevelChange}
              options={[
                { value: 1, label: "省" },
                { value: 2, label: "市" },
                { value: 3, label: "区" },
              ]}
            />
          </Form.Item>

          <Form.Item
            name="parent_id"
            label="上级区划"
            extra={
              level === 1
                ? "省级不需要上级"
                : level === 2
                ? "市级必须挂在省级下面"
                : "区级挂在市级下面；直辖市的区可以直接挂省级"
            }
          >
            <Select
              allowClear
              showSearch
              optionFilterProp="label"
              disabled={level === 1}
              placeholder={level === 1 ? "省级不需要上级" : "不选 = 省级"}
              options={parentOptions(level)}
            />
          </Form.Item>

          <Space size={12} style={{ display: "flex" }}>
            <Form.Item
              name="code"
              label="行政区划代码"
              style={{ flex: 1 }}
              rules={[
                { pattern: /^\d*$/, message: "只能是数字" },
                { max: 12, message: "最多 12 位" },
              ]}
              extra="可空，填了必须唯一"
            >
              <Input placeholder="如 340000" maxLength={12} />
            </Form.Item>
            <Form.Item name="sort" label="排序" style={{ width: 130 }} extra="留空 = 排到最后">
              <InputNumber min={0} max={9999} style={{ width: "100%" }} placeholder="自动" />
            </Form.Item>
            <Form.Item name="is_enabled" label="启用" valuePropName="checked" style={{ width: 80 }}>
              <Switch checkedChildren="启" unCheckedChildren="停" />
            </Form.Item>
          </Space>

          {level === 3 && (
            <div className="page-tip">
              直辖市（北京 / 天津 / 上海 / 重庆）的区没有「市」这一层：
              层级选「区」、上级选直辖市，直接挂在省级下面即可。
            </div>
          )}
        </Form>
      </Modal>
    </>
  );
}
