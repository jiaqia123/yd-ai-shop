"""灌一批「像真店」的演示数据：用户 / 分类 / 轮播图 / 商品与 SKU / 订单 / 图书

设计原则：
    1. 全部走 service 层（category_service / goods_service / banner_service /
       order_service），不直接 INSERT。商品要挂二级分类、SKU 的规格必须来自该分类
       的 filter_attrs、订单要扣库存抄快照 —— 这些规则都在 service 里，
       绕过它灌出来的数据在后台一编辑就报错。
    2. 图片全部先上传七牛再写库，库里只存 URL（跟真实上传链路一致）。
       图片 URL 由 scripts/prep_and_upload.py 产出在 .backup/img_out/urls.json。
    3. 订单时间倒填到最近 30 天，让看板「今日 GMV / 近 7 日趋势」有内容；
       order_no 里的日期也一起改，否则 9 月下的单带着 10 月的单号，一眼假。

用法（在 backend 目录下执行）：
    python scripts/seed_shop.py
"""
import json
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.postgres import SessionLocal  # noqa: E402
from app.models.books import Book  # noqa: E402
from app.schemas.banners import BannerCreate  # noqa: E402
from app.schemas.categories import CategoryCreate, FilterAttr  # noqa: E402
from app.schemas.goods import GoodsCreate, SkuIn  # noqa: E402
from app.schemas.orders import OrderCreate, OrderItemIn  # noqa: E402
from app.schemas.users import UserCreate  # noqa: E402
from app.service import (  # noqa: E402
    banner_service,
    category_service,
    goods_service,
    order_service,
    user_service,
)

random.seed(20261020)

URLS = json.loads(
    (Path(__file__).resolve().parents[2] / ".backup/img_out/urls.json").read_text()
)

PASSWORD = "123456"

# ====== 顾客（订单要有归属，只有 admin 一个人下单太假）======
USERS = [
    ("chenming", "陈铭", "13812345601"),
    ("liyawen", "李亚文", "13812345602"),
    ("zhangwei", "张伟", "13812345603"),
    ("wangfang", "王芳", "13812345604"),
    ("zhaoyiming", "赵一鸣", "13812345605"),
    ("sunjie", "孙捷", "13812345606"),
    ("zhouya", "周雅", "13812345607"),
    ("wuqiang", "吴强", "13812345608"),
    ("zhengshuang", "郑爽", "13812345609"),
    ("linfeng", "林峰", "13812345610"),
    ("hexiulan", "何秀兰", "13812345611"),
    ("majun", "马骏", "13812345612"),
]

# 收货地址跟顾客所在城市对上，别让深圳的用户寄到哈尔滨
ADDRESSES = [
    "江苏省南京市鼓楼区中山北路 200 号 3 栋 1201",
    "安徽省合肥市蜀山区长江西路 999 号万科城 5 栋 802",
    "上海市浦东新区张江路 88 弄 3 号 501",
    "广东省深圳市南山区科技园南区 8 栋 1802",
    "北京市朝阳区建国路 88 号 SOHO 现代城 A 座 1506",
    "浙江省杭州市西湖区文三路 100 号东部软件园 2 号楼",
    "安徽省马鞍山市雨山区湖东南路 66 号 1 栋 601",
    "四川省成都市武侯区天府大道北段 1700 号 9 栋 2203",
    "湖北省武汉市洪山区珞喻路 1037 号 12 栋 401",
    "福建省厦门市思明区软件园二期望海路 21 号 3 楼",
    "山东省青岛市市南区香港中路 76 号 2 单元 901",
    "陕西省西安市雁塔区高新路 25 号 6 栋 1503",
]

