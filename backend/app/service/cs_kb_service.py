"""客服话术知识库：Milvus 集合的建/写/查。

和 `kb_service.py` 的区别（两个都叫 kb，别混）：
    · kb_service        导购用，BM25 关键词，检索**商品卖点**，数据在 data/knowledge/products.json
    · cs_kb_service     客服用，向量语义，检索**客服话术**，数据在 data/documents/*.md
问"退货运费谁承担"必须命中话术，问"这双鞋适合跑步吗"才该走卖点。合并会让两边都不准。

为什么用 pymilvus 的 MilvusClient 而不是 ORM 风格（connections/Collection）：
    本机 pymilvus 3.0.2 已对 ORM 风格全量告警「will be removed in 3.1」。

不 import fastapi：脚本、后台任务、服务层都能直接调。
"""
import hashlib
import os
from pathlib import Path
from urllib.parse import urlparse

import requests

from app.service.exceptions import ServerError, UpstreamError

COLLECTION = os.getenv("CS_KB_COLLECTION", "yd_cs_kb")
EMBED_MODEL = os.getenv("CS_KB_EMBED_MODEL", "text-embedding-v4")
DIM = int(os.getenv("CS_KB_DIM", "1024"))
MILVUS_URI = os.getenv("MILVUS_URI", "http://127.0.0.1:19530")

EMBED_BATCH = 10       # 百炼 embeddings 单次最多 10 条
INSERT_BATCH = 100
DEFAULT_TOP_K = 4
DEFAULT_MIN_SCORE = float(os.getenv("CS_KB_MIN_SCORE", "0.35"))
CONTENT_MAX = 2048     # 与 Milvus VARCHAR(2048) 对齐，超了截断而不是报错

DOCS_DIR = Path(__file__).resolve().parents[2] / "data" / "documents"


# ---------------------------------------------------------------- 向量化

def _embed_host() -> str:
    """业务空间域名。sk-ws- 开头的 key 只能用这个域名。"""
    base = os.getenv("DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com").rstrip("/")
    parsed = urlparse(base)
    return f"{parsed.scheme}://{parsed.netloc}/compatible-mode/v1"


def embed(texts: list[str]) -> list[list[float]]:
    """一批文本 → 向量。失败重试一次，仍失败抛 UpstreamError。"""
    if not texts:
        return []
    key = os.getenv("DASHSCOPE_API_KEY", "")
    if not key:
        raise ServerError("没有配置 DASHSCOPE_API_KEY，无法向量化")

    session = requests.Session()
    session.trust_env = False        # 本机代理会拦这类请求
    payload = {"model": EMBED_MODEL, "input": texts, "dimensions": DIM, "encoding_format": "float"}
    last = ""
    for _ in range(2):
        resp = session.post(f"{_embed_host()}/embeddings",
                            headers={"Authorization": f"Bearer {key}"}, json=payload, timeout=60)
        if resp.status_code == 200:
            rows = sorted(resp.json()["data"], key=lambda x: x.get("index", 0))
            vectors = [row["embedding"] for row in rows]
            if len(vectors) != len(texts):
                raise UpstreamError(f"向量条数不符：要 {len(texts)} 条，回了 {len(vectors)} 条")
            return vectors
        last = f"{resp.status_code} {resp.text[:120]}"
    raise UpstreamError(f"向量化失败：{last}")


# ---------------------------------------------------------------- 集合

def _client():
    """每次新建客户端。MilvusClient 轻量，且避免跨线程复用连接出怪问题。"""
    try:
        from pymilvus import MilvusClient
    except ImportError as exc:  # pragma: no cover - 环境缺包时给一句人话
        raise ServerError("没有安装 pymilvus，无法使用客服知识库") from exc
    return MilvusClient(uri=MILVUS_URI, timeout=10)


def _schema(client):
    from pymilvus import DataType

    schema = client.create_schema(auto_id=False, enable_dynamic_field=False)
    schema.add_field("id", DataType.VARCHAR, is_primary=True, max_length=64)
    schema.add_field("doc", DataType.VARCHAR, max_length=128)        # 文件名
    schema.add_field("section", DataType.VARCHAR, max_length=256)    # 小节标题
    schema.add_field("content", DataType.VARCHAR, max_length=CONTENT_MAX)
    schema.add_field("tags", DataType.VARCHAR, max_length=256)       # 逗号分隔，粗筛用
    schema.add_field("vector", DataType.FLOAT_VECTOR, dim=DIM)
    return schema


def _index_params(client):
    params = client.prepare_index_params()
    params.add_index(field_name="vector", index_type="HNSW", metric_type="COSINE",
                     params={"M": 16, "efConstruction": 200})
    return params


def ensure_collection(drop: bool = False) -> None:
    """集合不存在就建；已存在且 drop=True 先删再建。"""
    client = _client()
    exists = client.has_collection(COLLECTION)
    if exists and drop:
        client.drop_collection(COLLECTION)
        exists = False
    if not exists:
        client.create_collection(collection_name=COLLECTION,
                                 schema=_schema(client), index_params=_index_params(client))
    client.load_collection(COLLECTION)


