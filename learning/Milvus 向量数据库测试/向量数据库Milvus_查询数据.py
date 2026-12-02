from pymilvus import MilvusClient
import random

client = MilvusClient(uri="http://127.0.0.1:19530")

client.load_collection(collection_name="text_demo")

query_vec = [random.random() for _ in range(1536)]

# 向量相似度检索
search_res = client.search(
    collection_name="text_demo",
    data=[query_vec],
    limit=2,
    metric_type="COSINE",
    output_fields=["text", "category"],
    search_params={"ef": 64},
)

print("===== 向量检索结果 =====")
for hit in search_res[0]:
    print(f"ID: {hit['id']}, 相似度分数: {hit['distance']:.4f}")
    print(f"文本: {hit['entity']['text']}, 分类: {hit['entity']['category']}\n")

# 混合检索：向量 + 标量过滤
filter_res = client.search(
    collection_name="text_demo",
    data=[query_vec],
    limit=2,
    filter='category == "AI"',
    output_fields=["text", "category"],
)

print("===== 带过滤检索结果 =====")
for hit in filter_res[0]:
    print(f"ID: {hit['id']}, 文本: {hit['entity']['text']}")

# 主键精确查询
query_res = client.query(
    collection_name="text_demo",
    filter="id in [0, 1]",
    output_fields=["text"],
)
print("\n===== 主键精确查询 =====", query_res)