# ====== 分类：6 个一级 + 22 个二级，每个二级都有商品，不留空类 ======
# (一级名, 图标编号, [(二级名, [(属性名, [取值...]), ...]), ...])
CATEGORIES = [
    ("数码电器", "c01", [
        ("手机通讯", [("颜色", ["黑色", "白色", "蓝色"]), ("存储", ["128G", "256G", "512G"])]),
        ("耳机音箱", [("颜色", ["黑色", "白色", "银色"])]),
        ("电脑办公", [("颜色", ["深空灰", "银色", "黑色"]), ("版本", ["标准版", "高配版"])]),
        ("智能穿戴", [("颜色", ["午夜色", "星光色"]), ("尺寸", ["41mm", "45mm"])]),
    ]),
    ("服饰鞋包", "c02", [
        ("男装", [("颜色", ["米白", "藏青"]), ("尺码", ["M", "L", "XL"])]),
        ("女装", [("颜色", ["浅蓝", "米白"]), ("尺码", ["S", "M", "L"])]),
        ("运动鞋", [("颜色", ["白灰", "全黑"]), ("尺码", ["40", "41", "42", "43"])]),
        ("箱包", [("颜色", ["深海蓝", "黑色"]), ("尺寸", ["20寸", "24寸"])]),
    ]),
    ("家居生活", "c03", [
        ("家纺床品", [("颜色", ["灰蓝格", "米白"]), ("尺寸", ["1.5m", "1.8m", "2.0m"])]),
        ("厨房用品", [("规格", ["28cm", "30cm", "32cm"])]),
        ("收纳整理", [("规格", ["小号", "中号", "大号"])]),
        ("灯具照明", [("色温", ["暖光", "白光"]), ("功率", ["12W", "24W"])]),
    ]),
    ("美妆个护", "c04", [
        ("护肤", [("规格", ["50ml", "100ml"])]),
        ("彩妆", [("色号", ["01豆沙", "02正红", "03珊瑚"])]),
        ("洗护发", [("规格", ["400ml", "750ml"])]),
        ("口腔护理", [("规格", ["单支装", "3支装"])]),
    ]),
    ("食品生鲜", "c05", [
        ("休闲零食", [("口味", ["原味", "混合"]), ("规格", ["500g", "1kg"])]),
        ("饮料冲调", [("规格", ["12瓶", "24瓶"])]),
        ("水果生鲜", [("规格", ["5kg", "10kg"])]),
    ]),
    ("运动户外", "c06", [
        ("健身器材", [("重量", ["10kg", "20kg"])]),
        ("户外装备", [("颜色", ["军绿", "黑色"]), ("容量", ["40L", "60L"])]),
        ("瑜伽用品", [("厚度", ["5mm", "8mm"]), ("颜色", ["紫色", "灰色"])]),
    ]),
]

