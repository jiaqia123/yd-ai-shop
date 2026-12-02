"""客服话术知识库入库：data/documents/*.md → 切分 → 向量 → Milvus(yd_cs_kb)

用法（从 backend 目录执行）：
    python scripts/ingest_cs_kb.py                # 增量写入（id 幂等，重跑不重复）
    python scripts/ingest_cs_kb.py --rebuild      # 删集合重建（改了切分规则时用）
    python scripts/ingest_cs_kb.py --selftest     # 用 8 个典型问题验检索命中
    python scripts/ingest_cs_kb.py --ask "退货运费谁承担"   # 单条检索，看 top4 与分数

为什么脚本只做调度、逻辑都在 cs_kb_service：
    后台「知识库管理」页的重建索引用的是同一个函数，脚本和接口各写一遍必然会跑偏。
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from app.service import cs_kb_service as kb  # noqa: E402

# 一句话对应一个应命中的小节，跑完人工扫一眼就能看出哪里没召回
SELFTEST = [
    ("退货运费谁承担", "退换货政策"),
    ("七天无理由可以退吗", "退换货政策"),
    ("退款多久到账", "退款到账时效"),
    ("支付宝退款几天", "退款到账时效"),
    ("多久发货", "配送与运费"),
    ("怎么开发票", "发票与开票"),
    ("鞋子偏大还是偏小", "尺码与选型"),
    ("电器保修多久", "商品保养与保修"),
    ("忘记密码怎么办", "账户与余额"),
    ("有没有优惠券", "账户与余额"),
    ("客服几点下班", "客服服务说明"),
]


def ingest(rebuild: bool) -> None:
    started = time.time()
    chunks = kb.load_documents()
    docs = len({c["doc"] for c in chunks})
    print(f"文档 {docs} 篇 → 小节 {len(chunks)} 个，平均 {sum(len(c['content']) for c in chunks) // len(chunks)} 字")

    kb.ensure_collection(drop=rebuild)
    for start in range(0, len(chunks), kb.INSERT_BATCH):
        kb.upsert(chunks[start:start + kb.INSERT_BATCH])
    info = kb.stats()
    print(f"已写入 Milvus：集合 {info['collection']}，共 {info['rows']} 条，{time.time() - started:.1f}s")
    for doc, count in info["docs"]:
        print(f"  {doc:<22} {count} chunk")


def ask(question: str, top_k: int = 4) -> bool:
    rows = kb.search(question, top_k=top_k, min_score=0.0)
    print(f"\n【{question}】")
    if not rows:
        print("  没有命中（集合为空或索引未加载）")
        return False
    ok = False
    for i, row in enumerate(rows, 1):
        hit = "命中" if row["score"] >= kb.DEFAULT_MIN_SCORE else "低分"
        print(f"  {i}. [{row['score']:.3f}] {hit}  {row['doc']} › {row['section']}")
        if i == 1:
            print(f"     {row['content'].splitlines()[0]}")
            ok = row["score"] >= kb.DEFAULT_MIN_SCORE
    return ok


def selftest() -> None:
    passed = 0
    for question, expect_doc in SELFTEST:
        rows = kb.search(question, top_k=4, min_score=0.0)
        if not rows:
            print(f"  FAIL {question} → 无命中")
            continue
        top = rows[0]
        same_doc = expect_doc in top["doc"]
        passed += bool(same_doc)
        flag = "PASS" if same_doc else "FAIL"
        print(f"  {flag} {question} → {top['doc']} › {top['section']} ({top['score']:.3f})")
    total = len(SELFTEST)
    print(f"\n命中 {passed}/{total}")


def main() -> None:
    parser = argparse.ArgumentParser(description="客服话术知识库入库")
    parser.add_argument("--rebuild", action="store_true", help="先删集合再建（改了切分规则时用）")
    parser.add_argument("--selftest", action="store_true", help="跑典型问题验证检索命中")
    parser.add_argument("--ask", metavar="问题", help="单条检索，打印 top4 与分数")
    args = parser.parse_args()

    if args.selftest:
        selftest()
        return
    if args.ask:
        ask(args.ask)
        return

    ingest(args.rebuild)
    print("\n检索自查：")
    selftest()


if __name__ == "__main__":
    main()
