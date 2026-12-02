import { useCallback, useEffect, useMemo, useState } from "react";
import {
  App as AntApp,
  Button,
  Card,
  Checkbox,
  Divider,
  Empty,
  Form,
  Image,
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
import { PlusOutlined, ReloadOutlined, SearchOutlined, UploadOutlined } from "@ant-design/icons";

import { AdminCategoryApi, AdminGoodsApi, UploadApi } from "../api";
import { fmtTime, money } from "../utils/format";
import "./goods.css";

/**
 * 规格组合的规范化字符串。顺序必须跟分类 filter_attrs 一致 ——
 * 后端 spec_key 就是按这个顺序拼的，顺序错了同一个 SKU 会被当成新增 + 删除，
 * 销量会被清零。
 */
function specKey(specs, attrOrder) {
  return attrOrder
    .filter((n) => specs[n])
    .map((n) => `${n}=${specs[n]}`)
    .join("|");
}

/** 按已勾选的值做笛卡尔积；一个都没勾 → 单个"不区分规格"的 SKU */
function buildSkuRows(attrOrder, selected, oldRows) {
  const groups = attrOrder
    .filter((n) => (selected[n] || []).length)
    .map((n) => selected[n].map((v) => [n, v]));

  const make = (specs) => {
    const key = specKey(specs, attrOrder);
    const old = oldRows.find((r) => r.key === key);
    return {
      key,
      specs,
      price: old ? old.price : undefined,
      stock: old ? old.stock : 0,
    };
  };

  if (!groups.length) return [make({})];

  const combos = groups.reduce(
    (acc, g) => acc.flatMap((combo) => g.map(([k, v]) => ({ ...combo, [k]: v }))),
    [{}]
  );
  return combos.map(make);
}

export default function Goods() {
  const { message } = AntApp.useApp();
  const [form] = Form.useForm();

  const [rows, setRows] = useState([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [limit, setLimit] = useState(10);
  const [keyword, setKeyword] = useState("");
  const [categoryId, setCategoryId] = useState(undefined);
  const [onSale, setOnSale] = useState("all");
  const [loading, setLoading] = useState(false);

  const [tree, setTree] = useState([]);

  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(null);
  const [coverUrl, setCoverUrl] = useState("");
  const [formCatId, setFormCatId] = useState(undefined);
  const [selected, setSelected] = useState({});
  const [skuRows, setSkuRows] = useState([]);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await AdminGoodsApi.list({
        page,
        limit,
        keyword,
        category_id: categoryId,
        is_on_sale: onSale === "all" ? undefined : onSale === "on",
      });
      setRows(res.items);
      setTotal(res.total);
    } catch {
      /* 拦截器已提示 */
    } finally {
      setLoading(false);
    }
  }, [page, limit, keyword, categoryId, onSale]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    AdminCategoryApi.tree().then(setTree).catch(() => {});
  }, []);

  // 只让选二级分类：一级只是分组标题
  const categoryOptions = useMemo(
    () =>
      tree.map((top) => ({
        label: top.name,
        options: (top.children || []).map((c) => ({ value: c.id, label: c.name })),
      })),
    [tree]
  );

  const allSecondLevel = useMemo(
    () => tree.flatMap((top) => top.children || []),
    [tree]
  );

  /** 当前表单分类的筛选属性：{属性名: [可选值]}，顺序即后端拼 spec_key 的顺序 */
  const attrMap = useMemo(() => {
    const cat = allSecondLevel.find((c) => c.id === formCatId);
    const map = {};
    (cat?.filter_attrs || []).forEach((a) => {
      map[a.name] = a.options || [];
    });
    return map;
  }, [allSecondLevel, formCatId]);

  const attrOrder = Object.keys(attrMap);

  function resetSkuState(attrs, keepSelected = {}) {
    setSelected(keepSelected);
    setSkuRows(buildSkuRows(Object.keys(attrs || {}), keepSelected, []));
  }

  function openCreate() {
    setEditing(null);
    setCoverUrl("");
    setFormCatId(undefined);
    setSelected({});
    setSkuRows([]);
    form.resetFields();
    form.setFieldsValue({ name: "", category_id: undefined, description: "", sort: 0, is_on_sale: true });
    setOpen(true);
  }

  async function openEdit(row) {
    setEditing(null);
    setOpen(true);
    form.setFieldsValue({ name: row.name, category_id: row.category_id });
    try {
      const detail = await AdminGoodsApi.detail(row.id);
      setEditing(detail);
      setCoverUrl(detail.cover_url || "");

      const cat = allSecondLevel.find((c) => c.id === detail.category_id);
      const order = (cat?.filter_attrs || []).map((a) => a.name);

      // 从现有 SKU 反推勾选状态，再按"分类属性顺序"重建整张表
      const sel = {};
      detail.skus.forEach((s) => {
        Object.entries(s.specs || {}).forEach(([k, v]) => {
          sel[k] = sel[k] || [];
          if (!sel[k].includes(v)) sel[k].push(v);
        });
      });
      setSelected(sel);
      setSkuRows(
        detail.skus.map((s) => ({
          key: specKey(s.specs || {}, order),
          specs: s.specs || {},
          price: s.price,
          stock: s.stock,
        }))
      );

      form.setFieldsValue({
        name: detail.name,
        category_id: detail.category_id,
        description: detail.description || "",
        sort: detail.sort,
        is_on_sale: detail.is_on_sale,
      });
    } catch {
      setOpen(false);
    }
  }

  function onCategoryChange(id) {
    setFormCatId(id);
    const cat = allSecondLevel.find((c) => c.id === id);
    const attrs = {};
    (cat?.filter_attrs || []).forEach((a) => {
      attrs[a.name] = a.options || [];
    });
    // 换分类等于换规格维度，已填的 SKU 全部作废（否则 spec_key 对不上）
    resetSkuState(attrs);
  }

  function onToggleValue(attrName, value, checked) {
    const next = { ...selected, [attrName]: checked ? [...(selected[attrName] || []), value] : (selected[attrName] || []).filter((v) => v !== value) };
    setSelected(next);
    setSkuRows(buildSkuRows(attrOrder, next, skuRows));
  }

  function patchSku(key, field, value) {
    setSkuRows((prev) => prev.map((r) => (r.key === key ? { ...r, [field]: value } : r)));
  }

  async function submit() {
    const v = await form.validateFields();
    if (!coverUrl) {
      message.error("请先上传商品封面");
      return;
    }
    if (!skuRows.length) {
      message.error("请至少勾选一组规格");
      return;
    }
    const bad = skuRows.find((r) => !r.price || r.price <= 0);
    if (bad) {
      message.error("每个规格都要填售价");
      return;
    }

    const payload = {
      name: v.name,
      category_id: v.category_id,
      cover_url: coverUrl,
      description: v.description || "",
      is_on_sale: v.is_on_sale,
      sort: v.sort || 0,
      skus: skuRows.map((r) => ({
        specs: r.specs,
        price: r.price,
        stock: r.stock || 0,
      })),
    };

    setSaving(true);
    try {
      if (editing) {
        await AdminGoodsApi.update(editing.id, payload);
        message.success("已保存");
      } else {
        await AdminGoodsApi.create(payload);
        message.success("已发布");
      }
      setOpen(false);
      load();
    } catch {
      /* 校验或接口错误 */
    } finally {
      setSaving(false);
    }
  }

  async function toggleSale(row, next) {
    try {
      await AdminGoodsApi.setStatus(row.id, next);
      load();
    } catch {
      load();
    }
  }

  async function remove(row) {
    try {
      await AdminGoodsApi.remove(row.id);
      message.success("已删除");
      if (rows.length === 1 && page > 1) setPage(page - 1);
      else load();
    } catch {
      /* 拦截器已提示 */
    }
  }

  const priceText = (row) =>
    row.min_price === row.max_price
      ? `¥${money(row.min_price)}`
      : `¥${money(row.min_price)} ~ ¥${money(row.max_price)}`;

  return (
    <>
      <Card
        styles={{ body: { padding: 0 } }}
        title={
          <Space size={8}>
            <span>商品管理</span>
            <Tag style={{ fontWeight: 400 }}>共 {total} 件</Tag>
          </Space>
        }
        extra={
          <Space size={8}>
            <Input
              allowClear
              size="small"
              style={{ width: 180 }}
              placeholder="商品名"
              prefix={<SearchOutlined />}
              value={keyword}
              onChange={(e) => {
                setKeyword(e.target.value);
                setPage(1);
              }}
            />
            <Select
              allowClear
              showSearch
              optionFilterProp="label"
              size="small"
              style={{ width: 150 }}
              placeholder="全部分类"
              value={categoryId}
              onChange={(v) => {
                setCategoryId(v);
                setPage(1);
              }}
              options={categoryOptions}
            />
            <Segmented
              size="small"
              value={onSale}
              onChange={(v) => {
                setOnSale(v);
                setPage(1);
              }}
              options={[
                { label: "全部", value: "all" },
                { label: "在售", value: "on" },
                { label: "下架", value: "off" },
              ]}
            />
            <Button size="small" icon={<ReloadOutlined />} onClick={load}>
              刷新
            </Button>
            <Button size="small" type="primary" icon={<PlusOutlined />} onClick={openCreate}>
              发布商品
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
            showTotal: (t) => `共 ${t} 条`,
            onChange: (p, s) => {
              setPage(p);
              setLimit(s);
            },
          }}
          columns={[
            {
              title: "商品",
              dataIndex: "name",
              render: (v, row) => (
                <Space size={10}>
                  <Image
                    src={row.cover_url || ""}
                    width={46}
                    height={46}
                    style={{ objectFit: "cover", borderRadius: 6, background: "#f2f3f5" }}
                    preview={{ mask: "查看" }}
                    fallback="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='46' height='46'%3E%3Crect width='46' height='46' fill='%23f2f3f5'/%3E%3C/svg%3E"
                  />
                  <div style={{ lineHeight: 1.45 }}>
                    <div style={{ maxWidth: 340 }} className="ellipsis-1" title={v}>
                      {v}
                    </div>
                    <div className="muted" style={{ fontSize: 12 }}>
                      {row.category_path || row.category_name}
                    </div>
                  </div>
                </Space>
              ),
            },
            {
              title: "价格",
              width: 170,
              align: "right",
              render: (_, row) => <span className="num">{priceText(row)}</span>,
            },
            {
              title: "库存",
              dataIndex: "total_stock",
              width: 90,
              align: "right",
              render: (v, row) => (
                <span className="num" style={{ color: row.is_sold_out ? "#f53f3f" : undefined }}>
                  {v}
                </span>
              ),
            },
            {
              title: "销量",
              dataIndex: "total_sales",
              width: 80,
              align: "right",
              render: (v) => <span className="num">{v}</span>,
            },
            {
              title: "SKU",
              dataIndex: "sku_count",
              width: 70,
              align: "right",
              render: (v) => <span className="num muted">{v}</span>,
            },
            {
              title: "排序",
              dataIndex: "sort",
              width: 70,
              align: "right",
              render: (v) => <span className="num muted">{v}</span>,
            },
            {
              title: "上架",
              dataIndex: "is_on_sale",
              width: 70,
              render: (v, row) => (
                <Tooltip title={v ? "点击下架" : "点击上架"}>
                  <Switch size="small" checked={v} onChange={(next) => toggleSale(row, next)} />
                </Tooltip>
              ),
            },
            {
              title: "创建时间",
              dataIndex: "created_at",
              width: 150,
              render: (v) => <span className="muted num nowrap">{fmtTime(v)}</span>,
            },
            {
              title: "操作",
              width: 110,
              align: "right",
              render: (_, row) => (
                <Space size={2}>
                  <Button type="link" size="small" onClick={() => openEdit(row)}>
                    编辑
                  </Button>
                  <Popconfirm
                    title="确定删除这个商品？"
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
        title={editing ? `编辑商品 · ${editing.name}` : "发布商品"}
        onCancel={() => setOpen(false)}
        onOk={submit}
        confirmLoading={saving}
        okText={editing ? "保存" : "发布"}
        cancelText="取消"
        width={760}
        destroyOnClose
        styles={{ body: { maxHeight: "calc(100vh - 220px)", overflowY: "auto", paddingRight: 4 } }}
      >
        <Form form={form} layout="vertical" requiredMark={false} style={{ marginTop: 12 }}>
          <div style={{ display: "flex", gap: 14 }}>
            <Upload
              showUploadList={false}
              accept="image/*"
              customRequest={async ({ file, onSuccess, onError }) => {
                try {
                  const res = await UploadApi.goods(file);
                  setCoverUrl(res.url);
                  onSuccess(res);
                } catch (e) {
                  onError(e);
                }
              }}
            >
              <div className="goods-cover">
                {coverUrl ? <img src={coverUrl} alt="" /> : <div className="goods-cover-empty"><UploadOutlined /><span>封面</span></div>}
              </div>
            </Upload>

            <div style={{ flex: 1 }}>
              <Form.Item name="name" label="商品名" rules={[{ required: true, message: "请输入商品名" }, { max: 100 }]}>
                <Input placeholder="如：无线蓝牙耳机 Pro" maxLength={100} />
              </Form.Item>
              <Space size={12} style={{ display: "flex" }}>
                <Form.Item
                  name="category_id"
                  label="分类"
                  rules={[{ required: true, message: "请选择分类" }]}
                  style={{ flex: 1, marginBottom: 0 }}
                >
                  <Select
                    showSearch
                    optionFilterProp="label"
                    placeholder="只能选二级分类"
                    options={categoryOptions}
                    onChange={onCategoryChange}
                  />
                </Form.Item>
                <Form.Item name="sort" label="排序权重" style={{ width: 110, marginBottom: 0 }}>
                  <InputNumber min={0} max={99999} style={{ width: "100%" }} />
                </Form.Item>
                <Form.Item name="is_on_sale" label="立即上架" valuePropName="checked" style={{ marginBottom: 0 }}>
                  <Switch checkedChildren="开" unCheckedChildren="关" />
                </Form.Item>
              </Space>
            </div>
          </div>

          <Form.Item name="description" label="商品详情" style={{ marginTop: 14, marginBottom: 12 }}>
            <Input.TextArea rows={2} placeholder="纯文本，可空" maxLength={5000} showCount />
          </Form.Item>

          <Divider orientation="left" plain style={{ margin: "6px 0 12px" }}>
            规格与价格
          </Divider>

          {!formCatId ? (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description="先选一个二级分类，规格选项由该分类的筛选属性决定"
              style={{ padding: 16 }}
            />
          ) : !attrOrder.length ? (
            <div className="page-tip" style={{ padding: "4px 0 12px" }}>
              这个分类没配筛选属性，商品不区分规格 —— 直接填一个价格和库存即可。
            </div>
          ) : (
            <div style={{ marginBottom: 12 }}>
              {attrOrder.map((name) => (
                <div key={name} style={{ display: "flex", gap: 10, marginBottom: 8 }}>
                  <div style={{ width: 64, flex: "none", color: "#646a73", lineHeight: "24px" }}>{name}</div>
                  <Checkbox.Group
                    value={selected[name] || []}
                    onChange={(vals) => {
                      const next = { ...selected, [name]: vals };
                      setSelected(next);
                      setSkuRows(buildSkuRows(attrOrder, next, skuRows));
                    }}
                    options={attrMap[name].map((v) => ({ label: v, value: v }))}
                  />
                </div>
              ))}
              <div className="page-tip">
                勾选后自动组合成 {skuRows.length} 个 SKU；哪个维度不勾就表示不做这个维度的区分。
              </div>
            </div>
          )}

          {skuRows.length > 0 && (
            <Table
              rowKey="key"
              size="small"
              pagination={false}
              dataSource={skuRows}
              locale={{ emptyText: "还没有规格组合" }}
              columns={[
                {
                  title: "规格组合",
                  dataIndex: "key",
                  render: (k, row) => (
                    <Space size={4} wrap>
                      {Object.keys(row.specs).length ? (
                        Object.entries(row.specs).map(([n, v]) => (
                          <Tag key={n} style={{ marginInlineEnd: 0 }}>
                            {n}:{v}
                          </Tag>
                        ))
                      ) : (
                        <Tag>不区分规格</Tag>
                      )}
                    </Space>
                  ),
                },
                {
                  title: "售价（元）",
                  width: 150,
                  render: (_, row) => (
                    <InputNumber
                      size="small"
                      min={0.01}
                      step={1}
                      precision={2}
                      style={{ width: "100%" }}
                      value={row.price}
                      placeholder="必填"
                      onChange={(v) => patchSku(row.key, "price", v)}
                    />
                  ),
                },
                {
                  title: "库存",
                  width: 130,
                  render: (_, row) => (
                    <InputNumber
                      size="small"
                      min={0}
                      max={999999}
                      style={{ width: "100%" }}
                      value={row.stock}
                      onChange={(v) => patchSku(row.key, "stock", v)}
                    />
                  ),
                },
              ]}
            />
          )}
        </Form>
      </Modal>
    </>
  );
}