# ====== 商品：key 对应 urls.json 里的图片编号 ======
# (图片, 商品名, 二级分类, 详情, [(规格 dict, 价格, 库存), ...])
GOODS = [
    ("p01", "Apple iPhone 15 128GB", "手机通讯",
     "6.1 英寸超视网膜 XDR 屏，A16 仿生芯片，4800 万像素主摄，支持灵动岛与 USB-C 接口。国行正品，全国联保一年。",
     [({"颜色": "黑色", "存储": "128G"}, 5999, 120),
      ({"颜色": "白色", "存储": "128G"}, 5999, 86),
      ({"颜色": "蓝色", "存储": "256G"}, 6999, 64)]),
    ("p02", "Sony WH-1000XM5 头戴式降噪耳机", "耳机音箱",
     "双芯片降噪，8 麦克风阵列，30 小时续航，支持 LDAC 与多点连接。附赠收纳盒。",
     [({"颜色": "黑色"}, 2899, 75), ({"颜色": "银色"}, 2899, 42)]),
    ("p03", "Apple AirPods Pro 2 真无线耳机", "耳机音箱",
     "主动降噪，自适应通透模式，个性化空间音频，MagSafe 充电盒，单次续航 6 小时。",
     [({"颜色": "白色"}, 1899, 210)]),
    ("p04", "联想小新 Pro 16 笔记本电脑", "电脑办公",
     "16 英寸 2.5K 高刷屏，锐龙 R7 处理器，全金属机身，1.9kg 轻至通勤可带。",
     [({"颜色": "深空灰", "版本": "标准版"}, 5499, 58),
      ({"颜色": "深空灰", "版本": "高配版"}, 6999, 31)]),
    ("p05", "罗技 MX Master 3S 无线鼠标", "电脑办公",
     "8000DPI 传感器，静音按键，磁力滚轮，支持三设备切换，USB-C 快充。",
     [({"颜色": "黑色", "版本": "标准版"}, 799, 143)]),
    ("p06", "Apple Watch S9 智能手表", "智能穿戴",
     "S9 SiP 芯片，双指互点操作，2000 尼特常亮屏，支持血氧与心电图。",
     [({"颜色": "午夜色", "尺寸": "41mm"}, 2999, 92),
      ({"颜色": "星光色", "尺寸": "45mm"}, 3299, 47)]),
    ("p07", "优衣库 摇粒绒立领外套", "男装",
     "100% 聚酯纤维摇粒绒，双面起绒保暖轻盈，立领设计防风，可机洗。",
     [({"颜色": "米白", "尺码": "M"}, 199, 180),
      ({"颜色": "米白", "尺码": "L"}, 199, 165),
      ({"颜色": "藏青", "尺码": "XL"}, 219, 74)]),
    ("p09", "MUJI 水洗亚麻衬衫 女款", "女装",
     "法国亚麻纱线，水洗工艺处理，越穿越软，宽松落肩版型。",
     [({"颜色": "浅蓝", "尺码": "S"}, 299, 88),
      ({"颜色": "浅蓝", "尺码": "M"}, 299, 96),
      ({"颜色": "米白", "尺码": "L"}, 299, 61)]),
    ("p08", "Nike Air Zoom Pegasus 40 跑鞋", "运动鞋",
     "Zoom Air 气垫前后分掌，工程网眼鞋面透气，适合日常慢跑与长距离训练。",
     [({"颜色": "白灰", "尺码": "40"}, 899, 76),
      ({"颜色": "白灰", "尺码": "41"}, 899, 83),
      ({"颜色": "全黑", "尺码": "42"}, 949, 3)]),
    ("p10", "新秀丽 24 寸登机拉杆箱", "箱包",
     "PC 硬壳抗压耐磨，静音万向轮，TSA 海关锁，可登机尺寸。",
     [({"颜色": "深海蓝", "尺寸": "24寸"}, 1299, 44),
      ({"颜色": "黑色", "尺寸": "20寸"}, 1099, 5)]),
    ("p11", "水星家纺 60 支长绒棉四件套", "家纺床品",
     "新疆长绒棉，60 支高支高密，亲肤透气不起球，含被套 1 + 床单 1 + 枕套 2。",
     [({"颜色": "灰蓝格", "尺寸": "1.5m"}, 599, 65),
      ({"颜色": "灰蓝格", "尺寸": "1.8m"}, 659, 58),
      ({"颜色": "米白", "尺寸": "2.0m"}, 719, 33)]),
    ("p12", "苏泊尔 麦饭石不粘炒锅", "厨房用品",
     "麦饭石涂层少油烟，加厚锅底受热均匀，配钢化玻璃盖，燃气电磁炉通用。",
     [({"规格": "28cm"}, 269, 110), ({"规格": "30cm"}, 299, 96), ({"规格": "32cm"}, 339, 71)]),
    ("p13", "MUJI PP 半透明收纳箱", "收纳整理",
     "聚丙烯材质，可叠放，带卡扣盖，半透明便于辨认内容物。",
     [({"规格": "小号"}, 59, 240), ({"规格": "中号"}, 79, 186), ({"规格": "大号"}, 99, 132)]),
    ("p14", "飞利浦 国AA级护眼台灯", "灯具照明",
     "无频闪无蓝光危害，国 AA 级照度，四档色温无级调光，触控操作。",
     [({"色温": "暖光", "功率": "12W"}, 369, 84),
      ({"色温": "白光", "功率": "24W"}, 429, 4)]),
    ("p15", "兰蔻 小黑瓶精华肌底液", "护肤",
     "二裂酵母发酵产物，改善肌肤屏障，质地清爽好吸收，适合妆前打底。",
     [({"规格": "50ml"}, 780, 97), ({"规格": "100ml"}, 1080, 41)]),
    ("p16", "完美日记 丝绒哑光唇釉", "彩妆",
     "丝绒雾面质地，轻薄不拔干，显色度高，持妆 6 小时以上。",
     [({"色号": "01豆沙"}, 69, 320), ({"色号": "02正红"}, 69, 280), ({"色号": "03珊瑚"}, 69, 265)]),
    ("p17", "潘婷 氨基酸洗发水", "洗护发",
     "氨基酸表活温和清洁，含维他命原 B5，改善干枯毛躁，适合日常使用。",
     [({"规格": "400ml"}, 79, 340), ({"规格": "750ml"}, 119, 190)]),
    ("p18", "高露洁 光感白牙膏", "口腔护理",
     "微米级亮白粒子，含氟防蛀，清新薄荷味，持久清新口气。",
     [({"规格": "单支装"}, 29, 480), ({"规格": "3支装"}, 79, 210)]),
    ("p19", "三只松鼠 每日坚果礼盒", "休闲零食",
     "独立小包装，混合巴旦木、腰果、核桃仁与蔓越莓干，每日一包不重样。",
     [({"口味": "原味", "规格": "500g"}, 129, 175),
      ({"口味": "混合", "规格": "1kg"}, 239, 108)]),
    ("p20", "农夫山泉 东方树叶无糖茶", "饮料冲调",
     "0 糖 0 卡 0 脂，原叶萃取，无香精无防腐剂，500ml 便携装。",
     [({"规格": "12瓶"}, 59, 260), ({"规格": "24瓶"}, 109, 148)]),
    ("p21", "赣南脐橙 现摘现发", "水果生鲜",
     "江西赣州原产地直发，果径 70-80mm，酸甜适中汁水足，坏果包赔。",
     [({"规格": "5kg"}, 69, 150), ({"规格": "10kg"}, 129, 88)]),
    ("p22", "可调节包胶哑铃一对", "健身器材",
     "包胶防滑防砸伤地板，可拆卸增减配重，家用力量训练适用。",
     [({"重量": "10kg"}, 399, 72), ({"重量": "20kg"}, 599, 5)]),
    ("p23", "户外登山双肩包 大容量", "户外装备",
     "防泼水尼龙面料，背负系统透气减压，含防雨罩，适合 3-5 天徒步。",
     [({"颜色": "军绿", "容量": "60L"}, 459, 63),
      ({"颜色": "黑色", "容量": "40L"}, 399, 79)]),
    ("p24", "TPE 双色瑜伽垫 加厚防滑", "瑜伽用品",
     "TPE 环保材质无味，双面防滑纹路，附赠背带，可卷起收纳。",
     [({"厚度": "8mm", "颜色": "紫色"}, 129, 165),
      ({"厚度": "5mm", "颜色": "灰色"}, 99, 6)]),
]

