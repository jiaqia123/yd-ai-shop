"""给看板补一批演示订单（仅本地演示用）

为什么需要这个脚本：
    库里原有的 6 笔订单都是 9 月初下的，而看板看的是"近 7 日"和"今日"。
    直接打开就是一片 0，图表看不出任何东西 —— 不是页面坏了，是真的没数据。
    所以这里造几笔分布在这 7 天里的订单，让趋势、待办、热销都有内容。

为什么走 order_service 而不是直接 INSERT：
    下单不只是写一行 orders。它还要抄商品快照、按 SKU 扣库存、算金额。
    直接 INSERT 出来的订单，库存和销量对不上，删单/退款时会凭空多出一批货。
    复用 create / ship / receive / refund，演示数据和真实数据的规则完全一致。

用法（在 backend 目录下执行）：
    python scripts/seed_dashboard_demo.py           # 灌演示订单
    python scripts/seed_dashboard_demo.py --reset   # 删掉演示订单并还原库存

演示订单的收货人都以「演示-」开头，脚本靠这个前缀认出自己造的数据，
所以重复执行不会越灌越多。
"""
import argparse
import sys
from datetime import datetime, time, timedelta
from pathlib import Path

# 脚本在 scripts/ 下，用相对路径导入 app.* 需要先把 backend/ 加进 sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db.postgres import SessionLocal  # noqa: E402
from app.models.goods import Goods  # noqa: E402
from app.models.orders import Order  # noqa: E402
from app.models.users import User  # noqa: E402
from app.schemas.orders import OrderCreate, OrderItemIn  # noqa: E402
from app.service import order_service  # noqa: E402

DEMO_PREFIX = "演示-"

# (几天前, 收货人, 地址, [(商品名, 规格序号, 数量)], 目标状态)
# 刻意留两个空白天（-5、-3），图表上才能看出"这天真没卖出去"，
# 也顺便验证补零逻辑没把空白天挤掉。
PLAN = [
    (6, "演示-周雅", "安徽省马鞍山市雨山区湖东南路 66 号", [("温和洁面护肤套装", 0, 1)], "completed"),
    (4, "演示-陈铭", "江苏省南京市鼓楼区中山北路 200 号", [("每日坚果礼盒 30 包", 0, 1)], "completed"),
    (2, "演示-李娜", "上海市浦东新区张江路 88 弄 3 号 501", [("轻量缓震跑步鞋", 0, 1)], "refunded"),
    (1, "演示-张伟", "浙江省杭州市西湖区文三路 100 号", [("轻量缓震跑步鞋", 1, 1), ("每日坚果礼盒 30 包", 1, 1)], "completed"),
    (1, "演示-王芳", "广东省深圳市南山区科技园南区 8 栋", [("60 支贡缎四件套", 0, 1)], "pending_receive"),
    (0, "演示-赵一鸣", "北京市朝阳区建国路 88 号 SOHO 现代城", [("半自动意式咖啡机", 0, 1)], "pending_ship"),
    (0, "演示-孙捷", "安徽省合肥市蜀山区长江西路 999 号", [("温和洁面护肤套装", 1, 1)], "completed"),
]

# 每笔订单落在几点几分。写死小时数是为了每次跑出来的图都长一样，
# 不然用随机时间，同一套演示数据每次截图都不一样，对不上。
HOURS = [10, 14, 16, 11, 20, 9, 18]


def get_admin(db):
    admin = db.query(User).filter(User.role == "admin").first()
    if admin is None:
        raise SystemExit("没有管理员账号，先启动一次后端让它自动创建（admin/admin123）")
    return admin


def clear_demo(db):
    """删掉演示订单。走 order_service.remove，库存该还的会自动还"""
    ids = [
        o.id
        for o in db.query(Order.id).filter(Order.receiver_name.like(DEMO_PREFIX + "%")).all()
    ]
    if not ids:
        print("没有演示订单，不需要清理")
        return

    for oid in ids:
        order_service.remove(db, oid)
    print(f"已删除 {len(ids)} 笔演示订单，占用的库存已还原")


def seed(db):
    exists = (
        db.query(Order.id)
        .filter(Order.receiver_name.like(DEMO_PREFIX + "%"))
        .first()
    )
    if exists:
        print("演示订单已存在，跳过。要重灌请先执行：python scripts/seed_dashboard_demo.py --reset")
        return

    admin = get_admin(db)
    today = datetime.now().date()

    # 商品名 -> (Goods, 按 id 排好序的 SKU 列表)
    goods_map = {}
    for g in db.query(Goods).all():
        goods_map[g.name] = (g, sorted(g.skus, key=lambda s: s.id))

    created = 0
    for idx, (days_ago, receiver, address, items, target) in enumerate(PLAN):
        payload_items = []
        for name, sku_index, qty in items:
            if name not in goods_map:
                raise SystemExit(f"商品「{name}」不存在，请先准备示例商品")
            goods, skus = goods_map[name]
            if sku_index >= len(skus):
                raise SystemExit(f"商品「{name}」没有第 {sku_index + 1} 个规格")
            payload_items.append(
                OrderItemIn(goods_id=goods.id, sku_id=skus[sku_index].id, quantity=qty)
            )

        data = OrderCreate(
            receiver_name=receiver,
            address=address,
            payment_method="balance",
            items=payload_items,
        )
        order = order_service.create(db, data, admin)

        # 状态流转走 service，退款才会把库存还回去（这笔钱也不该计入 GMV）
        if target in ("pending_receive", "completed"):
            order_service.ship(db, order["id"])
        if target == "completed":
            order_service.receive(db, order["id"])
        if target == "refunded":
            order_service.refund(db, order["id"])

        # 时间倒填：create 走的是 server_default now()，演示数据需要分布在这 7 天里。
        # created_at 没有 onupdate，显式给值即可（update 语句里给了值，onupdate 不再覆盖）。
        day = today - timedelta(days=days_ago)
        stamp = datetime.combine(day, time(hour=HOURS[idx % len(HOURS)], minute=20))
        db.query(Order).filter(Order.id == order["id"]).update(
            {"created_at": stamp, "updated_at": stamp}
        )
        db.commit()
        created += 1

    print(f"已创建 {created} 笔演示订单（分布在近 7 天，含 1 笔已退款）")
    print("提示：看板上的 GMV 不含退款 / 取消，所以那笔已退款的订单只会出现在「最近订单」里")


def main():
    parser = argparse.ArgumentParser(description="看板演示数据")
    parser.add_argument("--reset", action="store_true", help="删除演示订单并还原库存")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        if args.reset:
            clear_demo(db)
        else:
            seed(db)
    finally:
        db.close()


if __name__ == "__main__":
    main()
