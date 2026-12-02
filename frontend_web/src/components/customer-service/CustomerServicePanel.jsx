import { useCallback, useEffect, useRef, useState } from "react";
import { Button, Drawer, Input, Spin, Tag } from "antd";
import { CloseOutlined, CustomerServiceOutlined, SendOutlined } from "@ant-design/icons";

import { CsApi } from "../../api/customer-service";
import "./customer-service.css";

const POLL_MS = 2000;

/** 状态 → 头部徽标文案与配色（和后台口径一致，只是前台不显示 waiting 这个词） */
const STATUS = {
  ai: { text: "智能助手", cls: "is-ai" },
  waiting: { text: "排队中", cls: "is-waiting" },
  human: { text: "人工客服", cls: "is-human" },
  closed: { text: "已结束", cls: "is-closed" },
};

export default function CustomerServicePanel({ open, onClose }) {
  // 注意：非 2xx 由 api/client.js 的拦截器统一弹提示，这里不要重复 message.error
  const [data, setData] = useState(null);     // {session_id,status,assignee,service,orders,messages}
  const [loading, setLoading] = useState(false);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");

  const openRef = useRef(open);
  openRef.current = open;
  const dataRef = useRef(null);
  dataRef.current = data;
  const listRef = useRef(null);

  /** 打开就建/复用会话。关掉不销毁，重开还是同一个 —— 后端按 cookie 找未结束的会话 */
  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setLoading(true);
    setError("");
    CsApi.open()
      .then((res) => { if (!cancelled) setData(res); })
      .catch((err) => { if (!cancelled) setError(err?.message || "客服暂时连不上，请稍后再试"); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [open]);

  /** 增量轮询：只拉 after 之后的消息。页面隐藏时暂停，切回来立刻补一次 */
  const pollOnce = useCallback(async () => {
    const current = dataRef.current;
    if (!current?.session_id || current.status === "closed") return;
    // 只认服务端给的数字 id：乐观渲染的临时消息 id 是字符串，拿去当 after 会 422
    const ids = (current.messages || []).map((m) => m.id).filter((id) => typeof id === "number");
    const lastId = ids.length ? Math.max(...ids) : 0;
    try {
      const res = await CsApi.poll(current.session_id, lastId);
      if (!openRef.current) return;
      if (res.messages?.length) {
        setData((prev) => prev && ({ ...prev, ...res, messages: [...prev.messages, ...res.messages] }));
      } else if (res.status !== current.status || res.assignee?.id !== current.assignee?.id) {
        // 状态变了（坐席接入 / 会话被结束）也要同步，否则头部文案不更新
        setData((prev) => prev && ({ ...prev, ...res, messages: prev.messages }));
      }
    } catch { /* 轮询失败不打扰用户，下一轮再试 */ }
  }, []);

  useEffect(() => {
    if (!open || !data?.session_id || data.status === "closed") return;
    const timer = setInterval(() => { if (!document.hidden) pollOnce(); }, POLL_MS);
    const onVisible = () => { if (!document.hidden) pollOnce(); };
    document.addEventListener("visibilitychange", onVisible);
    return () => { clearInterval(timer); document.removeEventListener("visibilitychange", onVisible); };
  }, [open, data?.session_id, data?.status, pollOnce]);

  /** 有新消息就滚到底（只滚气泡区，不影响页面） */
  useEffect(() => {
    const el = listRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [data?.messages?.length, sending]);

  const status = data?.status || "ai";
  const closed = status === "closed";
  const queued = status === "waiting";

  async function send() {
    const text = input.trim();
    if (!text || !data || sending || closed) return;
    setInput("");
    setSending(true);

    // 先把自己这句挂到界面上，不等模型。
    // 客服一轮要走「分类 + 检索 + 生成」，2~5 秒很正常，
    // 这段时间如果什么都不动，用户会以为没发出去又重复发一遍。
    const tempId = `tmp-${Date.now()}`;
    setData((prev) => prev && ({
      ...prev,
      messages: [...prev.messages,
                 { id: tempId, role: "user", content: text, meta: {}, created_at: new Date().toISOString() }],
    }));

    try {
      setData(await CsApi.send(data.session_id, text));   // 服务端版会把临时那条替换掉
    } catch (err) {
      setInput(text);        // 失败要还回输入框，不然用户辛苦打的一句没了
      setData((prev) => prev && ({ ...prev, messages: prev.messages.filter((m) => m.id !== tempId) }));
      if (/已结束/.test(err?.message || "")) {
        setError("本次会话已结束，点「新咨询」重新开始。");
        setData((prev) => prev && ({ ...prev, status: "closed" }));
      }
    } finally {
      setSending(false);
    }
  }

  async function handoff() {
    if (!data || closed) return;
    try {
      setData(await CsApi.handoff(data.session_id, "用户点击转人工"));
    } catch { /* 拦截器已经弹过原因 */ }
  }

  async function restart() {
    setLoading(true);
    setError("");
    try {
      setData(await CsApi.open());   // 已结束的会话不会被复用，这就会得到一个新的
    } catch (err) {
      setError(err?.message || "开启新会话失败");
    } finally {
      setLoading(false);
    }
  }

  const head = STATUS[status] || STATUS.ai;
  const service = data?.service;

  return (
    <Drawer
      open={open}
      onClose={onClose}
      placement="right"
      width={400}
      closable={false}
      rootClassName="cs-drawer"
      styles={{ body: { padding: 0, display: "flex", flexDirection: "column" } }}
    >
      <header className="cs-head">
        <div className="cs-head-title">
          <CustomerServiceOutlined />
          <span>在线客服</span>
          <Tag className={`cs-badge ${head.cls}`} bordered={false}>{head.text}</Tag>
        </div>
        <button className="cs-close" onClick={onClose} aria-label="关闭"><CloseOutlined /></button>
      </header>

      <div className="cs-body" ref={listRef}>
        {loading && <div className="cs-center"><Spin /></div>}
        {error && !loading && <div className="cs-error">{error}</div>}

        {!loading && data && (
          <>
            {data.orders?.length > 0 && (
              <div className="cs-orders">
                {data.orders.map((order) => (
                  <a className="cs-order" key={order.order_no} href={`#/orders`}>
                    <div className="cs-order-top">
                      <span className="cs-order-no">{order.order_no}</span>
                      <em className="cs-order-status">{order.status_label}</em>
                    </div>
                    <div className="cs-order-mid">
                      {(order.item_names || []).join("、") || "商品"}
                      <b>¥{Number(order.amount || 0).toFixed(2)}</b>
                    </div>
                  </a>
                ))}
              </div>
            )}

            <div className="cs-stream">
              {data.messages.map((msg) => (
                <Bubble key={msg.id} msg={msg} />
              ))}
              {sending && <div className="cs-typing"><i /><i /><i /></div>}
            </div>
          </>
        )}
      </div>

      <footer className="cs-foot">
        {closed ? (
          <Button type="primary" block className="cs-new" onClick={restart}>新咨询</Button>
        ) : (
          <>
            <div className="cs-tools">
              <button className="cs-handoff" onClick={handoff} disabled={queued || status === "human"}>
                {status === "human" ? "人工已接入" : queued ? "排队中" : "转人工"}
              </button>
            </div>
            <div className="cs-input">
              <Input.TextArea
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder={queued ? "已转接人工，可先留言…" : "请描述您的问题…"}
                autoSize={{ minRows: 1, maxRows: 4 }}
                maxLength={500}
                onPressEnter={(e) => { if (!e.shiftKey) { e.preventDefault(); send(); } }}
              />
              <Button type="primary" icon={<SendOutlined />} loading={sending} onClick={send} />
            </div>
          </>
        )}
        <div className="cs-meta">
          服务时间 {service?.hours || "9:00–21:00"} · 热线 {service?.hotline || "400-000-8888"}
        </div>
      </footer>
    </Drawer>
  );
}

/** 一条消息：用户右侧红底、AI/坐席左侧白底、system 居中灰字 */
function Bubble({ msg }) {
  if (msg.role === "system") {
    return <div className="cs-system">{msg.content}</div>;
  }
  const mine = msg.role === "user";
  const cites = msg.meta?.citations || [];
  return (
    <div className={`cs-msg ${mine ? "is-mine" : ""}`}>
      <div className="cs-bubble">
        {msg.role === "agent" && <span className="cs-role">人工客服</span>}
        {msg.content}
        {cites.length > 0 && (
          <div className="cs-cite">参考：{[...new Set(cites.map((c) => c.doc.replace(/\.md$/, "")))].join("、")}</div>
        )}
      </div>
    </div>
  );
}