# ====== 轮播图：home 8 条 + category 7 条，覆盖四种上线状态 ======
# (标题, 图片, 跳转, 展示位, 开关, 开始, 结束)
# 跳转统一用 HashRouter 路由：分类列表 /shop/list?category_id=N，首页 /home。
# ⚠️ category_id 必须是数据库里的真实 id（一级：数码1/服饰6/家居11/美妆16/食品21/运动25）。
#    2026-10-21 曾错写成 1~6 的序号，点「秋日新装」跳进了手机通讯（id=2 是二级分类）。
BANNERS = [
    ("秋季数码新品首发 · 以旧换新最高补 500", "b02", "/shop/list?category_id=1", "home", True, None, None),
    ("秋日新装 · 女装上新 8 折起", "b03", "/shop/list?category_id=6", "home", True, None, None),
    ("家居焕新季 · 床品满 500 减 80", "b04", "/shop/list?category_id=11", "home", True, None, None),
    ("美妆节 · 满 199 减 30", "b05", "/shop/list?category_id=16", "home", True, None, None),
    ("产地直发 · 生鲜次日达", "b06", "/shop/list?category_id=21", "home", True, None, "2026-10-15 23:59:59"),
    ("运动户外专场 · 装备满 300 减 40", "b07", "/shop/list?category_id=25", "home", False, None, None),
    ("88 会员日 · 积分翻倍", "b08", "/home", "home", True, "2026-10-28 00:00:00", "2026-11-02 23:59:59"),
    ("双 11 预热 · 定金翻倍抵", "b01", "/home", "home", True, "2026-10-25 00:00:00", "2026-11-12 23:59:59"),
    ("数码电器 · 大牌直降", "b02", "/shop/list?category_id=1", "category", True, None, None),
    ("服饰鞋包 · 秋冬上新", "b03", "/shop/list?category_id=6", "category", True, None, None),
    ("家居生活 · 好物焕新", "b04", "/shop/list?category_id=11", "category", True, None, None),
    ("美妆个护 · 大牌小样", "b05", "/shop/list?category_id=16", "category", True, None, None),
    ("食品生鲜 · 产地直采", "b06", "/shop/list?category_id=21", "category", True, None, None),
    ("运动户外 · 轻装上路", "b07", "/shop/list?category_id=25", "category", True, None, None),
    ("双 11 预售会场", "b01", "/home", "category", True, None, None),
]