def drop() -> None:
    client = _client()
    if client.has_collection(COLLECTION):
        client.drop_collection(COLLECTION)


def upsert(chunks: list[dict]) -> int:
    """写入 chunk。id 由 doc+section+序号 哈希得出，重跑不会重复。"""
    if not chunks:
        return 0
    client = _client()
    ensure_collection()
    client.upsert(collection_name=COLLECTION, data=chunks)
    return len(chunks)


def stats() -> dict:
    """集合概况：给知识库管理页用。"""
    client = _client()
    if not client.has_collection(COLLECTION):
        return {"exists": False, "collection": COLLECTION, "dim": DIM, "rows": 0, "docs": []}
    client.load_collection(COLLECTION)
    rows = client.query(collection_name=COLLECTION, filter="", output_fields=["doc"],
                        limit=16384)
    docs: dict[str, int] = {}
    for row in rows:
        docs[row["doc"]] = docs.get(row["doc"], 0) + 1
    return {"exists": True, "collection": COLLECTION, "dim": DIM,
            "rows": len(rows), "docs": sorted(docs.items())}


# ---------------------------------------------------------------- 检索

def search(query: str, top_k: int = DEFAULT_TOP_K, min_score: float = DEFAULT_MIN_SCORE) -> list[dict]:
    """语义检索。返回 [{doc, section, content, score}]，score 低于 min_score 的丢掉。

    丢掉而不是返回：低分片段对模型来说等于噪音，硬塞进去只会编出「根据《xx》」的假引用。
    调用方拿到空列表就该走「拿不准 + 转人工」。
    """
    query = (query or "").strip()
    if not query:
        return []
    client = _client()
    if not client.has_collection(COLLECTION):
        return []
    client.load_collection(COLLECTION)
    vector = embed([query])[0]
    hits = client.search(
        collection_name=COLLECTION, data=[vector], limit=max(1, min(top_k, 10)),
        output_fields=["doc", "section", "content", "tags"],
        search_params={"metric_type": "COSINE", "params": {"ef": 64}},
    )
    rows = []
    for hit in (hits[0] if hits else []):
        score = float(hit.get("distance") or 0)
        if score < min_score:
            continue
        entity = hit.get("entity") or {}
        rows.append({"doc": entity.get("doc", ""), "section": entity.get("section", ""),
                     "content": entity.get("content", ""), "score": round(score, 4)})
    return rows


# ---------------------------------------------------------------- 文档 → chunk

def chunk_id(doc: str, section: str, seq: int) -> str:
    return hashlib.md5(f"{doc}#{section}#{seq}".encode()).hexdigest()


def split_doc(path: Path) -> list[dict]:
    """按 `## ` 切小节，超长再按句切（重叠 80 字）。

    标题前缀并进正文：检索时「七天无理由」这类词往往只出现在标题里，
    不带前缀的正文会漏召回。
    """
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    doc_title = next((ln.lstrip("# ").strip() for ln in lines if ln.startswith("# ")), path.stem)

    sections: list[tuple[str, list[str]]] = []
    current, buf = "", []
    for line in lines:
        if line.startswith("## "):
            if current:
                sections.append((current, buf))
            current, buf = line[3:].strip(), []
        elif line.startswith("# "):
            continue
        else:
            buf.append(line)
    if current:
        sections.append((current, buf))

    chunks = []
    for section, buf in sections:
        body = "\n".join(buf).strip()
        if not body:
            continue
        for seq, piece in enumerate(_split_long(body)):
            content = f"《{doc_title}》{section}\n{piece}"
            chunks.append({
                "id": chunk_id(path.name, section, seq),
                "doc": path.name,
                "section": section[:250],
                # 截断而不是报错：单条超长只是少几个字，整篇写不进去才叫事故
                "content": content[:CONTENT_MAX],
                "tags": path.stem,
            })
    return chunks


def _split_long(body: str, size: int = 500, overlap: int = 80) -> list[str]:
    if len(body) <= size:
        return [body]
    import re

    sentences = [s for s in re.split(r"(?<=[。！？；])", body) if s.strip()]
    pieces, cur = [], ""
    for sentence in sentences:
        if len(cur) + len(sentence) <= size:
            cur += sentence
            continue
        if cur:
            pieces.append(cur)
        cur = cur[-overlap:] + sentence if overlap and cur else sentence
    if cur:
        pieces.append(cur)
    return pieces


def load_documents(directory: Path | None = None) -> list[dict]:
    """读目录下所有 .md，返回带 vector 的整批 chunk。"""
    directory = directory or DOCS_DIR
    if not directory.exists():
        raise ServerError(f"话术文档目录不存在：{directory}")

    chunks: list[dict] = []
    for path in sorted(directory.glob("*.md")):
        for chunk in split_doc(path):
            chunks.append(chunk)
    if not chunks:
        raise ServerError(f"{directory} 里没有可入库的 markdown 文档")

    for start in range(0, len(chunks), EMBED_BATCH):
        batch = chunks[start:start + EMBED_BATCH]
        vectors = embed([c["content"] for c in batch])
        for chunk, vector in zip(batch, vectors):
            chunk["vector"] = vector
    return chunks
