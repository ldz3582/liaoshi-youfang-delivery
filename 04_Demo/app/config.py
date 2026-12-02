# -*- coding: utf-8 -*-
"""全局配置。所有路径都相对项目根目录解析，保证换机器也能跑。"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
WEB = ROOT / "web"
DB_PATH = DATA / "app.db"
DISHES_JSON = DATA / "dishes.json"
EXERCISES_JSON = DATA / "exercises.json"

CANTEENS = ["楠苑", "雅苑", "湖苑"]
COOKIE_NAME = "lsyf_session"
SESSION_DAYS = 7

# 校园配送：骑手只送到宿舍楼下（聊城大学西校区）
DELIVERY_FEE = 2.0
DORM_GROUPS = [
    {"zone": "学苑", "buildings": [f"学苑{i}号楼" for i in range(1, 6)]},
    {"zone": "紫藤", "buildings": [f"紫藤{i}号楼" for i in range(1, 7)]},
]
DORM_BUILDINGS = [b for g in DORM_GROUPS for b in g["buildings"]]

# 演示账号（首次初始化时写入；登录页会展示，教师可自行验证）
DEMO_STUDENTS = [
    {"sid": "20240001", "name": "李同学", "password": "123456", "dorm": "学苑3号楼", "phone_tail": "8899"},
    {"sid": "20240002", "name": "王同学", "password": "123456", "dorm": "紫藤2号楼", "phone_tail": "6677"},
]
DEMO_MERCHANTS = [
    {"sid": "ny001", "name": "楠苑 · 张师傅", "password": "123456", "shop_id": "SH-NY"},
    {"sid": "yy001", "name": "雅苑 · 刘师傅", "password": "123456", "shop_id": "SH-YY"},
    {"sid": "hy001", "name": "湖苑 · 陈师傅", "password": "123456", "shop_id": "SH-HY"},
]
DEMO_RIDERS = [
    {"sid": "rider001", "name": "骑手 · 王师傅", "password": "123456", "phone_tail": "6688"},
    {"sid": "rider002", "name": "骑手 · 李师傅", "password": "123456", "phone_tail": "3322"},
]

# 订单状态机：商家负责「接单 → 制作 → 出餐」，出餐后交给骑手。
ORDER_FLOW = {
    "pending": ("accepted", "接单", "商家已接单，正在备餐"),
    "accepted": ("cooking", "开始制作", "后厨开始制作你的餐品"),
    "cooking": ("ready", "出餐完成", "餐品已出餐，正在等待骑手接单"),
}
# 骑手状态机：接单 → 到店取餐 → 送达宿舍楼下
RIDER_FLOW = {
    "ready": ("rider_taken", "接单", "骑手已接单，正在赶往食堂取餐"),
    "rider_taken": ("picked", "确认取餐", "骑手已取餐，正在配送至宿舍楼下"),
    "picked": ("done", "确认送达", "餐品已送达宿舍楼下，请及时取餐"),
}
ORDER_LABEL = {
    "pending": "待接单", "accepted": "已接单", "cooking": "制作中",
    "ready": "待骑手接单", "rider_taken": "骑手已接单", "picked": "配送中",
    "done": "已送达", "cancelled": "已取消",
}