# ====== 订单：(几天前, 几点, 顾客序号, [(商品图片编号, 第几个 SKU, 数量)], 目标状态) ======
# 状态分布：已完成 10 / 待收货 5 / 待发货 5 / 已退款 2 / 已取消 2
ORDERS = [
    (29, 10, 0, [("p07", 0, 1)], "completed"),
    (27, 15, 1, [("p19", 0, 3)], "completed"),
    (26, 9, 2, [("p05", 0, 1)], "completed"),
    (24, 20, 3, [("p03", 0, 1), ("p13", 1, 2)], "completed"),
    (21, 11, 4, [("p11", 0, 1)], "completed"),
    (19, 16, 5, [("p15", 1, 1)], "completed"),
    (17, 14, 6, [("p18", 1, 2)], "completed"),
    (15, 10, 7, [("p22", 1, 1)], "completed"),
    (12, 19, 8, [("p17", 0, 1), ("p18", 0, 1)], "completed"),
    (10, 13, 9, [("p23", 0, 1)], "completed"),
    (9, 11, 10, [("p21", 0, 1)], "refunded"),
    (8, 17, 11, [("p16", 1, 2)], "refunded"),
    (7, 9, 0, [("p12", 1, 1)], "cancelled"),
    (6, 21, 2, [("p09", 2, 1)], "cancelled"),
    (5, 10, 3, [("p02", 0, 1)], "pending_receive"),
    (4, 14, 5, [("p14", 1, 1)], "pending_receive"),
    (3, 18, 1, [("p06", 0, 1)], "pending_receive"),
    (3, 11, 8, [("p20", 1, 3)], "pending_receive"),
    (2, 16, 4, [("p10", 0, 1)], "pending_receive"),
    (1, 10, 6, [("p24", 0, 1), ("p13", 0, 1)], "pending_ship"),
    (1, 15, 9, [("p08", 1, 1)], "pending_ship"),
    (1, 20, 11, [("p01", 1, 1)], "pending_ship"),
    (0, 9, 7, [("p04", 0, 1)], "pending_ship"),
    (0, 13, 10, [("p19", 1, 2), ("p20", 0, 2)], "pending_ship"),
]

BOOKS = [
    ("Python 编程：从入门到实践（第 3 版）", "Eric Matthes"),
    ("流畅的 Python（第 2 版）", "Luciano Ramalho"),
    ("深入理解计算机系统（原书第 3 版）", "Randal E. Bryant"),
    ("算法导论（原书第 3 版）", "Thomas H. Cormen"),
    ("高性能 MySQL（第 4 版）", "Silvia Botros"),
    ("Redis 设计与实现", "黄健宏"),
    ("设计数据密集型应用", "Martin Kleppmann"),
    ("代码整洁之道", "Robert C. Martin"),
    ("重构：改善既有代码的设计（第 2 版）", "Martin Fowler"),
    ("深入理解 Java 虚拟机（第 3 版）", "周志明"),
    ("计算机网络：自顶向下方法（第 8 版）", "James F. Kurose"),
    ("操作系统导论", "Remzi H. Arpach-Dusseau"),
    ("图解 HTTP", "上野宣"),
    ("大话数据结构", "程杰"),
    ("深入浅出 Node.js", "朴灵"),
]


def clear(db):
    db.execute(text(
        "TRUNCATE TABLE goods_sku, order_items, orders, goods, banners, categories, books "
        "RESTART IDENTITY CASCADE"
    ))
    db.commit()
    print("已清空 分类/轮播/商品/SKU/订单/明细/图书（users 与 regions 保留）")


def seed_users(db):
    created = []
    for username, nickname, phone in USERS:
        exists = db.query(user_service.User).filter(user_service.User.username == username).first()
        if exists:
            created.append(exists)
            continue
        user = user_service.register(db, UserCreate(
            username=username, password=PASSWORD, phone=phone, nickname=nickname,
        ))
        created.append(user)
    # 订单全是「余额支付」，余额却都是 0 就对不上了。垫一笔够花的余额
    for user in created:
        db.execute(text("UPDATE users SET balance = :b WHERE id = :i"),
                   {"b": random.randint(3000, 12000), "i": user.id})
    db.commit()
    print(f"顾客 {len(created)} 个（密码统一 {PASSWORD}）")
    return created


