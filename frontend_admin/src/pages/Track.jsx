/* 行为分析：埋点事件流的聚合展示。
   数字口径全部来自后端 /admin/track/overview（track_service.py），
   页面不做任何二次计算 —— 和看板同一条纪律：这里只负责显示。 */
import { useCallback, useEffect, useRef, useState } from "react";
import { Button, Card, DatePicker, Empty, Input, Segmented, Select, Spin, Table, Tag, Tooltip } from "antd";
import { FundOutlined, ReloadOutlined } from "@ant-design/icons";
import dayjs from "dayjs";

import { AdminTrackApi } from "../api";
import RollNumber from "../components/RollNumber";
import { fmtTime } from "../utils/format";
import "./dashboard.css"; // 复用手写柱状图的 .chart-* 几何样式（Vite 全局打包，模块会去重）
import "./track.css";

/* 事件中文名与标签配色。与后端 schemas/track.py 的白名单一一对应，
   后端加了新事件这里没配色时 antd 退化成默认色，不会报错 */
const EVENTS = {
  page_view: { label: "浏览页面", color: "blue" },
  search: { label: "搜索", color: "geekblue" },
  goods_view: { label: "浏览商品", color: "cyan" },
  add_to_cart: { label: "加购", color: "orange" },
  favorite: { label: "收藏", color: "magenta" },
  banner_click: { label: "点击轮播", color: "purple" },
  checkout_start: { label: "进入结算", color: "gold" },
  order_create: { label: "下单", color: "volcano" },
  pay_success: { label: "支付", color: "green" },
  login: { label: "登录", color: "default" },
};

const eventLabel = (k) => EVENTS[k]?.label || k;

/** 取上一次渲染的值，给 RollNumber 当滚动起点（同 Dashboard 的做法） */
function usePrevious(value) {
  const ref = useRef(undefined);
  useEffect(() => {
    ref.current = value;
  }, [value]);
  return ref.current;
}

function KpiCard({ label, value, prev, extra }) {
  return (
    <Card className="tk-card" styles={{ body: { padding: "13px 16px 12px" } }}>
      <div className="tk-k">{label}</div>
      <div className="tk-v">
        <RollNumber value={String(value)} previous={prev} />
      </div>
      <div className="tk-d">{extra}</div>
    </Card>
  );
}

/** 手写柱状图（浏览量）。与 Dashboard 的 TrendChart 同一套几何：
    网格线、Y 轴、柱子共用 bottom 百分比，永远对齐 */
function PvChart({ trend }) {
  const max = Math.max(0, ...trend.map((p) => p.pv));
  const hasData = max > 0;
  const top = hasData ? Math.ceil(max / 4) * 4 : 0;
  const every = trend.length <= 7 ? 1 : trend.length <= 14 ? 2 : 5;
  const sum = trend.reduce((s, p) => s + p.pv, 0);

  return (
    // 外层必须挂 .chart（dashboard.css 里定义了 position:relative + 高度），
    // .chart-grid / .chart-y / .chart-cols 全是锚着它定位的，换了类名几何就散了
    <div className="chart tk-chart">
      <div className="chart-grid">
        {[0, 1, 2, 3, 4].map((i) => (
          <i key={i} className={i === 0 ? "base" : ""} style={{ bottom: `${i * 25}%` }} />
        ))}
      </div>
      <div className="chart-y">
        {hasData &&
          [4, 3, 2, 1, 0].map((i) => (
            <span key={i} style={{ bottom: `${i * 25}%` }}>
              {top ? (top / 4) * i : 0}
            </span>
          ))}
      </div>
      <div className="chart-cols">
        {trend.map((p, i) => {
          const h = top > 0 ? (p.pv / top) * 100 : 0;
          const showDate = i % every === 0 || i === trend.length - 1;
          return (
            <div className="chart-col" key={p.date}>
              <Tooltip title={`${p.date} · 浏览 ${p.pv} · 访客 ${p.uv}`}>
                <div className="chart-barwrap">
                  <div
                    className={`chart-bar ${p.pv > 0 ? "" : "zero"}`}
                    style={p.pv > 0 ? { height: `${Math.max(h, 1.5)}%` } : { height: 2 }}
                  />
                </div>
              </Tooltip>
              <div className="chart-x">{showDate ? p.date.slice(5) : ""}</div>
            </div>
          );
        })}
      </div>
      {sum === 0 && <div className="chart-empty">这段时间还没有浏览记录</div>}
    </div>
  );
}

