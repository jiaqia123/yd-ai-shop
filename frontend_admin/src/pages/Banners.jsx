import { useCallback, useEffect, useMemo, useState } from "react";
import {
  App as AntApp,
  Button,
  Card,
  Carousel,
  DatePicker,
  Form,
  Image,
  Input,
  InputNumber,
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
import { ArrowDownOutlined, ArrowUpOutlined, PlusOutlined, ReloadOutlined, UploadOutlined } from "@ant-design/icons";
import dayjs from "dayjs";

import { AdminBannerApi, UploadApi } from "../api";
import { fmtTime } from "../utils/format";
import "./banners.css";

export default function Banners() {
  const { message } = AntApp.useApp();
  const [form] = Form.useForm();

  const [rows, setRows] = useState([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [limit, setLimit] = useState(10);
  const [position, setPosition] = useState(undefined);
  const [loading, setLoading] = useState(false);
  const [positions, setPositions] = useState([]);

  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(null);
  const [imageUrl, setImageUrl] = useState("");
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await AdminBannerApi.list({ page, limit, position });
      setRows(res.items);
      setTotal(res.total);
    } catch {
      /* 拦截器已提示 */
    } finally {
      setLoading(false);
    }
  }, [page, limit, position]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    AdminBannerApi.positions().then(setPositions).catch(() => {});
  }, []);

  // 预览只放"当前真的在展示"的（开关开 + 在时间窗内），和前台看到的一致
  const liveRows = useMemo(() => rows.filter((r) => r.is_live), [rows]);

  function openCreate() {
    setEditing(null);
    setImageUrl("");
    form.setFieldsValue({
      title: "",
      link_url: "",
      position: position || "home",
      sort: undefined,
      is_enabled: true,
      window: null,
    });
    setOpen(true);
  }

  function openEdit(row) {
    setEditing(row);
    setImageUrl(row.image_url);
    form.setFieldsValue({
      title: row.title,
      link_url: row.link_url || "",
      position: row.position,
      sort: row.sort,
      is_enabled: row.is_enabled,
      window:
        row.start_at || row.end_at
          ? [row.start_at ? dayjs(row.start_at) : null, row.end_at ? dayjs(row.end_at) : null]
          : null,
    });
    setOpen(true);
  }

  async function submit() {
    const v = await form.validateFields();
    if (!imageUrl) {
      message.error("请先上传轮播图片");
      return;
    }
    setSaving(true);
    try {
      const [start, end] = v.window || [];
      const payload = {
        title: v.title,
        image_url: imageUrl,
        // 这三个字段传 null 后端会当成"清空"，所以统一给空串/ null
        link_url: v.link_url || null,
        position: v.position,
        is_enabled: v.is_enabled,
        // local 时间不带时区，后端按 naive datetime 存，和原来的 datetime-local 一致
        start_at: start ? start.format("YYYY-MM-DD HH:mm:ss") : null,
        end_at: end ? end.format("YYYY-MM-DD HH:mm:ss") : null,
      };
      // sort 留空 = 让后端追加到该展示位末尾
      if (v.sort !== undefined && v.sort !== null) payload.sort = v.sort;

      if (editing) {
        await AdminBannerApi.update(editing.id, payload);
        message.success("已保存");
      } else {
        await AdminBannerApi.create(payload);
        message.success("已新增");
      }
      setOpen(false);
      load();
    } catch {
      /* 校验或接口错误 */
    } finally {
      setSaving(false);
    }
  }

  async function move(row, direction) {
    try {
      await AdminBannerApi.move(row.id, direction);
      load();
    } catch {
      /* 已经在最前/最后时后端会拒绝，拦截器已提示 */
    }
  }

  async function toggle(row, next) {
    try {
      await AdminBannerApi.update(row.id, { is_enabled: next });
      load();
    } catch {
      load();
    }
  }

  async function remove(row) {
    try {
      await AdminBannerApi.remove(row.id);
      message.success("已删除");
      if (rows.length === 1 && page > 1) setPage(page - 1);
      else load();
    } catch {
      /* 拦截器已提示 */
    }
  }

  const posLabel = (v) => positions.find((p) => p.value === v)?.label || v;

  return (
    <>
      {/* 前台预览：只展示当前生效的 */}
      <Card
        size="small"
        className="banner-preview-card"
        title="前台实时预览"
        extra={
          <span className="page-tip">
            {liveRows.length ? `正在展示 ${liveRows.length} 张` : "当前没有生效的轮播图"}
          </span>
        }
      >
        {liveRows.length ? (
          <Carousel autoplay className="banner-carousel">
            {liveRows.map((r) => (
              <div key={r.id}>
                <div className="banner-slide">
                  <img src={r.image_url} alt={r.title} />
                  <div className="banner-slide-title">{r.title}</div>
                </div>
              </div>
            ))}
          </Carousel>
        ) : (
          <div className="banner-empty">开关打开且在时间窗内的轮播图才会出现在这里</div>
        )}
      </Card>

      <Card
        styles={{ body: { padding: 0 } }}
        title={
          <Space size={8}>
            <span>轮播图管理</span>
            <Tag style={{ fontWeight: 400 }}>共 {total} 张</Tag>
          </Space>
        }
        extra={
          <Space size={8}>
            <Select
              allowClear
              size="small"
              style={{ width: 130 }}
              placeholder="全部展示位"
              value={position}
              onChange={(v) => {
                setPosition(v);
                setPage(1);
              }}
              options={positions.map((p) => ({ value: p.value, label: p.label }))}
            />
            <Button size="small" icon={<ReloadOutlined />} onClick={load}>
              刷新
            </Button>
            <Button size="small" type="primary" icon={<PlusOutlined />} onClick={openCreate}>
              新增轮播图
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
              title: "图片",
              dataIndex: "image_url",
              width: 96,
              render: (v, row) => (
                <Image
                  src={v}
                  alt={row.title}
                  width={72}
                  height={40}
                  style={{ objectFit: "cover", borderRadius: 4 }}
                  preview={{ mask: "查看" }}
                />
              ),
            },
            {
              title: "标题",
              dataIndex: "title",
              render: (v, row) => (
                <div style={{ lineHeight: 1.4 }}>
                  <div>{v}</div>
                  {row.link_url ? (
                    <div className="muted ellipsis-1" style={{ fontSize: 12, maxWidth: 320 }}>
                      {row.link_url}
                    </div>
                  ) : (
                    <div className="muted" style={{ fontSize: 12 }}>
                      不可点击
                    </div>
                  )}
                </div>
              ),
            },
            {
              title: "展示位",
              dataIndex: "position",
              width: 96,
              render: (v) => <Tag color={v === "home" ? "orange" : "blue"}>{posLabel(v)}</Tag>,
            },
            {
              title: "排序",
              dataIndex: "sort",
              width: 96,
              render: (v, row) => (
                <Space size={2}>
                  <span className="num muted">{v}</span>
                  <Button
                    size="small"
                    type="text"
                    icon={<ArrowUpOutlined />}
                    onClick={() => move(row, "up")}
                  />
                  <Button
                    size="small"
                    type="text"
                    icon={<ArrowDownOutlined />}
                    onClick={() => move(row, "down")}
                  />
                </Space>
              ),
            },
            {
              title: "状态",
              dataIndex: "is_enabled",
              width: 150,
              render: (v, row) => (
                <Space size={6}>
                  <Tooltip title={v ? "点击下线" : "点击上线"}>
                    <Switch size="small" checked={v} onChange={(next) => toggle(row, next)} />
                  </Tooltip>
                  {row.is_live ? (
                    <Tag color="success">展示中</Tag>
                  ) : v ? (
                    <Tag>不在时间窗</Tag>
                  ) : (
                    <Tag color="default">已关闭</Tag>
                  )}
                </Space>
              ),
            },
            {
              title: "定时窗口",
              width: 180,
              render: (_, row) =>
                row.start_at || row.end_at ? (
                  <div className="muted num" style={{ fontSize: 12, lineHeight: 1.5 }}>
                    <div>{row.start_at ? fmtTime(row.start_at) : "立即"}</div>
                    <div>至 {row.end_at ? fmtTime(row.end_at) : "不限"}</div>
                  </div>
                ) : (
                  <span className="muted">长期有效</span>
                ),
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
                    title="确定删除这张轮播图？"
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
        title={editing ? `编辑轮播图 · ${editing.title}` : "新增轮播图"}
        onCancel={() => setOpen(false)}
        onOk={submit}
        confirmLoading={saving}
        okText={editing ? "保存" : "创建"}
        cancelText="取消"
        width={560}
        destroyOnClose
      >
        <Form form={form} layout="vertical" requiredMark={false} style={{ marginTop: 12 }}>
          <Form.Item label="图片" required>
            <Upload
              showUploadList={false}
              accept="image/*"
              customRequest={async ({ file, onSuccess, onError }) => {
                try {
                  const res = await UploadApi.banner(file);
                  setImageUrl(res.url);
                  onSuccess(res);
                } catch (e) {
                  onError(e);
                }
              }}
            >
              <div className="banner-upload">
                {imageUrl ? (
                  <img src={imageUrl} alt="" />
                ) : (
                  <div className="banner-upload-empty">
                    <UploadOutlined /> 点击上传（建议 1600×800）
                  </div>
                )}
              </div>
            </Upload>
          </Form.Item>

          <Form.Item name="title" label="标题" rules={[{ required: true, message: "请输入标题" }]}>
            <Input placeholder="运营识别用，也作为图片 alt" maxLength={100} />
          </Form.Item>

          <Form.Item name="link_url" label="跳转链接">
            <Input placeholder="留空 = 不可点击" maxLength={500} />
          </Form.Item>

          <Space size={12} style={{ display: "flex" }}>
            <Form.Item name="position" label="展示位" style={{ width: 180 }}>
              <Select options={positions.map((p) => ({ value: p.value, label: p.label }))} />
            </Form.Item>
            <Form.Item name="sort" label="排序（留空=排最后）" style={{ flex: 1 }}>
              <InputNumber min={0} max={9999} style={{ width: "100%" }} placeholder="越小越靠前" />
            </Form.Item>
            <Form.Item name="is_enabled" label="上线开关" valuePropName="checked">
              <Switch checkedChildren="开" unCheckedChildren="关" />
            </Form.Item>
          </Space>

          <Form.Item
            name="window"
            label="定时窗口"
            extra="不填就是长期有效；只填开始时间 = 到点上线，只填结束时间 = 到点下线"
            style={{ marginBottom: 0 }}
          >
            <DatePicker.RangePicker
              showTime={{ format: "HH:mm" }}
              format="YYYY-MM-DD HH:mm"
              style={{ width: "100%" }}
              placeholder={["开始时间", "结束时间"]}
            />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}