def seed_categories(db):
    id_by_name = {}
    for pname, icon, subs in CATEGORIES:
        parent = category_service.create(db, CategoryCreate(
            name=pname, parent_id=None, image_url=URLS[icon],
        ))
        id_by_name[pname] = parent["id"]
        for sname, attrs in subs:
            child = category_service.create(db, CategoryCreate(
                name=sname,
                parent_id=parent["id"],
                filter_attrs=[FilterAttr(name=n, options=v) for n, v in attrs],
            ))
            id_by_name[sname] = child["id"]
    total = sum(1 + len(s) for _, _, s in CATEGORIES)
    print(f"分类 {total} 个（{len(CATEGORIES)} 个一级 + {total - len(CATEGORIES)} 个二级）")
    return id_by_name


def seed_banners(db):
    seen_category = 0
    for title, img, link, position, enabled, start, end in BANNERS:
        # 分类页的 sort 从 100 起：后端列表是「sort, id」排序，两个展示位各自从 0 编号的话
        # 列表里首页/分类页会交替出现（1、9、2、10…），看着像丢了一半数据
        sort = None
        if position == "category":
            sort = 100 + seen_category
            seen_category += 1
        banner_service.create(db, BannerCreate(
            title=title,
            image_url=URLS[img],
            link_url=link,
            position=position,
            sort=sort,
            is_enabled=enabled,
            start_at=datetime.fromisoformat(start) if start else None,
            end_at=datetime.fromisoformat(end) if end else None,
        ))
    print(f"轮播图 {len(BANNERS)} 条（首页 8 / 分类页 7，含待上线与已关停各 1 条）")


def seed_goods(db, cat_ids):
    goods_ids = {}
    sku_total = 0
    for img, name, cat, desc, skus in GOODS:
        payload = GoodsCreate(
            name=name,
            category_id=cat_ids[cat],
            cover_url=URLS[img],
            description=desc,
            skus=[SkuIn(specs=s, price=p, stock=st) for s, p, st in skus],
        )
        created = goods_service.create(db, payload)
        goods_ids[img] = created["id"]
        sku_total += len(skus)
    print(f"商品 {len(GOODS)} 个，SKU {sku_total} 个")
    return goods_ids


def seed_orders(db, users, goods_ids):
    # 下单必须指定具体 SKU，按创建顺序把 sku_id 取出来
    sku_map = {img: [s["id"] for s in goods_service.get_goods(db, gid)["skus"]]
               for img, gid in goods_ids.items()}

    now = datetime.now()
    for days_ago, hour, user_idx, items, target in ORDERS:
        order_user = users[user_idx]
        payload = OrderCreate(
            receiver_name=order_user.nickname,
            address=ADDRESSES[user_idx],
            payment_method="balance",
            user_id=order_user.id,
            items=[
                OrderItemIn(goods_id=goods_ids[img], sku_id=sku_map[img][sku_idx], quantity=qty)
                for img, sku_idx, qty in items
            ],
        )
        created = order_service.create(db, payload)
        oid = created["id"]

        # 推进状态：状态机不允许跳步，只能一步步走
        if target in ("pending_receive", "completed", "refunded"):
            order_service.ship(db, oid)
        if target == "completed":
            order_service.receive(db, oid)
        elif target == "refunded":
            order_service.refund(db, oid)
        elif target == "cancelled":
            order_service.cancel(db, oid)

        # 倒填时间：下单时间 = N 天前的某个整点。order_no 里带日期，一起改
        when = (now - timedelta(days=days_ago)).replace(
            hour=hour, minute=random.randint(0, 59), second=random.randint(0, 59), microsecond=0
        )
        order_no = "YD" + when.strftime("%Y%m%d%H%M%S") + f"{random.randint(0, 9999):04d}"
        db.execute(text(
            "UPDATE orders SET created_at = :t, updated_at = :t, order_no = :no WHERE id = :id"
        ), {"t": when, "no": order_no, "id": oid})
    db.commit()
    print(f"订单 {len(ORDERS)} 笔（已退款 2 / 已取消 2 / 待发货 5 / 待收货 5 / 已完成 10）")


