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

# 演示账号（首次初始化时写入；登录页会展示，教师可自行验证）
DEMO_STUDENTS = [
    {"sid": "20240001", "name": "李同学", "password": "123456", "dorm": "楠苑3号楼412", "phone_tail": "8899"},
    {"sid": "20240002", "name": "王同学", "password": "123456", "dorm": "雅苑6号楼208", "phone_tail": "6677"},
]
DEMO_MERCHANTS = [
    {"sid": "ny001", "name": "楠苑 · 张师傅", "password": "123456", "shop_id": "SH-NY"},
    {"sid": "yy001", "name": "雅苑 · 刘师傅", "password": "123456", "shop_id": "SH-YY"},
    {"sid": "hy001", "name": "湖苑 · 陈师傅", "password": "123456", "shop_id": "SH-HY"},
]

# 订单状态机：状态 → (下一状态, 动作名, 学生端文案)
ORDER_FLOW = {
    "pending": ("accepted", "接单", "商家已接单，正在备餐"),
    "accepted": ("cooking", "开始制作", "后厨开始制作你的餐品"),
    "cooking": ("ready", "制作完成", "餐品已出餐，请到窗口取餐"),
    "ready": ("done", "完成取餐", "订单已完成，祝你用餐愉快"),
}
ORDER_LABEL = {
    "pending": "待接单", "accepted": "已接单", "cooking": "制作中",
    "ready": "待取餐", "done": "已完成", "cancelled": "已取消",
}
