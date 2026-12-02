import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Alert,
  Button,
  Card,
  DatePicker,
  Empty,
  Input,
  Segmented,
  Space,
  Spin,
  Switch,
  Tag,
  Tooltip,
} from "antd";
import {
  CheckCircleTwoTone,
  ExclamationCircleTwoTone,
  LineChartOutlined,
  LoadingOutlined,
  ThunderboltOutlined,
} from "@ant-design/icons";
import dayjs from "dayjs";

import { AnalysisApi } from "../api";
import { fmtTime } from "../utils/format";
import "./analysis.css";

/**
 * 经营分析中心：Supervisor 多智能体
 *
 * 页面只做三件事，别在这里算指标 —— 数字全部来自后端快照：
 *   1. 建任务（POST 立刻返回 run_id，报告靠轮询）
 *   2. 把 events 映射成角色卡状态（谁在跑、谁跑完了、谁失败）
 *   3. 渲染 Markdown 报告
 *
 * 为什么报告自己写个极简 Markdown 渲染：
 *   报告结构固定（二级标题 / 表格 / 列表 / 引用），引入 marked + dompurify
 *   为了这几个元素加两个依赖不值得。后端输出是自家模型生成的、限定章节，
 *   这里只做白名单解析，不执行 HTML。
 */

const PRESETS = [
  { label: "近 7 天", value: 7 },
  { label: "近 14 天", value: 14 },
  { label: "近 30 天", value: 30 },
];

const ROLES = [
  { key: "supervisor", name: "分析任务主管", node: "supervisor", desc: "规则派发销售 / 漏斗 / 商品三路" },
  { key: "sales", name: "销售分析师", node: "analyst_sales", desc: "解读成交额、单量、客单价与波动" },
  { key: "funnel", name: "漏斗分析师", node: "analyst_funnel", desc: "定位下单到完成的最大流失环节" },
  { key: "goods", name: "商品分析师", node: "analyst_goods", desc: "热销结构、库存告急与滞销" },
];

const TAIL = [
  { key: "critic", name: "数据核验" },
  { key: "retry", name: "失败重试" },
  { key: "reporter", name: "综合报告" },
];

const RUN_STATUS = {
  queued: { text: "排队中", color: "default" },
  running: { text: "分析中", color: "processing" },
  succeeded: { text: "已完成", color: "success" },
  failed: { text: "失败", color: "error" },
};

/** node → 最后一次事件，用来点亮角色卡 */
function useNodeStates(events = []) {
  return useMemo(() => {
    const map = {};
    for (const ev of events) {
      if (ev?.node) map[ev.node] = ev;
    }
    return map;
  }, [events]);
}

/* ---------------- 极简 Markdown：只认报告里实际出现的语法 ---------------- */

function inline(text) {
  // **加粗** 分段，其余按纯文本渲染；不解析链接与 HTML
  const parts = String(text).split(/(\*\*[^*]+\*\*)/g);
  return parts.map((part, i) =>
    part.startsWith("**") && part.endsWith("**") ? (
      <strong key={i}>{part.slice(2, -2)}</strong>
    ) : (
      <span key={i}>{part}</span>
    )
  );
}

function isDivider(line) {
  return /^\|?[\s:|-]+\|?$/.test(line) && line.includes("-");
}

function parseTable(rows) {
  const cells = rows
    .filter((r) => !isDivider(r))
    .map((r) => r.replace(/^\||\|$/g, "").split("|").map((c) => c.trim()));
  if (!cells.length) return null;
  const [head, ...body] = cells;
  return (
    <table className="an-md-table">
      <thead>
        <tr>{head.map((c, i) => <th key={i}>{inline(c)}</th>)}</tr>
      </thead>
      <tbody>
        {body.map((row, ri) => (
          <tr key={ri}>{row.map((c, ci) => <td key={ci}>{inline(c)}</td>)}</tr>
        ))}
      </tbody>
    </table>
  );
}