def backdate(db, users, goods_ids):
    """把注册时间 / 上架时间 / 建分类时间散到过去，别让后台满屏「今天」

    全是今天会有两个后果：看板「今日新增用户」凭空多出十几个，
    商品列表一排「10-20 创建」也不像一家开了一年的店。
    留 2 个用户和 2 个商品在今天就够看板出数了。
    """
    now = datetime.now()

    def stamp(table, ids, days_list):
        for oid, days in zip(ids, days_list):
            when = (now - timedelta(days=days)).replace(
                hour=random.randint(8, 21), minute=random.randint(0, 59), second=0, microsecond=0
            )
            db.execute(text(f"UPDATE {table} SET created_at=:t WHERE id=:i"),
                       {"t": when, "i": oid})

    stamp("users", [u.id for u in users], [0, 0, 1, 2, 5, 9, 14, 21, 30, 47, 68, 95])
    stamp("goods", list(goods_ids.values()),
          [0, 0, 1, 3, 5, 8, 12, 16, 21, 26, 31, 37, 44, 52, 58, 63, 70, 76, 82, 88, 95, 102, 110, 118])

    cats = [r[0] for r in db.execute(text("SELECT id FROM categories ORDER BY id")).all()]
    stamp("categories", cats, [230 - i * 7 for i in range(len(cats))])

    banners = [r[0] for r in db.execute(text("SELECT id FROM banners ORDER BY id")).all()]
    stamp("banners", banners, [88 - i * 5 for i in range(len(banners))])

    # 订单的 updated_at 落在 created_at 之后（发货/收货都晚于下单），否则时间轴反了
    db.execute(text(
        "UPDATE orders SET updated_at = LEAST(created_at + interval '2 days', now()) "
        "WHERE updated_at < created_at"
    ))
    db.commit()
    print("时间已倒填（用户/商品/分类/轮播图）")


def seed_books(db):
    db.add_all([Book(title=t, author=a) for t, a in BOOKS])
    db.commit()
    print(f"图书 {len(BOOKS)} 本")


# 历史累计销量基数：库里的 24 笔订单只有近 30 天，光靠它们商品列表的销量全是 0/1，
# 一眼就是个刚上线没卖出去的店。这里按「日用品高、大件低」给每个 SKU 垫一个基数，
# 表示开店以来卖掉的历史量。看板的热销榜另有口径（只算近 N 日订单），不受影响。
SALES_BASE = {
    "p01": 46, "p02": 88, "p03": 156, "p04": 32, "p05": 214, "p06": 74,
    "p07": 386, "p08": 245, "p09": 302, "p10": 96, "p11": 178, "p12": 268,
    "p13": 512, "p14": 132, "p15": 165, "p16": 623, "p17": 448, "p18": 736,
    "p19": 574, "p20": 812, "p21": 395, "p22": 118, "p23": 87, "p24": 203,
}


def seed_sales_history(db, goods_ids):
    """给每个 SKU 垫历史销量（同一商品的几个规格按序号递增）"""
    for img, gid in goods_ids.items():
        base = SALES_BASE[img]
        for idx, sku in enumerate(goods_service.get_goods(db, gid)["skus"]):
            sales = base + idx * 17 + random.randint(0, 12)
            db.execute(text("UPDATE goods_sku SET sales = :s WHERE id = :i"),
                       {"s": sales, "i": sku["id"]})
    db.commit()
    print("历史销量已垫（商品列表不再全是 0）")


def main():
    with SessionLocal() as db:
        clear(db)
        users = seed_users(db)
        cat_ids = seed_categories(db)
        seed_banners(db)
        goods_ids = seed_goods(db, cat_ids)
        seed_sales_history(db, goods_ids)
        seed_orders(db, users, goods_ids)
        backdate(db, users, goods_ids)
        seed_books(db)

        print("\n—— 最终行数 ——")
        for t in ["users", "categories", "banners", "goods", "goods_sku",
                  "orders", "order_items", "regions", "books"]:
            n = db.execute(text(f'SELECT count(*) FROM "{t}"')).scalar()
            print(f"  {t:12s} {n}")


if __name__ == "__main__":
    main()
