import { useCallback, useEffect, useState } from "react";
import {
  App as AntApp,
  Button,
  Card,
  Empty,
  Input,
  Popconfirm,
  Space,
  Spin,
  Table,
  Tag,
} from "antd";
import { CloudUploadOutlined, ReloadOutlined, SearchOutlined } from "@ant-design/icons";

import { AdminCsApi } from "../api";

const THRESHOLD_HINT = "低于阈值（黄）的片段不会被送给模型，客服会改说「拿不准 + 转人工」";

export default function Knowledge() {
  const { message } = AntApp.useApp();
  const [info, setInfo] = useState(null);
  const [loading, setLoading] = useState(false);
  const [ingesting, setIngesting] = useState(false);
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState(null);
  const [searching, setSearching] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setInfo(await AdminCsApi.kbDocs());
    } catch { /* 拦截器已提示 */ } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  async function ingest(rebuild) {
    setIngesting(true);
    try {
      const res = await AdminCsApi.kbIngest(rebuild);
      setInfo(res);
      message.success(`已入库 ${res.ingested} 个片段，当前集合 ${res.rows} 条`);
    } catch { /* 已提示 */ } finally {
      setIngesting(false);
    }
  }

  async function search() {
    const text = query.trim();
    if (!text) return;
    setSearching(true);
    try {
      setHits(await AdminCsApi.kbSearch({ query: text }));
    } catch { /* 已提示 */ } finally {
      setSearching(false);
    }
  }

  const columns = [
    { title: "话术文档", dataIndex: "doc", render: (v) => <span style={{ color: "#333" }}>{v}</span> },
    {
      title: "片段数",
      dataIndex: "count",
      width: 110,
      align: "right",
      render: (v) => <span style={{ fontVariantNumeric: "tabular-nums" }}>{v}</span>,
    },
  ];

  const docRows = (info?.docs || []).map(([doc, count]) => ({ key: doc, doc, count }));
  const total = docRows.reduce((n, r) => n + r.count, 0);

  return (
    <div style={{ display: "grid", gap: 16 }}>
      <Card
        title={
          <Space size={8}>
            <span>知识库</span>
            <Tag color={info?.exists ? "green" : "red"} style={{ fontWeight: 400 }}>
              {info?.exists ? `Milvus ${info.collection}` : "集合不存在"}
            </Tag>
            <Tag style={{ fontWeight: 400 }}>{info?.dim ? `${info.dim} 维` : "—"}</Tag>
          </Space>
        }
        extra={
          <Space>
            <Button size="small" icon={<ReloadOutlined />} onClick={load} loading={loading}>刷新</Button>
            <Popconfirm
              title="重建索引？"
              description="会先删掉 Milvus 集合再全量写入，期间客服检索会短暂无结果。"
              okText="重建"
              cancelText="取消"
              onConfirm={() => ingest(true)}
            >
              <Button size="small" type="primary" danger icon={<CloudUploadOutlined />} loading={ingesting}>
                重建索引
              </Button>
            </Popconfirm>
            <Button size="small" icon={<CloudUploadOutlined />} loading={ingesting} onClick={() => ingest(false)}>
              增量入库
            </Button>
          </Space>
        }
        styles={{ body: { padding: 0 } }}
      >
        <div style={{ padding: "10px 16px", fontSize: 12, color: "#888", borderBottom: "1px solid #f0f0f0" }}>
          文档放在 <code>backend/data/documents/*.md</code>，按 <code>##</code> 小节切分、每片约 300–500 字。
          改完点「增量入库」即生效，不用重启后端。当前 {docRows.length} 篇 / {total} 个片段。
        </div>
        <Table
          size="small"
          rowKey="key"
          loading={loading}
          columns={columns}
          dataSource={docRows}
          pagination={false}
          locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="还没有入库的文档" /> }}
        />
      </Card>

      <Card
        title="检索测试"
        extra={<span style={{ fontSize: 12, color: "#aaa" }}>{THRESHOLD_HINT}</span>}
        styles={{ body: { padding: 16 } }}
      >
        <Space.Compact style={{ width: "100%", maxWidth: 520 }}>
          <Input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="输入用户可能问的话，比如：退货运费谁承担"
            onPressEnter={search}
            allowClear
          />
          <Button type="primary" icon={<SearchOutlined />} loading={searching} onClick={search}>检索</Button>
        </Space.Compact>

        <div style={{ marginTop: 14 }}>
          {searching && <Spin />}
          {!searching && hits && !hits.items.length && (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="没有命中；线上客服此时会回「拿不准 + 转人工」" />
          )}
          {(hits?.items || []).map((hit, i) => {
            const low = hit.score < hits.threshold;
            return (
              <div
                key={`${hit.doc}-${hit.section}-${i}`}
                style={{
                  border: "1px solid #f0f0f0", borderLeft: `3px solid ${low ? "#faad14" : "#52c41a"}`,
                  padding: "9px 12px", marginBottom: 8, background: "#fff",
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", gap: 12, fontSize: 13 }}>
                  <span>
                    <b>{hit.doc}</b> › {hit.section}
                  </span>
                  <span style={{ color: low ? "#d46b08" : "#389e0d", fontVariantNumeric: "tabular-nums" }}>
                    {hit.score.toFixed(3)}
                  </span>
                </div>
                <div style={{ marginTop: 5, fontSize: 12, color: "#888", whiteSpace: "pre-wrap", maxHeight: 88, overflow: "hidden" }}>
                  {hit.content}
                </div>
              </div>
            );
          })}
        </div>
      </Card>
    </div>
  );
}