function Markdown({ text }) {
  const blocks = useMemo(() => {
    const lines = String(text || "").split("\n");
    const out = [];
    let i = 0;
    while (i < lines.length) {
      const line = lines[i];
      const trimmed = line.trim();

      if (!trimmed) {
        i += 1;
        continue;
      }
      if (trimmed.startsWith("|")) {
        const rows = [];
        while (i < lines.length && lines[i].trim().startsWith("|")) {
          rows.push(lines[i].trim());
          i += 1;
        }
        const table = parseTable(rows);
        if (table) out.push(<div className="an-md-table-wrap" key={out.length}>{table}</div>);
        continue;
      }
      if (trimmed.startsWith("### ")) {
        out.push(<h4 key={out.length}>{inline(trimmed.slice(4))}</h4>);
        i += 1;
        continue;
      }
      if (trimmed.startsWith("## ")) {
        out.push(<h3 key={out.length}>{inline(trimmed.slice(3))}</h3>);
        i += 1;
        continue;
      }
      if (trimmed.startsWith("> ")) {
        out.push(<blockquote key={out.length}>{inline(trimmed.slice(2))}</blockquote>);
        i += 1;
        continue;
      }
      if (/^[-*]\s+/.test(trimmed)) {
        const items = [];
        while (i < lines.length && /^[-*]\s+/.test(lines[i].trim())) {
          items.push(lines[i].trim().replace(/^[-*]\s+/, ""));
          i += 1;
        }
        out.push(<ul key={out.length}>{items.map((t, k) => <li key={k}>{inline(t)}</li>)}</ul>);
        continue;
      }
      if (/^\d+\.\s+/.test(trimmed)) {
        const items = [];
        while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
          items.push(lines[i].trim().replace(/^\d+\.\s+/, ""));
          i += 1;
        }
        out.push(<ol key={out.length}>{items.map((t, k) => <li key={k}>{inline(t)}</li>)}</ol>);
        continue;
      }
      // 普通段落：连续非空行合并成一段，避免一行一个 <p> 拉出巨大行距
      const para = [trimmed];
      i += 1;
      while (i < lines.length && lines[i].trim() && !/^(#|\||>|[-*]\s|\d+\.\s)/.test(lines[i].trim())) {
        para.push(lines[i].trim());
        i += 1;
      }
      out.push(<p key={out.length}>{inline(para.join(" "))}</p>);
    }
    return out;
  }, [text]);

  if (!text) return <Empty description="还没有报告" image={Empty.PRESENTED_IMAGE_SIMPLE} />;
  return <div className="an-markdown">{blocks}</div>;
}

/* ---------------- 角色卡 ---------------- */

function RoleCard({ role, event, report, finished }) {
  const status = event?.status;
  const headline = report?.headline;
  const error = report?.error || event?.error;

  let icon = <span className="an-dot" />;
  if (status === "running") icon = <LoadingOutlined className="an-spin" />;
  else if (status === "done" || (finished && headline)) icon = <CheckCircleTwoTone twoToneColor="#00b42a" />;
  else if (status === "error" || error) icon = <ExclamationCircleTwoTone twoToneColor="#f53f3f" />;

  const cls = status === "running" ? "is-running" : status === "done" || (finished && headline) ? "is-done" : status === "error" ? "is-error" : "";

  return (
    <div className={`an-role ${cls}`}>
      <div className="an-role-head">
        <span className="an-role-name">
          {icon}
          {role.name}
        </span>
        <Tag bordered={false} color={status === "error" ? "error" : status === "running" ? "processing" : status === "done" || (finished && headline) ? "success" : "default"}>
          {status === "error" ? "失败" : status === "running" ? "分析中" : status === "done" || (finished && headline) ? "已完成" : "等待"}
        </Tag>
      </div>
      <div className="an-role-body">
        {error ? <span className="an-role-error">{error}</span> : headline || <span className="an-muted">{role.desc}</span>}
      </div>
      {report?.findings?.length > 0 && (
        <ul className="an-role-findings">
          {report.findings.slice(0, 2).map((f, i) => <li key={i}>{f}</li>)}
        </ul>
      )}
    </div>
  );
}

