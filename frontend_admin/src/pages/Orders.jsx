import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  App as AntApp,
  Button,
  Card,
  Descriptions,
  Drawer,
  Empty,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Select,
  Space,
  Table,
  Tag,
  Tooltip,
} from "antd";
import { DeleteOutlined, PlusOutlined, ReloadOutlined, SearchOutlined } from "@ant-design/icons";

import { AdminGoodsApi, AdminOrderApi, AdminUserApi } from "../api";
import { fmtTime, money, ORDER_STATUS } from "../utils/format";
import "./orders.css";

// 状态动作：目标状态 -> 接口名 + 按钮文案。
// 能走哪几步由后端 options.transitions 决定，前端不自己写状态机。
const ACTION_BY_TARGET = {
  pending_receive: { api: "ship", label: "发货", ok: "确认已发货？" },
  completed: { api: "receive", label: "确认收货", ok: "确认买家已收货？" },
  refunded: { api: "refund", label: "退款", ok: "确认退款？库存会退回", danger: true },
  cancelled: { api: "cancel", label: "取消订单", ok: "确认取消？库存会退回", danger: true },
};

export default function Orders() {
  const { message } = AntApp.useApp();
  const [searchParams, setSearchParams] = useSearchParams();
  const [form] = Form.useForm();

  const [rows, setRows] = useState([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [limit, setLimit] = useState(10);
  const [keyword, setKeyword] = useState(searchParams.get("keyword") || "");
  const [status, setStatus] = useState(searchParams.get("status") || undefined);
  const [loading, setLoading] = useState(false);
  const [options, setOptions] = useState({ statuses: [], payments: [], transitions: {} });

  const [detail, setDetail] = useState(null);
  const [drawerOpen, setDrawerOpen] = useState(false);

  const [createOpen, setCreateOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [goodsOptions, setGoodsOptions] = useState([]);
  const [skuMap, setSkuMap] = useState({}); // goodsId -> skus
  const [userOptions, setUserOptions] = useState([]);

  const [receiverOpen, setReceiverOpen] = useState(false);
  const [receiverForm] = Form.useForm();

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await AdminOrderApi.list({ page, limit, keyword, status });
      setRows(res.items);
      setTotal(res.total);
    } catch {
      /* 拦截器已提示 */
    } finally {
      setLoading(false);
    }
  }, [page, limit, keyword, status]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    AdminOrderApi.options().then(setOptions).catch(() => {});
  }, []);

  // 看板/最近订单跳过来时带 ?status= / ?keyword=，地址栏变了要跟着重新筛
  useEffect(() => {
    const s = searchParams.get("status") || undefined;
    const k = searchParams.get("keyword") || "";
    setStatus(s);
    setKeyword(k);
    setPage(1);
  }, [searchParams]);

  const statusOptions = useMemo(
    () => options.statuses.map((s) => ({ value: s.value, label: s.label })),
    [options]
  );

  async function openDetail(row) {
    setDrawerOpen(true);
    setDetail(null);
    try {
      const d = await AdminOrderApi.detail(row.id);
      setDetail(d);
    } catch {
      setDrawerOpen(false);
    }
  }

  async function doAction(row, target) {
    const act = ACTION_BY_TARGET[target];
    if (!act) return;
    try {
      await AdminOrderApi[act.api](row.id);
      message.success(`${act.label}成功`);
      setDrawerOpen(false);
      load();
    } catch {
      /* 状态机拒绝出边时后端会报错，拦截器已提示 */
    }
  }

  async function remove(row) {
    try {
      await AdminOrderApi.remove(row.id);
      message.success("已删除");
      setDrawerOpen(false);
      if (rows.length === 1 && page > 1) setPage(page - 1);
      else load();
    } catch {
      /* 拦截器已提示 */
    }
  }

  async function openCreate() {
    form.resetFields();
    form.setFieldsValue({ payment_method: "balance", items: [{ quantity: 1 }] });
    setCreateOpen(true);
    if (!goodsOptions.length) {
      const res = await AdminGoodsApi.list({ page: 1, limit: 100 });
      setGoodsOptions(
        res.items.map((g) => ({ value: g.id, label: `${g.name}（¥${money(g.min_price)}）` }))
      );
    }
    if (!userOptions.length) {
      const res = await AdminUserApi.list({ page: 1, limit: 100, role: "user" });
      setUserOptions(res.items.map((u) => ({ value: u.id, label: `${u.nickname || u.username}（@${u.username}）` })));
    }
  }

  async function loadSkus(goodsId) {
    if (skuMap[goodsId]) return;
    try {
      const d = await AdminGoodsApi.detail(goodsId);
      setSkuMap((prev) => ({ ...prev, [goodsId]: d.skus }));
    } catch {
      /* 忽略 */
    }
  }

  async function submitCreate() {
    const v = await form.validateFields();
    setSaving(true);
    try {
      await AdminOrderApi.create({
        receiver_name: v.receiver_name,
        address: v.address,
        payment_method: v.payment_method,
        user_id: v.user_id || null,
        items: v.items.map((it) => ({
          goods_id: it.goods_id,
          sku_id: it.sku_id || null,
          quantity: it.quantity,
        })),
      });
      message.success("订单已创建");
      setCreateOpen(false);
      load();
    } catch {
      /* 库存不足等错误由拦截器提示 */
    } finally {
      setSaving(false);
    }
  }

  async function submitReceiver() {
    const v = await receiverForm.validateFields();
    try {
      await AdminOrderApi.updateReceiver(detail.id, v);
      message.success("已保存");
      setReceiverOpen(false);
      const d = await AdminOrderApi.detail(detail.id);
      setDetail(d);
      load();
    } catch {
      /* 已发货后不允许改，后端会拒 */
    }
  }

  const transitions = detail ? options.transitions?.[detail.status] || [] : [];

  return (
    <>
      <Card
        styles={{ body: { padding: 0 } }}
        title={
          <Space size={8}>
            <span>订单管理</span>
            <Tag style={{ fontWeight: 400 }}>共 {total} 单</Tag>
          </Space>
        }
        extra={
          <Space size={8}>
            <Input
              allowClear
              size="small"
              style={{ width: 220 }}
              placeholder="订单号 / 收货人"
              prefix={<SearchOutlined />}
              value={keyword}
              onChange={(e) => {
                setKeyword(e.target.value);
                setPage(1);
                setSearchParams({}, { replace: true });
              }}
            />
            <Select
              allowClear
              size="small"
              style={{ width: 130 }}
              placeholder="全部状态"
              value={status}
              onChange={(v) => {
                setStatus(v);
                setPage(1);
                setSearchParams({}, { replace: true });
              }}
              options={statusOptions}
            />
            <Button size="small" icon={<ReloadOutlined />} onClick={load}>
              刷新
            </Button>
            <Button size="small" type="primary" icon={<PlusOutlined />} onClick={openCreate}>
              建单
            </Button>
          </Space>
        }
      >
        <Table
          rowKey="id"
          size="small"
          loading={loading}
          dataSource={rows}
          onRow={(row) => ({ onClick: () => openDetail(row), style: { cursor: "pointer" } })}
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
              title: "订单号",
              dataIndex: "order_no",
              width: 210,
              render: (v) => <span className="num order-no">{v}</span>,
            },
            { title: "收货人", dataIndex: "receiver_name", width: 100 },
            {
              title: "金额",
              dataIndex: "amount",
              width: 110,
              align: "right",
              render: (v) => <span className="num">¥{money(v)}</span>,
            },
            {
              title: "件数",
              dataIndex: "total_quantity",
              width: 112,
              align: "right",
              render: (v, row) => (
                <span className="num muted nowrap">
                  {v} 件 / {row.item_count} 种
                </span>
              ),
            },
            {
              title: "状态",
              dataIndex: "status",
              width: 100,
              render: (s, row) => (
                <Tag color={ORDER_STATUS[s]?.color || "default"}>{row.status_label || s}</Tag>
              ),
            },
            {
              title: "支付",
              dataIndex: "payment_label",
              width: 100,
              render: (v) => v || <span className="muted">未支付</span>,
            },
            {
              title: "下单时间",
              dataIndex: "created_at",
              width: 150,
              render: (v) => <span className="muted num nowrap">{fmtTime(v)}</span>,
            },
            {
              title: "操作",
              width: 90,
              align: "right",
              render: (_, row) => (
                <Button
                  type="link"
                  size="small"
                  onClick={(e) => {
                    e.stopPropagation();
                    openDetail(row);
                  }}
                >
                  详情
                </Button>
              ),
            },
          ]}
        />
      </Card>

      {/* ===== 详情抽屉 ===== */}
      <Drawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        width={640}
        title={
          detail ? (
            <Space size={8}>
              <span className="num">{detail.order_no}</span>
              <Tag color={ORDER_STATUS[detail.status]?.color || "default"}>
                {detail.status_label}
              </Tag>
            </Space>
          ) : (
            "订单详情"
          )
        }
        extra={
          detail ? (
            <Space size={6}>
              {transitions.map((t) => {
                const act = ACTION_BY_TARGET[t];
                if (!act) return null;
                if (!act.danger) {
                  return (
                    <Button key={t} size="small" type="primary" onClick={() => doAction(detail, t)}>
                      {act.label}
                    </Button>
                  );
                }
                return (
                  <Popconfirm
                    key={t}
                    title={act.ok}
                    okText="确定"
                    okButtonProps={{ danger: true }}
                    cancelText="取消"
                    onConfirm={() => doAction(detail, t)}
                  >
                    <Button size="small" danger>
                      {act.label}
                    </Button>
                  </Popconfirm>
                );
              })}
              <Popconfirm
                title="确定删除这笔订单？"
                description="删除后不可恢复，库存会退回"
                okText="删除"
                okButtonProps={{ danger: true }}
                cancelText="取消"
                onConfirm={() => remove(detail)}
              >
                <Button size="small" icon={<DeleteOutlined />} danger />
              </Popconfirm>
            </Space>
          ) : null
        }
      >
        {!detail ? (
          <Empty description="加载中…" style={{ padding: 60 }} />
        ) : (
          <>
            <Descriptions
              size="small"
              column={2}
              bordered
              // 82px 装不下「支付方式」四个字，会被折成「支付方 / 式」，给到 96 并禁止换行
              labelStyle={{ width: 96, whiteSpace: "nowrap" }}
            >
              <Descriptions.Item label="收货人">{detail.receiver_name}</Descriptions.Item>
              <Descriptions.Item label="支付方式">
                {detail.payment_label || "未支付"}
              </Descriptions.Item>
              <Descriptions.Item label="收货地址" span={2}>
                {detail.address}
              </Descriptions.Item>
              <Descriptions.Item label="下单时间">{fmtTime(detail.created_at)}</Descriptions.Item>
              <Descriptions.Item label="更新时间">{fmtTime(detail.updated_at)}</Descriptions.Item>
              <Descriptions.Item label="订单金额" span={2}>
                <b className="num">¥{money(detail.amount)}</b>
                <span className="muted" style={{ marginInlineStart: 8 }}>
                  {detail.total_quantity} 件 / {detail.item_count} 种商品
                </span>
              </Descriptions.Item>
            </Descriptions>

            <div style={{ display: "flex", alignItems: "center", margin: "16px 0 8px" }}>
              <span style={{ fontWeight: 500 }}>商品明细</span>
              <span style={{ flex: 1 }} />
              {detail.status === "pending_ship" && (
                <Button
                  size="small"
                  onClick={() => {
                    receiverForm.setFieldsValue({
                      receiver_name: detail.receiver_name,
                      address: detail.address,
                    });
                    setReceiverOpen(true);
                  }}
                >
                  改收货信息
                </Button>
              )}
            </div>

            <Table
              rowKey="id"
              size="small"
              pagination={false}
              dataSource={detail.items}
              columns={[
                {
                  title: "商品",
                  dataIndex: "name",
                  render: (v, r) => (
                    <div>
                      <div>{v}</div>
                      {r.spec && (
                        <div className="muted" style={{ fontSize: 12 }}>
                          {r.spec}
                        </div>
                      )}
                    </div>
                  ),
                },
                {
                  title: "单价",
                  dataIndex: "unit_price",
                  width: 96,
                  align: "right",
                  render: (v) => <span className="num">¥{money(v)}</span>,
                },
                { title: "数量", dataIndex: "quantity", width: 64, align: "right" },
                {
                  title: "小计",
                  dataIndex: "subtotal",
                  width: 100,
                  align: "right",
                  render: (v) => <span className="num">¥{money(v)}</span>,
                },
              ]}
            />

            <div className="page-tip" style={{ marginTop: 10 }}>
              商品名、单价是下单那一刻的快照 —— 之后商品改名或调价，这笔订单仍按当时的价格算。
            </div>
          </>
        )}
      </Drawer>

      {/* ===== 建单 ===== */}
      <Modal
        open={createOpen}
        title="后台建单"
        onCancel={() => setCreateOpen(false)}
        onOk={submitCreate}
        confirmLoading={saving}
        okText="创建订单"
        cancelText="取消"
        width={680}
        destroyOnClose
      >
        <Form form={form} layout="vertical" requiredMark={false} style={{ marginTop: 12 }}>
          <Space size={12} style={{ display: "flex" }}>
            <Form.Item
              name="receiver_name"
              label="收货人"
              style={{ flex: 1, marginBottom: 12 }}
              rules={[{ required: true, whitespace: true, message: "请输入收货人" }]}
            >
              <Input placeholder="真实姓名" maxLength={50} />
            </Form.Item>
            <Form.Item
              name="user_id"
              label="下单用户"
              style={{ width: 220, marginBottom: 12 }}
              extra="不选 = 记在管理员名下"
            >
              <Select allowClear showSearch optionFilterProp="label" options={userOptions} placeholder="可选" />
            </Form.Item>
            <Form.Item name="payment_method" label="支付方式" style={{ width: 130, marginBottom: 12 }}>
              <Select
                options={(options.payments.length ? options.payments : [{ value: "balance", label: "余额支付" }]).map(
                  (p) => ({ value: p.value, label: p.label })
                )}
              />
            </Form.Item>
          </Space>

          <Form.Item
            name="address"
            label="收货地址"
            rules={[{ required: true, whitespace: true, message: "请输入地址" }]}
          >
            <Input placeholder="省市区 + 详细地址" maxLength={255} />
          </Form.Item>

          <div style={{ fontWeight: 500, marginBottom: 8 }}>商品明细</div>
          <Form.List name="items">
            {(fields, { add, remove: removeItem }) => (
              <>
                {fields.map((field) => (
                  <Space key={field.key} align="baseline" style={{ display: "flex", marginBottom: 8 }}>
                    <Form.Item
                      name={[field.name, "goods_id"]}
                      rules={[{ required: true, message: "选商品" }]}
                      style={{ marginBottom: 0, width: 300 }}
                    >
                      <Select
                        showSearch
                        optionFilterProp="label"
                        placeholder="搜索商品"
                        options={goodsOptions}
                        onChange={(id) => loadSkus(id)}
                      />
                    </Form.Item>
                    <GoodsSkuSelect field={field} skuMap={skuMap} form={form} />
                    <Form.Item name={[field.name, "quantity"]} style={{ marginBottom: 0, width: 90 }}>
                      <InputNumber min={1} max={999} style={{ width: "100%" }} placeholder="数量" />
                    </Form.Item>
                    <Button type="text" danger size="small" onClick={() => removeItem(field.name)}>
                      移除
                    </Button>
                  </Space>
                ))}
                <Button size="small" type="dashed" icon={<PlusOutlined />} onClick={() => add({ quantity: 1 })}>
                  添加商品
                </Button>
              </>
            )}
          </Form.List>

          <div className="page-tip" style={{ marginTop: 10 }}>
            金额由后端按 SKU 单价 × 数量现算，前端传不了价格 —— 否则就成了"1 块钱买 359 的鞋"。
          </div>
        </Form>
      </Modal>

      {/* ===== 改收货信息 ===== */}
      <Modal
        open={receiverOpen}
        title="修改收货信息"
        onCancel={() => setReceiverOpen(false)}
        onOk={submitReceiver}
        okText="保存"
        cancelText="取消"
        width={460}
        destroyOnClose
      >
        <Form form={receiverForm} layout="vertical" requiredMark={false} style={{ marginTop: 12 }}>
          <Form.Item
            name="receiver_name"
            label="收货人"
            rules={[{ required: true, whitespace: true, message: "请输入收货人" }]}
          >
            <Input maxLength={50} />
          </Form.Item>
          <Form.Item
            name="address"
            label="收货地址"
            rules={[{ required: true, whitespace: true, message: "请输入地址" }]}
            style={{ marginBottom: 0 }}
          >
            <Input.TextArea rows={3} maxLength={255} />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}

/** SKU 下拉：跟着上面选的商品走；库存为 0 的规格直接禁掉，省得建单时才被后端拒 */
function GoodsSkuSelect({ field, skuMap, form }) {
  const goodsId = Form.useWatch(["items", field.name, "goods_id"], form);
  const skus = skuMap[goodsId] || [];
  return (
    <Form.Item name={[field.name, "sku_id"]} style={{ marginBottom: 0, width: 190 }}>
      <Select
        allowClear
        placeholder="规格"
        options={skus.map((s) => ({
          value: s.id,
          label: `${s.spec_text}（余 ${s.stock}）`,
          disabled: s.stock <= 0,
        }))}
      />
    </Form.Item>
  );
}