/** 转化漏斗（横条）。第一级为 0 时整列显示 "—"，别算出 NaN */
function Funnel({ funnel }) {
  return (
    <div className="tk-funnel">
      {funnel.map((s) => (
        <div className="tk-fstep" key={s.key}>
          <span className="tk-fname">{s.label}</span>
          {s.count > 0 ? (
            <>
              <div className="tk-fbarwrap">
                <div className="tk-fbar" style={{ width: `${Math.max(s.rate * 100, 2)}%` }} />
              </div>
              <span className="tk-fnum">
                <b>{s.count}</b>
                {(s.rate * 100).toFixed(1)}%
              </span>
            </>
          ) : (
            <>
              <div className="tk-fbarwrap" />
              <span className="tk-fnum">—</span>
            </>
          )}
        </div>
      ))}
      <div className="tk-funnil-note">
        漏斗按「访客」去重统计（做过该动作的设备数），与订单表口径不同：
        订单表是当前状态快照，事件流是历史事实。第一级是「浏览商品」，
        不用首页 PV 当分母 —— 刷首页的人会把转化率稀释到没法看。
      </div>
    </div>
  );
}

function RankList({ items, nameKey = "name" }) {
  if (!items?.length) {
    return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无数据" style={{ padding: "24px 0" }} />;
  }
  return (
    <div>
      {items.map((it, i) => (
        <div className="tk-rank-item" key={i}>
          <span className="tk-rank-no">{i + 1}</span>
          <span className="tk-rank-name" title={it[nameKey] ?? ""}>
            {nameKey === "name" && it.goods_id
              ? it.name || `#${it.goods_id}（已删除）`
              : it[nameKey] || "(空)"}
          </span>
          <span className="tk-rank-pv">{it.pv} 次</span>
        </div>
      ))}
    </div>
  );
}

