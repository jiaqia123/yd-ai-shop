"""Redis 最简单例子：往 Redis 里存五种类型的数据"""
import redis

# 连接 Redis
# decode_responses=True：取出来是字符串，不加的话是 b'王五' 这种 bytes
r = redis.Redis(host="localhost", port=6379, db=0, decode_responses=True)

# 先清空当前库，保证每次运行结果一样（学习用，生产环境别这么干）
r.flushdb()

# 1. string：一个键一个值，ex=10 表示 10 秒后自动删除
r.set("student:1:name", "王五", ex=10)
print("存字符串:", r.get("student:1:name"), "| 剩余寿命:", r.ttl("student:1:name"), "秒")

# 2. hash：一个键带多个字段，相当于一行记录
r.hset("student:1", mapping={"name": "王五", "age": 20})
print("存哈希:", r.hgetall("student:1"))

# 3. list：有序、可重复，从左边推入
r.rpush("queue", "订单A", "订单B", "订单C")
print("存列表:", r.lrange("queue", 0, -1))

# 4. set：无序、自动去重（"数码"写了两次，只存一个）
r.sadd("tags", "数码", "家电", "数码")
print("存集合:", r.smembers("tags"))

# 5. zset：有序集合，每个成员带一个分数，可以排名
r.zadd("rank", {"张三": 100, "李四": 80, "王五": 60})
print("存有序集合:", r.zrange("rank", 0, -1, withscores=True))

print("\n当前库里所有 key:", sorted(r.keys()))
