from pymilvus import MilvusClient
import random

client = MilvusClient(uri="http://127.0.0.1:19530")

data = []
for i in range(3):
    vec = [random.random() for _ in range(1536)]
    data.append({
        "id": i,
        "embedding": vec,
        "text": f"测试文档{i}，大模型RAG向量检索",
        "category": "AI" if i % 2 == 0 else "tech",
    })

res = client.insert(collection_name="text_demo", data=data)
print(f"插入成功，条数：{res['insert_count']}")

client.flush(collection_name="text_demo")