export default function Track() {
  const [days, setDays] = useState(7);
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [stamp, setStamp] = useState("—");

  // ===== 明细表的筛选与分页 =====
  const [filters, setFilters] = useState({ event: null, path: "", range: null });
  const [list, setList] = useState({ total: 0, items: [] });
  const [page, setPage] = useState(1);
  const [listLoading, setListLoading] = useState(true);
  const PAGE_SIZE = 15;

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await AdminTrackApi.overview(days);
      setData(res);
      setStamp(`更新于 ${dayjs().format("HH:mm:ss")}`);
    } catch {
      // 401 由拦截器跳登录，其余错误拦截器已弹过提示
    } finally {
      setLoading(false);
    }
  }, [days]);

  const loadList = useCallback(async () => {
    setListLoading(true);
    try {
      const [start, end] = filters.range || [];
      const res = await AdminTrackApi.events({
        event: filters.event,
        path: filters.path.trim(),
        start: start ? start.format("YYYY-MM-DD") : undefined,
        end: end ? end.format("YYYY-MM-DD") : undefined,
        page,
        limit: PAGE_SIZE,
      });
      setList(res || { total: 0, items: [] });
    } catch {
      setList({ total: 0, items: [] });
    } finally {
      setListLoading(false);
    }
  }, [filters, page]);

  useEffect(() => {
    load();
  }, [load]);
  useEffect(() => {
    loadList();
  }, [loadList]);

  const c = data?.cards;
  const p = {
    pvToday: usePrevious(c && String(c.pv_today)),
    uvToday: usePrevious(c && String(c.uv_today)),
    eventsToday: usePrevious(c && String(c.events_today)),
    pvTotal: usePrevious(c && String(c.pv_total)),
  };

  const columns = [
    {
      title: "时间",
      width: 130,
      // 后端存 UTC 带时区，dayjs 解析后 format 出的是浏览器本地时间（不自欺 8 小时）
      render: (_, r) => <span style={{ fontVariantNumeric: "tabular-nums" }}>{fmtTime(r.created_at)}</span>,
    },
    {
      title: "事件",
      width: 96,
      render: (_, r) => <Tag color={EVENTS[r.event]?.color}>{eventLabel(r.event)}</Tag>,
    },
    {
      title: "路径",
      width: 170,
      ellipsis: true,
      render: (_, r) => <span className="tk-path">{r.path || "-"}</span>,
    },
    {
      title: "商品",
      width: 150,
      ellipsis: true,
      render: (_, r) =>
        r.goods_id ? r.goods_name || `#${r.goods_id}（已删除）` : "-",
    },
    {
      title: "附加信息",
      width: 220,
      render: (_, r) => {
        const text = JSON.stringify(r.props || {});
        return Object.keys(r.props || {}).length ? (
          <Tooltip title={<pre style={{ margin: 0, maxHeight: 260, overflow: "auto" }}>{text}</pre>}>
            <span className="tk-props">{text}</span>
          </Tooltip>
        ) : (
          "-"
        );
      },
    },
    {
      title: "用户",
      width: 70,
      render: (_, r) => (r.user_id ? `#${r.user_id}` : <span style={{ color: "var(--text-3)" }}>游客</span>),
    },
    {
      title: "访客 id",
      width: 120,
      ellipsis: true,
      render: (_, r) => <span className="tk-visitor">{r.visitor_id?.slice(0, 12)}…</span>,
    },
  ];

  return (
    <div className="tk-page">
      <div className="tk-head">
        <FundOutlined />
        行为分析
        <span className="tk-sub">前台埋点事件流 · 越早接入越早攒数据</span>
        <span className="tk-stamp">{stamp}</span>
        <Segmented
          value={days}
          onChange={(v) => setDays(Number(v))}
          options={[
            { label: "近 7 天", value: 7 },
            { label: "近 14 天", value: 14 },
            { label: "近 30 天", value: 30 },
          ]}
        />
        <Button size="small" icon={<ReloadOutlined />} onClick={load} loading={loading} />
      </div>

      {!data ? (
        <div style={{ display: "grid", placeItems: "center", minHeight: 360 }}>
          {loading ? <Spin size="large" /> : <Empty description="行为分析数据加载失败" />}
        </div>
      ) : (
        <>
          {/* ===== 四张指标卡 ===== */}
          <div className="tk-kpis">
            <KpiCard label="今日浏览（PV）" value={c.pv_today} prev={p.pvToday} extra="今日 page_view 事件数" />
            <KpiCard
              label="今日访客（UV）"
              value={c.uv_today}
              prev={p.uvToday}
              extra={`按设备去重 · 登录用户 ${c.uv_user_today}`}
            />
            <KpiCard label="今日事件" value={c.events_today} prev={p.eventsToday} extra="全部行为（含浏览）" />
            <KpiCard label="累计浏览（PV）" value={c.pv_total} prev={p.pvTotal} extra="上线以来的全部浏览" />
          </div>

          {/* ===== 趋势 + 漏斗 ===== */}
          <div className="tk-grid">
            <Card className="tk-panel" title={`近 ${days} 天浏览量`}>
              <PvChart trend={data.trend} />
            </Card>
            <Card className="tk-panel" title={`转化漏斗（近 ${days} 天，按访客去重）`}>
              <Funnel funnel={data.funnel} />
            </Card>
          </div>

          {/* ===== 热门榜 ===== */}
          <div className="tk-rank">
            <Card className="tk-panel" title={`热门页面（近 ${days} 天 Top 10）`}>
              <RankList items={data.top_pages} nameKey="path" />
            </Card>
            <Card className="tk-panel" title={`热门商品（近 ${days} 天 Top 10）`}>
              <RankList items={data.top_goods} nameKey="name" />
            </Card>
          </div>

          {/* ===== 事件明细 ===== */}
          <Card
            className="tk-panel"
            title="事件明细"
            extra={
              <span style={{ fontSize: 12, color: "var(--text-3)" }}>
                共 {list.total} 条
              </span>
            }
          >
            <div className="tk-filter">
              <Select
                allowClear
                placeholder="全部事件"
                style={{ minWidth: 140 }}
                value={filters.event}
                onChange={(v) => {
                  setPage(1);
                  setFilters((f) => ({ ...f, event: v ?? null }));
                }}
                options={Object.entries(EVENTS).map(([k, v]) => ({ value: k, label: v.label }))}
              />
              <Input
                allowClear
                placeholder="路径包含…（如 /goods）"
                style={{ width: 200 }}
                value={filters.path}
                onChange={(e) => {
                  setPage(1);
                  setFilters((f) => ({ ...f, path: e.target.value }));
                }}
              />
              <DatePicker.RangePicker
                value={filters.range}
                onChange={(v) => {
                  setPage(1);
                  setFilters((f) => ({ ...f, range: v }));
                }}
                allowEmpty={[false, true]}
              />
            </div>
            <Table
              size="small"
              rowKey="id"
              loading={listLoading}
              columns={columns}
              dataSource={list.items}
              scroll={{ x: 960 }}
              pagination={{
                current: page,
                pageSize: PAGE_SIZE,
                total: list.total,
                showSizeChanger: false,
                onChange: setPage,
              }}
            />
          </Card>
        </>
      )}
    </div>
  );
}
