"""Postgres 最简单例子：向 student 表插入数据"""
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

# 插入一条记录（id、create_time 由数据库自动生成）
cur.execute(
    "INSERT INTO student (name, age) VALUES (%s, %s) RETURNING id, name, age, create_time;",
    ("王五", 20),
)
row = cur.fetchone()
conn.commit()

print("插入成功:", row)

cur.close()
conn.close()
