import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Button, Card, Empty, Segmented, Spin, Table, Tag, Tooltip, message } from "antd";
import { ReloadOutlined } from "@ant-design/icons";
import dayjs from "dayjs";

import { DashboardApi } from "../api";
import RollNumber from "../components/RollNumber";
import { deltaText, fmtTime, money, ORDER_STATUS } from "../utils/format";
import "./dashboard.css";

/**
 * 把"最大值"抬到一个好看的刻度上，保证 Y 轴是 4 等分且刻度是整数。
 * 倍数阶梯里 3 和 4 不能省：只留 1/2/2.5/5/10 的话，
 * 数据顶到 1157 会被抬成 2000，柱子只剩一半高。
 */
function niceStep(raw) {
  if (raw <= 0) return 1;
  const exp = Math.floor(Math.log10(raw));
  const base = 10 ** exp;
  const n = raw / base;
  const mult = n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 3 ? 3 : n <= 4 ? 4 : n <= 5 ? 5 : n <= 8 ? 8 : 10;
  return mult * base;
}

function fmtAxis(v) {
  if (v >= 10000) {
    const w = v / 10000;
    return `${Number.isInteger(w) ? w : w.toFixed(1)} 万`;
  }
  return String(Math.round(v * 100) / 100);
}

/** 取上一次渲染的值，用来给 RollNumber 当滚动起点 */
function usePrevious(value) {
  const ref = useRef(undefined);
  useEffect(() => {
    ref.current = value;
  }, [value]);
  return ref.current;
}

/** 后端待办的 href 还是旧 HTML 的路径，翻成新路由 */
function todoTarget(href = "") {
  const query = href.includes("?") ? href.slice(href.indexOf("?")) : "";
  const base = href.includes("goods") ? "/goods" : "/orders";
  return base + query;
}

function KpiCard({ label, prefix, value, prev, extra }) {
  return (
    <Card className="kpi-card" styles={{ body: { padding: "14px 16px 13px" } }}>
      <div className="kpi-k">{label}</div>
      <div className="kpi-v">
        {prefix ? <span className="kpi-cur">{prefix}</span> : null}
        <RollNumber value={String(value)} previous={prev} />
      </div>
      <div className="kpi-d">{extra}</div>
    </Card>
  );
}