/* ---------------- 页面 ---------------- */

export default function Analysis() {
  const [days, setDays] = useState(7);
  const [range, setRange] = useState(null);
  const [note, setNote] = useState("");
  const [ruleMode, setRuleMode] = useState(false);
  const [run, setRun] = useState(null);
  const [history, setHistory] = useState([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const timer = useRef(null);

  const nodeStates = useNodeStates(run?.events);
  const running = run?.status === "queued" || run?.status === "running";

  const loadHistory = useCallback(async () => {
    setHistoryLoading(true);
    try {
      const res = await AnalysisApi.list({ page: 1, limit: 12 });
      setHistory(res.items || []);
    } catch {
      // 错误提示由拦截器统一弹
    } finally {
      setHistoryLoading(false);
    }
  }, []);

  const loadDetail = useCallback(async (id) => {
    try {
      const detail = await AnalysisApi.detail(id);
      setRun(detail);
      return detail;
    } catch {
      return null;
    }
  }, []);

  // 首次进入：先看最近一次成功的分析，没有就空着
  useEffect(() => {
    (async () => {
      try {
        const latest = await AnalysisApi.latest();
        if (latest) setRun(latest);
      } catch {
        // 404/空都当没有历史
      }
      loadHistory();
    })();
  }, [loadHistory]);

  // 轮询：只在跑的时候开，进终态立刻停 —— 否则页面挂着会一直打接口
  useEffect(() => {
    if (!running || !run?.id) return undefined;
    timer.current = setInterval(async () => {
      const detail = await loadDetail(run.id);
      if (detail && (detail.status === "succeeded" || detail.status === "failed")) {
        clearInterval(timer.current);
        loadHistory();
      }
    }, 1500);
    return () => clearInterval(timer.current);
  }, [running, run?.id, loadDetail, loadHistory]);

  async function submit() {
    setSubmitting(true);
    try {
      const payload = range
        ? { start: range[0].format("YYYY-MM-DD"), end: range[1].format("YYYY-MM-DD"), note: note || null, engine: ruleMode ? "rule" : "auto" }
        : { days, note: note || null, engine: ruleMode ? "rule" : "auto" };
      const created = await AnalysisApi.create(payload);
      setRun({ ...created, reports: {}, events: [] });
    } catch {
      // 拦截器已提示（如"已有分析在跑"）
    } finally {
      setSubmitting(false);
    }
  }

  const reports = run?.reports || {};
  const finished = run?.status === "succeeded";
  const rangeText = run ? `${run.start_at} ~ ${run.end_at}（${run.days} 天）` : "";

  return (
    <div className="an-page">
      <div className="an-head">
        <div className="an-title">
          <LineChartOutlined />
          <span>经营分析中心</span>
          <span className="an-sub">Supervisor 多智能体 · 三路并行 + 规则核验</span>
        </div>
        <Space size={8} wrap>
          <Segmented
            size="small"
            options={PRESETS}
            value={range ? null : days}
            onChange={(value) => {
              setRange(null);
              setDays(value);
            }}
            disabled={running}
          />
          <DatePicker.RangePicker
            size="small"
            value={range}
            onChange={setRange}
            disabled={running}
            allowClear
            placeholder={["开始日期", "结束日期"]}
            style={{ width: 230 }}
          />
          <Input
            size="small"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder="一句话背景（可选）"
            maxLength={100}
            style={{ width: 180 }}
            disabled={running}
          />
          <Tooltip title="不调用大模型，用指标直接拼结论：更快、不花额度，适合先看数">
            <span className="an-switch">
              <Switch size="small" checked={ruleMode} onChange={setRuleMode} disabled={running} />
              快速模式
            </span>
          </Tooltip>
          <Button
            type="primary"
            size="small"
            icon={<ThunderboltOutlined />}
            loading={submitting || running}
            onClick={submit}
          >
            {running ? "分析中…" : "生成分析"}
          </Button>
        </Space>
      </div>

      <div className="an-grid">
        <div className="an-main">
          <div className="an-runbar">
            <Space size={8} wrap>
              <Tag color={RUN_STATUS[run?.status]?.color || "default"}>
                {RUN_STATUS[run?.status]?.text || "未开始"}
              </Tag>
              {run && <span className="an-meta">{rangeText}</span>}
              {run?.duration_ms != null && <span className="an-meta">耗时 {(run.duration_ms / 1000).toFixed(1)}s</span>}
              {run?.retry_count > 0 && <Tag color="warning">重试 {run.retry_count} 次</Tag>}
              {run?.engine === "rule" && <Tag color="default">快速模式</Tag>}
              {run?.degraded && run?.engine !== "rule" && <Tag color="default">规则降级</Tag>}
            </Space>
            <span className="an-spacer" />
            {run && (
              <Tooltip title="重新拉取这次运行的状态">
                <Button size="small" type="text" onClick={() => loadDetail(run.id)}>刷新</Button>
              </Tooltip>
            )}
          </div>

          <div className="an-roles">
            {ROLES.map((role) => (
              <RoleCard
                key={role.key}
                role={role}
                event={nodeStates[role.node]}
                report={role.key === "supervisor" ? null : reports[role.key]}
                finished={finished}
              />
            ))}
          </div>

          <div className="an-tail">
            {TAIL.map((item) => {
              const ev = nodeStates[item.key];
              const skipped = item.key === "retry" && !ev;
              return (
                <span key={item.key} className={`an-chip ${ev?.status === "done" ? "is-done" : skipped ? "is-skip" : ""}`}>
                  {item.name}
                  <em>{ev?.status === "done" ? "完成" : skipped ? "未触发" : ev?.status === "running" ? "执行中" : "—"}</em>
                </span>
              );
            })}
          </div>

          {run?.status === "failed" && (
            <Alert
              type="error"
              showIcon
              style={{ marginBottom: 12 }}
              message="这次分析失败了"
              description={run.error || "未知错误，可以点「生成分析」重试。"}
            />
          )}
          {run?.failed_targets?.length > 0 && (
            <Alert
              type="warning"
              showIcon
              style={{ marginBottom: 12 }}
              message={`${run.failed_targets.join("、")} 的分析在重试后仍然缺失，报告里已注明`}
            />
          )}

          <Card
            size="small"
            className="an-report"
            title="分析报告"
            extra={run?.finished_at ? <span className="an-meta">生成于 {fmtTime(run.finished_at)}</span> : null}
          >
            {running ? (
              <div className="an-loading">
                <Spin />
                <span>三路分析师并行工作中，通常需要 20~40 秒</span>
              </div>
            ) : (
              <Markdown text={run?.report_md} />
            )}
          </Card>
        </div>

        <div className="an-side">
          <Card
            size="small"
            title="历史分析"
            extra={<Button size="small" type="link" onClick={loadHistory}>刷新</Button>}
          >
            <Spin spinning={historyLoading}>
              {history.length === 0 ? (
                <Empty description="还没有分析记录" image={Empty.PRESENTED_IMAGE_SIMPLE} />
              ) : (
                <ul className="an-history">
                  {history.map((item) => (
                    <li
                      key={item.id}
                      className={item.id === run?.id ? "is-active" : ""}
                      onClick={() => loadDetail(item.id)}
                    >
                      <div className="an-history-top">
                        <span>{item.start_at} ~ {item.end_at}</span>
                        <Tag bordered={false} color={RUN_STATUS[item.status]?.color}>
                          {RUN_STATUS[item.status]?.text}
                        </Tag>
                      </div>
                      <div className="an-history-sub">
                        {item.note || `${item.days} 天`}
                        <span>{fmtTime(item.created_at)}</span>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </Spin>
          </Card>
        </div>
      </div>
    </div>
  );
}
