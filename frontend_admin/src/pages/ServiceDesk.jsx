import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  App as AntApp,
  Avatar,
  Badge,
  Button,
  Card,
  Empty,
  Input,
  Popconfirm,
  Segmented,
  Space,
  Spin,
  Tag,
  Tooltip,
} from "antd";
import {
  CustomerServiceOutlined,
  ReloadOutlined,
  SendOutlined,
  UserOutlined,
} from "@ant-design/icons";

import { AdminCsApi } from "../api";
import { firstChar, fmtTime } from "../utils/format";
import "./service-desk.css";

const POLL_MS = 2000;

/** 排队超过 3 分钟标红：待接入最怕的是等最久的被压在最底下 */
const URGENT_SECONDS = 180;

const QUEUE_TABS = [
  { label: "待接入", value: "waiting" },
  { label: "人工中", value: "human" },
  { label: "已结束", value: "closed" },
];

export default function ServiceDesk() {
  const { modal } = AntApp.useApp();
  const [tab, setTab] = useState("waiting");
  const [rows, setRows] = useState([]);
  const [total, setTotal] = useState(0);
  const [stats, setStats] = useState({ waiting: 0, human: 0, closed_24h: 0 });
  const [loading, setLoading] = useState(false);
  const [activeId, setActiveId] = useState(null);
  const [detail, setDetail] = useState(null);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [detailLoading, setDetailLoading] = useState(false);

  const activeIdRef = useRef(null);
  activeIdRef.current = activeId;
  const streamRef = useRef(null);

  const loadQueue = useCallback(async (which = tab) => {
    setLoading(true);
    try {
      const [list, s] = await Promise.all([
        AdminCsApi.sessions({ status: which, limit: 50 }),
        AdminCsApi.stats(),
      ]);
      setRows(list.items);
      setTotal(list.total);
      setStats(s);
    } catch { /* 拦截器已提示 */ } finally {
      setLoading(false);
    }
  }, [tab]);

  useEffect(() => { loadQueue(tab); }, [tab, loadQueue]);

  const loadDetail = useCallback(async (id) => {
    if (!id) return;
    try {
      const res = await AdminCsApi.detail(id);
      setDetail(res);
    } catch { /* 会话可能已被清理 */ }
  }, []);

  /** 选中会话：先给一次加载态，避免右侧还挂着上一单的内容 */
  useEffect(() => {
    if (!activeId) { setDetail(null); return; }
    setDetailLoading(true);
    loadDetail(activeId).finally(() => setDetailLoading(false));
  }, [activeId, loadDetail]);

  /** 轮询：队列 + 当前会话。页面隐藏时暂停 */
  useEffect(() => {
    const timer = setInterval(() => {
      if (document.hidden) return;
      loadQueue(tab);
      if (activeIdRef.current) loadDetail(activeIdRef.current);
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [tab, loadQueue, loadDetail]);

  useEffect(() => {
    const el = streamRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [detail?.messages?.length, sending]);

  const active = useMemo(() => rows.find((r) => r.session_id === activeId), [rows, activeId]);

  async function claim() {
    try {
      setDetail(await AdminCsApi.claim(activeId));
      loadQueue(tab);
    } catch { /* 已提示 */ }
  }

  async function reply() {
    const text = input.trim();
    if (!text || sending || !activeId) return;
    setInput("");
    setSending(true);
    try {
      setDetail(await AdminCsApi.reply(activeId, text));
      loadQueue(tab);
    } catch {
      setInput(text);
    } finally {
      setSending(false);
    }
  }

  /** 结束会话要二次确认：用户那边会立刻被锁，只能点「新咨询」 */
  function confirmClose() {
    modal.confirm({
      title: "结束该会话？",
      content: "结束后用户需要点「新咨询」才能再进智能客服，本次记录会被归档。",
      okText: "确定",
      cancelText: "取消",
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          setDetail(await AdminCsApi.close(activeId, "坐席结束会话"));
          loadQueue(tab);
        } catch { /* 已提示 */ }
      },
    });
  }

  const status = detail?.status;
  const waiting = status === "waiting";
  const closed = status === "closed";

  return (
    <div className="cs-desk">
      <Card
        className="cs-desk-queue"
        title={
          <Space size={8}>
            <span>坐席工作台</span>
            <Tooltip title="排队按谁先来排序">
              <Tag color={stats.waiting ? "red" : "default"} style={{ fontWeight: 400 }}>
                待接入 {stats.waiting}
              </Tag>
            </Tooltip>
            <Tag color="default" style={{ fontWeight: 400 }}>人工中 {stats.human}</Tag>
          </Space>
        }
        extra={<Button size="small" icon={<ReloadOutlined />} onClick={() => loadQueue(tab)}>刷新</Button>}
        styles={{ body: { padding: 0 } }}
      >
        <div className="cs-desk-tabs">
          <Segmented
            block
            size="small"
            options={QUEUE_TABS.map((t) => ({
              ...t,
              label: t.value === "waiting" && stats.waiting ? `${t.label} ${stats.waiting}` : t.label,
            }))}
            value={tab}
            onChange={(v) => { setTab(v); setActiveId(null); }}
          />
        </div>

        <div className="cs-desk-list">
          {loading && !rows.length && <div className="cs-desk-center"><Spin /></div>}
          {!loading && !rows.length && (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无会话" style={{ padding: "36px 0" }} />
          )}
          {rows.map((row) => {
            const urgent = row.waited_seconds >= URGENT_SECONDS;
            return (
              <button
                key={row.session_id}
                className={`cs-desk-item ${row.session_id === activeId ? "is-active" : ""}`}
                onClick={() => setActiveId(row.session_id)}
              >
                <Avatar size={32} style={{ background: "#f0f0f0", color: "#888" }}>
                  {row.user?.id ? firstChar(row.user.name) : <UserOutlined />}
                </Avatar>
                <div className="cs-desk-item-main">
                  <div className="cs-desk-item-top">
                    <span className="cs-desk-item-name">{row.user?.name || "游客"}</span>
                    {row.unread > 0 && <Badge count={row.unread} size="small" />}
                    {urgent && <em className="cs-desk-urgent">已等 {Math.floor(row.waited_seconds / 60)} 分</em>}
                  </div>
                  <div className="cs-desk-item-msg">{row.last_message || "（还没说话）"}</div>
                  <div className="cs-desk-item-time">{row.last_msg_at ? fmtTime(row.last_msg_at) : ""}</div>
                </div>
              </button>
            );
          })}
        </div>
      </Card>

      <Card
        className="cs-desk-chat"
        title={
          activeId ? (
            <Space size={8}>
              <span>{detail?.user?.name || active?.user?.name || "会话"}</span>
              {status && (
                <Tag color={waiting ? "orange" : closed ? "default" : "green"} style={{ fontWeight: 400 }}>
                  {waiting ? "等待接入" : closed ? "已结束" : "人工中"}
                </Tag>
              )}
            </Space>
          ) : "会话详情"
        }
        extra={
          activeId && !closed ? (
            <Space>
              {waiting && (
                <Button size="small" type="primary" icon={<CustomerServiceOutlined />} onClick={claim}>接入</Button>
              )}
              <Popconfirm title="结束该会话？" description="用户需点「新咨询」才能再进客服。" onConfirm={confirmClose} okText="确定" cancelText="取消">
                <Button size="small" danger>结束会话</Button>
              </Popconfirm>
            </Space>
          ) : null
        }
        styles={{ body: { padding: 0, display: "flex", flexDirection: "column", minHeight: 0 } }}
      >
        {!activeId ? (
          <div className="cs-desk-placeholder">
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="从左侧选一个会话" />
          </div>
        ) : detailLoading ? (
          <div className="cs-desk-center"><Spin /></div>
        ) : (
          <>
            <div className="cs-desk-summary">
              {detail?.ticket?.summary && <span className="cs-desk-ticket">工单摘要：{detail.ticket.summary}</span>}
              {detail?.transfer_reason && <span>转人工原因：{detail.transfer_reason}</span>}
              {detail?.user?.username && <span>账号：{detail.user.username}</span>}
              {detail?.user?.phone && <span>手机：{detail.user.phone}</span>}
              {detail?.orders?.length > 0 && (
                <span>最近订单：{detail.orders.map((o) => `${o.order_no}（${o.status_label}）`).join("、")}</span>
              )}
            </div>

            <div className="cs-desk-stream" ref={streamRef}>
              {(detail?.messages || []).map((msg) => (
                <div key={msg.id} className={`cs-desk-msg is-${msg.role}`}>
                  {msg.role === "system" ? (
                    <div className="cs-desk-system">{msg.content}</div>
                  ) : (
                    <>
                      <div className="cs-desk-bubble">
                        {msg.role === "agent" && <span className="cs-desk-role">人工</span>}
                        {msg.content}
                        {(msg.meta?.citations || []).length > 0 && (
                          <div className="cs-desk-cite">
                            依据：{[...new Set(msg.meta.citations.map((c) => c.doc.replace(/\.md$/, "")))].join("、")}
                          </div>
                        )}
                      </div>
                      <div className="cs-desk-time">
                        {msg.role === "user" ? "用户" : msg.role === "agent" ? "我" : "AI"} · {fmtTime(msg.created_at)}
                        {msg.meta?.intent && ` · ${msg.meta.agent_label || msg.meta.intent}`}
                      </div>
                    </>
                  )}
                </div>
              ))}
            </div>

            <div className="cs-desk-composer">
              <Input.TextArea
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder={closed ? "会话已结束" : waiting ? "直接回复即视为接入会话…" : "输入回复，Enter 发送"}
                autoSize={{ minRows: 2, maxRows: 5 }}
                maxLength={2000}
                disabled={closed}
                onPressEnter={(e) => { if (!e.shiftKey) { e.preventDefault(); reply(); } }}
              />
              <Button type="primary" icon={<SendOutlined />} loading={sending} disabled={closed} onClick={reply}>
                发送
              </Button>
            </div>
          </>
        )}
      </Card>
    </div>
  );
}