export default function Dashboard() {
  const [days, setDays] = useState(7);
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [stamp, setStamp] = useState("—");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await DashboardApi.overview(days);
      setData(res);
      setStamp(`更新于 ${dayjs().format("HH:mm:ss")}`);
    } catch {
      // 401 由拦截器跳登录，其余错误拦截器已经弹过提示
    } finally {
      setLoading(false);
    }
  }, [days]);

  useEffect(() => {
    load();
  }, [load]);

  const todayText = useMemo(() => {
    const d = dayjs();
    const week = ["日", "一", "二", "三", "四", "五", "六"][d.day()];
    return `今天 · ${d.format("YYYY-MM-DD")} 星期${week}`;
  }, []);

  // 上一轮的数值：刷新时从旧值滚到新值，而不是先归零再涨
  const p = {
    todayGmv: usePrevious(data && money(data.today.gmv)),
    totalGmv: usePrevious(data && money(data.total.gmv)),
    todayOrders: usePrevious(data && String(data.today.orders)),
    totalOrders: usePrevious(data && String(data.total.orders)),
    users: usePrevious(data && String(data.user_count)),
  };

  if (!data) {
    if (loading) {
      return (
        <div style={{ display: "grid", placeItems: "center", minHeight: 360 }}>
          <Spin size="large" />
        </div>
      );
    }
    return (
      <Empty description="看板数据加载失败" style={{ padding: 80 }}>
        <Button type="primary" onClick={load}>
          重新加载
        </Button>
      </Empty>
    );
  }

  const gmvDelta = deltaText(data.today.gmv, data.today.yesterday_gmv, "元");
  const ordDelta = deltaText(data.today.orders, data.today.yesterday_orders, "单");

  return (
    <div>
      <div className="dash-head">
        <span className="today">{todayText}</span>
        <span className="spacer" />
        <span className="stamp">{stamp}</span>
        <Button size="small" icon={<ReloadOutlined />} loading={loading} onClick={load}>
          刷新
        </Button>
      </div>

      {/* ===== 五个指标 ===== */}
      <div className="kpi-grid">
        <KpiCard
          label="今日 GMV"
          prefix="¥"
          value={money(data.today.gmv)}
          prev={p.todayGmv}
          extra={<span className={gmvDelta.type === "flat" ? "" : gmvDelta.type}>{gmvDelta.text}</span>}
        />
        <KpiCard
          label="累计 GMV"
          prefix="¥"
          value={money(data.total.gmv)}
          prev={p.totalGmv}
          extra={`有效订单 ${data.total.orders} 笔`}
        />
        <KpiCard
          label="今日订单"
          value={String(data.today.orders)}
          prev={p.todayOrders}
          extra={<span className={ordDelta.type === "flat" ? "" : ordDelta.type}>{ordDelta.text}</span>}
        />
        <KpiCard
          label="累计订单"
          value={String(data.total.orders)}
          prev={p.totalOrders}
          extra="不含退款 / 取消"
        />
        <KpiCard
          label="用户数"
          value={String(data.user_count)}
          prev={p.users}
          extra={data.new_users_today ? `今日新增 ${data.new_users_today}` : "今日无新增"}
        />
      </div>

      {/* ===== 主区：趋势 + 待办 ===== */}
      <div className="dash-main">
        <Card
          title={`近 ${days} 日销售额`}
          styles={{ body: { padding: 0 } }}
          extra={
            <Segmented
              size="small"
              value={days}
              onChange={setDays}
              options={[
                { label: "7 天", value: 7 },
                { label: "14 天", value: 14 },
                { label: "30 天", value: 30 },
              ]}
            />
          }
        >
          <TrendChart trend={data.trend} />
        </Card>

        <Card title="待办" styles={{ body: { padding: 0 } }}>
          {data.todo.length ? (
            <div className="todo-list">
              {data.todo.map((t) => (
                <Link className="todo-item" to={todoTarget(t.href)} key={t.key}>
                  <div>
                    <div className="k">{t.label}</div>
                    <div className="hint">{t.hint}</div>
                  </div>
                  <div className={`v ${t.count ? "on" : ""}`}>{t.count}</div>
                </Link>
              ))}
            </div>
          ) : (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无待办" style={{ padding: 24 }} />
          )}
        </Card>
      </div>

      {/* ===== 副区：最近订单 + 热销 ===== */}
      <div className="dash-sub">
        <Card
          title="最近订单"
          styles={{ body: { padding: 0 } }}
          extra={<Link to="/orders">全部订单 →</Link>}
        >
          <Table
            size="small"
            rowKey="order_no"
            pagination={false}
            dataSource={data.recent_orders}
            locale={{ emptyText: "还没有订单" }}
            columns={[
              {
                title: "订单号",
                dataIndex: "order_no",
                width: 190,
                render: (v) => (
                  <Link to={`/orders?keyword=${encodeURIComponent(v)}`} className="num">
                    {v}
                  </Link>
                ),
              },
              { title: "收货人", dataIndex: "receiver_name", width: 100 },
              {
                title: "金额",
                dataIndex: "amount",
                width: 100,
                align: "right",
                render: (v) => <span className="num">{money(v)}</span>,
              },
              {
                title: "状态",
                dataIndex: "status",
                width: 90,
                render: (s, row) => (
                  <Tag color={ORDER_STATUS[s]?.color || "default"}>{row.status_label || s}</Tag>
                ),
              },
              {
                title: "下单时间",
                dataIndex: "created_at",
                render: (v) => <span className="muted">{fmtTime(v)}</span>,
              },
            ]}
          />
        </Card>

        <Card title={`近 ${days} 日热销`} styles={{ body: { padding: 0 } }}>
          {data.top_goods.length ? (
            <div className="top-list">
              {data.top_goods.map((g, i) => {
                // 进度条按"第一名 = 100%"画，只是相对比较，不代表占比
                const maxQty = Math.max(1, ...data.top_goods.map((x) => x.quantity));
                return (
                  <div className="top-row" key={`${g.name}-${i}`}>
                    <div className={`top-rank ${i === 0 ? "top1" : ""}`}>{i + 1}</div>
                    <div className="top-main">
                      <div className="top-name" title={g.name}>
                        {g.name}
                      </div>
                      <div className="top-track">
                        <i style={{ width: `${Math.round((g.quantity / maxQty) * 100)}%` }} />
                      </div>
                    </div>
                    <div className="top-num">
                      <b>{g.quantity}</b> 件<div>¥{money(g.amount)}</div>
                    </div>
                  </div>
                );
              })}
            </div>
          ) : (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="这段时间还没有成交" style={{ padding: 24 }} />
          )}
        </Card>
      </div>
    </div>
  );
}

