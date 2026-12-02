"""Redis 最简单例子：从 Redis 里取五种类型的数据（先跑 存redis.py）"""
import redis

# 连接 Redis
r = redis.Redis(host="localhost", port=6379, db=0, decode_responses=True)

# 1. 取 string，key 不存在时返回 None（不是报错）
print("取字符串:", r.get("student:1:name"))

# 2. 取 hash：取单个字段 / 取全部字段
print("取哈希的 name 字段:", r.hget("student:1", "name"))
print("取哈希全部字段:", r.hgetall("student:1"))

# 3. 取 list：0 到 -1 表示全部
print("取列表:", r.lrange("queue", 0, -1))

# 4. 取 set
print("取集合:", r.smembers("tags"))

# 5. 取 zset，按分数从高到低（desc=True）
print("取有序集合(高到低):", r.zrange("rank", 0, -1, withscores=True, desc=True))

print("\n===== 查询类命令 =====")

# 这个 key 在不在
print("student:1:name 存在吗:", r.exists("student:1:name"))

# 这个 key 是什么类型
print("student:1 的类型:", r.type("student:1"))

# 还剩多少秒过期（-1 表示永不过期，-2 表示 key 不存在）
print("student:1:name 剩余寿命:", r.ttl("student:1:name"), "秒")

# 列出所有 key（数据量大时用 scan 代替 keys）
print("库里所有 key:", sorted(r.keys()))

# 库里一共有多少个 key
print("key 总数:", r.dbsize())

# 取一个不存在的 key，看返回什么
print("不存在的 key:", r.get("不存在的key"))
