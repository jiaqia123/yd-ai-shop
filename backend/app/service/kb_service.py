import json
from pathlib import Path

POLICY_WORDS = ("退货", "退款", "运费", "包邮", "保修", "售后", "折扣", "售价", "库存")


def search(query, goods_id=None, category_id=None, top_k=3):
    import jieba
    from rank_bm25 import BM25Plus
    path = Path(__file__).resolve().parents[2] / "data/knowledge/products.json"
    entries = json.loads(path.read_text()) if path.exists() else []
    allowed = {"selling_point", "material", "usage", "matching"}
    entries = [x for x in entries if x.get("topic") in allowed and x.get("source")
               and not any(w in x.get("content", "") for w in POLICY_WORDS)
               and (not goods_id or goods_id in x.get("goods_ids", []))
               and (not category_id or category_id in x.get("category_ids", []))]
    if not entries:
        return []
    tokens = [list(jieba.cut(x["title"] + " " + x["content"])) for x in entries]
    terms = [t for t in jieba.cut(query) if t.strip() and len(t) > 1]
    scores = BM25Plus(tokens).get_scores(terms)
    ranked = sorted(zip(entries, scores, tokens), key=lambda x: x[1], reverse=True)
    return [{k: x[k] for k in ("id", "title", "content", "source", "topic")} for x, score, words in ranked
            if score > 0 and len(set(terms) & set(words)) >= 1][:top_k]