/** 手写柱状图：网格线、Y 轴、柱子共用 bottom 百分比，所以永远对齐 */
function TrendChart({ trend }) {
  const max = Math.max(0, ...trend.map((p) => p.amount));
  const hasData = max > 0;
  const step = niceStep(max / 4 || 1);
  const top = hasData ? step * 4 : 0;
  const sum = trend.reduce((s, p) => s + p.amount, 0);
  const orders = trend.reduce((s, p) => s + p.orders, 0);
  // 30 天时每根柱子都标日期会糊成一片，按间隔抽着标
  const every = trend.length <= 7 ? 1 : trend.length <= 14 ? 2 : 5;

  return (
    <>
      <div className="chart">
        <div className="chart-grid">
          {[0, 1, 2, 3, 4].map((i) => (
            <i key={i} className={i === 0 ? "base" : ""} style={{ bottom: `${i * 25}%` }} />
          ))}
        </div>

        {/* 全 0 时不标刻度：0/1/2/3/4 这种"刻度"只会让人以为页面算错了 */}
        <div className="chart-y">
          {hasData &&
            [4, 3, 2, 1, 0].map((i) => (
              <span key={i} style={{ bottom: `${i * 25}%` }}>
                {fmtAxis(step * i)}
              </span>
            ))}
        </div>

        <div className="chart-cols">
          {trend.map((p, i) => {
            const h = top > 0 ? (p.amount / top) * 100 : 0;
            const showDate = i % every === 0 || i === trend.length - 1;
            return (
              <div className="chart-col" key={p.date}>
                <Tooltip
                  title={
                    <>
                      {p.date} · {p.orders} 笔
                      <br />¥ <b>{money(p.amount)}</b>
                    </>
                  }
                >
                  <div className="chart-barwrap">
                    <div
                      className={`chart-bar ${p.amount > 0 ? "" : "zero"}`}
                      style={p.amount > 0 ? { height: `${Math.max(h, 1.5)}%` } : { height: 2 }}
                    />
                  </div>
                </Tooltip>
                <div className="chart-x">{showDate ? p.date.slice(5) : ""}</div>
              </div>
            );
          })}
        </div>

        {sum === 0 && <div className="chart-empty">这段时间还没有成交</div>}
      </div>

      <div className="chart-foot">
        <span>
          区间合计 ¥ <b>{money(sum)}</b>
        </span>
        <span>
          共 <b>{orders}</b> 笔
        </span>
        <span>
          日均 ¥ <b>{money(sum / (trend.length || 1))}</b>
        </span>
        <span className="spacer" />
        <span>仅统计有效订单（不含退款 / 取消）</span>
      </div>
    </>
  );
}
