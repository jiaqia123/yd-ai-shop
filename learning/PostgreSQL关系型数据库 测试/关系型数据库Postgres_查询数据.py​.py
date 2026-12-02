"""Postgres 最简单例子：查询 student 表数据"""
import psycopg2

# 连接数据库
conn = psycopg2.connect(
    host="localhost",
    port=5432,
    user="postgres",
    password="postgres",
    dbname="yd_ai_shop",
)
cur = conn.cursor()

# 查询全部
cur.execute("SELECT id, name, age, create_time FROM student ORDER BY id;")
rows = cur.fetchall()

print("共", len(rows), "条记录:")
for row in rows:
    print(row)

# 条件查询示例
cur.execute("SELECT id, name, age FROM student WHERE age >= %s;", (18,))
print("\nage >= 18:")
for row in cur.fetchall():
    print(row)

cur.close()
conn.close()
