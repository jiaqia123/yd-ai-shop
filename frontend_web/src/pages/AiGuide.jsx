import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Alert, App as AntApp, Spin } from "antd";
import { ArrowLeftOutlined, AudioMutedOutlined, AudioOutlined, RobotOutlined, SendOutlined, SoundOutlined } from "@ant-design/icons";
import { useAuth } from "../auth/AuthContext";
import { useShop } from "../context/ShopContext";
import { GuideApi, GUIDE_SESSION_KEY, requestId } from "../api/ai-guide";
import { CheckoutCard, GoodsSelection, Recommendations } from "../components/ai-guide/GuideCards";
import { useVoiceGuide } from "../components/ai-guide/useVoiceGuide";
import VoiceSignal from "../components/ai-guide/VoiceSignal";
import "./ai-guide.css";

export default function AiGuide() {
  const { user, checking } = useAuth();
  const { applyCount, refreshCartCount } = useShop();
  const { message } = AntApp.useApp();
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [unavailable, setUnavailable] = useState("");
  const [now, setNow] = useState(Date.now());
  const [retry, setRetry] = useState(null);
  const [pendingMessages, setPendingMessages] = useState([]);
  const bottom = useRef(null);
  const mounted = useRef(true);
  const sending = useRef(false);
  const queued = useRef(null);   // 上一轮还没回来时又收到的下一句（语音打断时会发生）
  const epoch = useRef(0);
  const login = () => navigate("/login", { state: { from: "/ai-guide" } });
  // 语音：识别出的文字直接走原来的文字通道（商品卡片、下单流程全都不变），
  // 导购的回复文字再交给它播报。send 是函数声明，会提升，这里赋值没问题。
  const sendText = useRef(() => {});
  const voice = useVoiceGuide({ onText: (text) => sendText.current(text) });
  const voiceRef = useRef(voice);
  voiceRef.current = voice;
  useEffect(() => { mounted.current = true; const timer = setInterval(() => setNow(Date.now()), 1000); return () => { mounted.current = false; clearInterval(timer); }; }, []);
  useEffect(() => { bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [data?.messages?.length, pendingMessages.length, busy]);

  useEffect(() => {
    if (checking) return;
    let alive = true;
    const currentEpoch = ++epoch.current;
    setData(null); setLoading(true); setRetry(null); setPendingMessages([]);
    async function init() {
      try {
        const status = await GuideApi.status();
        if (!status.enabled) { if (alive) setUnavailable("智能导购尚未开启，请先在商城选购。"); return; }
        let saved;
        try { saved = JSON.parse(sessionStorage.getItem(GUIDE_SESSION_KEY) || "null"); } catch { saved = null; }
        let next;
        if (saved?.id && saved.owner === "guest" && user) {
          try { next = await GuideApi.claim(saved.id); } catch { next = await GuideApi.create(); }
        } else if (saved?.id && saved.owner === (user?.id || "guest")) {
          try { next = await GuideApi.read(saved.id); } catch { next = await GuideApi.create(); }
        } else next = await GuideApi.create();
        if (alive && epoch.current === currentEpoch) {
          sessionStorage.setItem(GUIDE_SESSION_KEY, JSON.stringify({ id: next.session_id, owner: user?.id || "guest" }));
          setData(next); setUnavailable(status.configured ? "" : "模型密钥尚未配置，请联系商城运营方。");
        }
      } catch { if (alive) setUnavailable("导购暂时不可用，请稍后重试。"); }
      finally { if (alive) setLoading(false); }
    }
    init();
    return () => { alive = false; };
  }, [user?.id, checking]);

  const apply = (next) => {
    setData((old) => !old || next.session_revision >= old.session_revision ? next : old);
    const received = new Set((next.messages || []).map((m) => m.client_request_id).filter(Boolean));
    setPendingMessages((old) => old.filter((m) => m.session_id !== next.session_id || !received.has(m.client_request_id)));
    for (const e of next.events || []) if (e.type === "cart_updated" && typeof e.data.count === "number") applyCount(e.data.count);
  };
  async function send(payload) {
    if (!data) return;
    if (sending.current) {
      // 这一轮还没回来时用户又开口了（语音里最常见：一边听回答一边插话）。
      // 直接 return 会让这句话凭空消失 —— 文字框此时是禁用的，但麦克风一直开着。
      // 先记下来，等这轮收尾立刻发出去；气泡也立刻上屏，别让人以为没听见。
      if (payload?.text) {
        const q = { client_request_id: payload.client_request_id || requestId(), ...payload };
        queued.current = q;
        setPendingMessages((old) => [...old.filter((m) => m.client_request_id !== q.client_request_id), {
          id: `pending-${q.client_request_id}`, client_request_id: q.client_request_id,
          session_id: data.session_id, role: "user", text: q.text,
        }]);
      }
      return;
    }
    sending.current = true; setBusy(true); setRetry(null);
    // 用户开了新的一轮，上一轮的播报就别念了（语音打断已经停过一次，这里兜文字输入的情况）
    voiceRef.current.stopSpeaking?.();
    const ownerEpoch = epoch.current;
    const body = { client_request_id: requestId(), ...payload };
    if (body.text) {
      setInput("");
      setPendingMessages((old) => [...old.filter((m) => m.client_request_id !== body.client_request_id), {
        id: `pending-${body.client_request_id}`, client_request_id: body.client_request_id,
        session_id: data.session_id, role: "user", text: body.text,
      }]);
    }
    try {
      const next = await GuideApi.send(data.session_id, body);
      if (mounted.current && ownerEpoch === epoch.current) {
        apply(next);
        setPendingMessages((old) => old.filter((m) => m.client_request_id !== body.client_request_id));
        // 只播报这一轮新出现的回复，历史消息不重播
        const reply = [...(next.messages || [])].reverse().find((m) => m.role === "assistant" && m.text);
        if (reply) voiceRef.current.speak(reply.text);
      }
    } catch {
      if (mounted.current && ownerEpoch === epoch.current) {
        setRetry(body);
        try {
          const next = await GuideApi.read(data.session_id);
          if (mounted.current && ownerEpoch === epoch.current) apply(next);
        } catch { /* 保留可重试请求ID与消息 */ }
      }
    } finally {
      sending.current = false;
      if (mounted.current) setBusy(false);
      // 这轮收尾了：如果期间攒下了用户说的话，接着发（让它先答完，再答下一句）
      const next = queued.current;
      queued.current = null;
      if (next && mounted.current) send(next);
    }
  }
  sendText.current = (text) => { if (text) send({ text }); };
  const action = (a) => send({ action: a });
  const preview = data?.view_state?.checkout_preview;
  const receivedIds = new Set((data?.messages || []).map((m) => m.client_request_id).filter(Boolean));
  const messages = [...(data?.messages || []), ...pendingMessages.filter((m) => m.session_id === data?.session_id && !receivedIds.has(m.client_request_id))];
  async function confirm() {
    if (sending.current || !preview) return;
    sending.current = true; setBusy(true);
    try {
      const res = await GuideApi.confirm({ preview_id: preview.preview_id, revision: preview.revision, client_request_id: requestId() });
      await refreshCartCount(); navigate(res.pay_path);
    } catch {
      message.info("请查看最新确认卡；如已创建订单，可在我的订单中继续支付。");
      try { apply(await GuideApi.read(data.session_id)); } catch { /* 全局错误已展示 */ }
    } finally { sending.current = false; if (mounted.current) setBusy(false); }
  }
  return <div className="guide-shell">
    <header className="guide-top"><Link to="/home"><ArrowLeftOutlined /> 返回商城</Link><strong><RobotOutlined /> 云东AI购导购助手</strong>
      {user ? <Link to="/member/orders">{user.nickname || user.username}</Link> : <button onClick={login}>请登录</button>}</header>
    {loading ? <div className="guide-loading"><Spin /></div> : <div className="guide-layout">
      <main className="guide-chat">
        <div className="guide-messages" aria-live="polite">
          <div className="guide-welcome"><span className="guide-avatar"><RobotOutlined /></span><h1>好物怎么选，聊聊就知道</h1><p>告诉我想买什么、预算和使用场景，我来帮你找商品、比规格。</p></div>
          {unavailable && <Alert type="info" message={unavailable} showIcon />}
          {messages.map((m) => <article key={m.id} className={`guide-message ${m.role}`}><div className="guide-bubble">{m.text}</div>
            {(m.events || []).map((e) => e.type === "recommendations" ? <Recommendations key={e.id} data={e.data} onAction={action} busy={busy} /> :
              e.type === "goods_detail" ? <GoodsSelection key={e.id} goods={e.data} onAction={action} busy={busy} /> :
              e.type === "login_required" ? <button key={e.id} className="guide-login" onClick={login}>登录后继续</button> :
              e.type === "address_options" ? <div className="guide-address-options" key={e.id}>{e.data.map((a, i) => <button key={a.id} disabled={busy}
                onClick={() => action({ type: "change_address", address_id: a.id, ...(preview && !data?.view_state?.pending_checkout ? { preview_id: preview.preview_id, revision: preview.revision } : {}) })}>{i + 1}. {a.region_text} · {a.receiver} · {a.tag || a.detail}</button>)}</div> :
              e.type === "address_required" ? <Link key={e.id} to="/member/address">前往管理收货地址</Link> : null)}
          </article>)}
          {busy && <div className="guide-working"><Spin size="small" /> 正在核对商品信息…</div>}
          {retry && <div className="guide-retry">上次请求未确认完成。<button disabled={busy} onClick={() => send(retry)}>查看或重试上次请求</button></div>}
          <div ref={bottom} />
        </div>
        <form className="guide-composer" onSubmit={(e) => { e.preventDefault(); if (input.trim()) send({ text: input.trim() }); }}>
          <VoiceSignal active={voice.on && voice.hearing} levelRef={voice.levelRef} />
          <div className="guide-quick">{["300以内黑色通勤运动鞋", "帮我选一款耳机", "换一批"].map((q) => <button type="button" key={q} disabled={busy || !data || !!unavailable} onClick={() => send({ text: q })}>{q}</button>)}</div>
          <div className="guide-input"><textarea value={input} maxLength={2000} placeholder="想买什么，直接告诉我" rows={2} disabled={busy || !data || !!unavailable} onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); if (input.trim()) send({ text: input.trim() }); } }} />
            <button type="button" className={`guide-mic${voice.on ? " is-on" : ""}${voice.state === "speaking" ? " is-speaking" : ""}`}
              aria-label={voice.on ? "关闭语音对话" : "语音对话"} title={voice.on ? "关闭语音对话" : "语音对话"}
              onClick={voice.toggle} disabled={!data || !!unavailable}>
              {voice.state === "speaking" ? <SoundOutlined /> : voice.on ? <AudioOutlined /> : <AudioMutedOutlined />}
            </button>
            <button type="submit" aria-label="发送" disabled={busy || !input.trim() || !data || !!unavailable}><SendOutlined /></button></div>
          <span className={`guide-composer-hint${voice.on ? " is-voice" : ""}`}>
            {voice.on ? voice.hint || "我在听，说完停顿一下" : "价格与库存以查询结果为准，付款前由你确认。"}
          </span>
        </form>
      </main>
      <aside className="guide-sidebar"><section><h2>当前推荐</h2>{data?.view_state?.recommendations?.items?.length ? <Recommendations data={data.view_state.recommendations} onAction={action} busy={busy} /> : <p className="guide-empty">聊聊你的需求，为你精选合适商品。</p>}</section>
        <section><h2>待确认订单</h2>{preview ? <CheckoutCard preview={preview} busy={busy} now={now} onConfirm={confirm}
          onAddress={(address_id) => action({ type: "change_address", address_id, preview_id: preview.preview_id, revision: preview.revision })} /> : <p className="guide-empty">选好规格并准备下单后，确认卡会显示在这里。</p>}</section>
        <section><h2>购物车 / 订单</h2><div className="guide-side-links"><Link to="/cart">查看购物车 ›</Link><Link to="/member/orders">我的订单 ›</Link></div></section>
        <Link className="guide-customer" to="/home?customer_service=1">售后政策请咨询首页右侧「客服」</Link>
      </aside>
    </div>}
  </div>;
}
