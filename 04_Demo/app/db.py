# -*- coding: utf-8 -*-
"""SQLite 数据层：建表、连接、种子数据。

一个连接一个请求（check_same_thread=False + 线程锁在 server 层保证串行写入）。
所有业务表都带 created_at，便于测试时核对状态变更时间。
"""

import json
import sqlite3
import threading
from contextlib import contextmanager

from . import config

_lock = threading.RLock()
_conn = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  sid TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'student',
  password_hash TEXT NOT NULL,
  salt TEXT NOT NULL,
  dorm TEXT DEFAULT '',
  phone_tail TEXT DEFAULT '',
  shop_id TEXT DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS profiles(
  user_id INTEGER PRIMARY KEY,
  answers TEXT NOT NULL,
  result TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plans(
  id TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL,
  date TEXT NOT NULL,
  canteen TEXT NOT NULL,
  goal TEXT NOT NULL,
  meals TEXT NOT NULL,
  fitness TEXT NOT NULL,
  trace TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS orders(
  id TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL,
  plan_id TEXT,
  canteen TEXT NOT NULL,
  shop_id TEXT NOT NULL,
  meal TEXT NOT NULL,
  items TEXT NOT NULL,
  amount REAL NOT NULL,
  note TEXT DEFAULT '',
  pickup_code TEXT NOT NULL,
  status TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  timeline TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions(
  token TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS shops(
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  canteen TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open',
  merchant_sid TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS dish_status(
  dish_id TEXT PRIMARY KEY,
  status TEXT NOT NULL DEFAULT 'on'
);
CREATE TABLE IF NOT EXISTS checkins(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  plan_id TEXT NOT NULL,
  week INTEGER NOT NULL,
  day INTEGER NOT NULL,
  rpe INTEGER DEFAULT 6,
  note TEXT DEFAULT '',
  done_at TEXT NOT NULL,
  UNIQUE(user_id, plan_id, week, day)
);
CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_orders_shop ON orders(shop_id, created_at);
CREATE INDEX IF NOT EXISTS idx_plans_user ON plans(user_id, created_at);
"""


def connect():
    global _conn
    if _conn is None:
        config.DATA.mkdir(parents=True, exist_ok=True)
        _conn = sqlite3.connect(config.DB_PATH, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.execute("PRAGMA foreign_keys=ON")
    return _conn


@contextmanager
def tx():
    """写事务：锁 + commit/rollback。"""
    with _lock:
        conn = connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def q(sql, args=()):
    with _lock:
        return connect().execute(sql, args).fetchall()


def q1(sql, args=()):
    with _lock:
        row = connect().execute(sql, args).fetchone()
        return row


def init():
    from .security import hash_password

    with tx() as conn:
        conn.executescript(SCHEMA)

        # 食堂档口（按食堂建商家账号，一个食堂一个商家）
        for c in config.CANTEENS:
            sid = {"楠苑": "SH-NY", "雅苑": "SH-YY", "湖苑": "SH-HY"}[c]
            merchant = next(m for m in config.DEMO_MERCHANTS if m["shop_id"] == sid)
            conn.execute(
                "INSERT OR IGNORE INTO shops(id,name,canteen,status,merchant_sid) VALUES(?,?,?,?,?)",
                (sid, c, c, "open", merchant["sid"]),
            )

        for u in config.DEMO_STUDENTS:
            if not conn.execute("SELECT 1 FROM users WHERE sid=?", (u["sid"],)).fetchone():
                h, salt = hash_password(u["password"])
                conn.execute(
                    "INSERT INTO users(sid,name,role,password_hash,salt,dorm,phone_tail,created_at)"
                    " VALUES(?,?,?,?,?,?,?,datetime('now','localtime'))",
                    (u["sid"], u["name"], "student", h, salt, u["dorm"], u["phone_tail"]),
                )

        for m in config.DEMO_MERCHANTS:
            if not conn.execute("SELECT 1 FROM users WHERE sid=?", (m["sid"],)).fetchone():
                h, salt = hash_password(m["password"])
                conn.execute(
                    "INSERT INTO users(sid,name,role,password_hash,salt,shop_id,created_at)"
                    " VALUES(?,?,?,?,?,?,datetime('now','localtime'))",
                    (m["sid"], m["name"], "merchant", h, salt, m["shop_id"]),
                )

        # 菜品状态：默认全部可售
        raw = json.loads(config.DISHES_JSON.read_text(encoding="utf-8"))
        for d in raw["dishes"]:
            conn.execute("INSERT OR IGNORE INTO dish_status(dish_id,status) VALUES(?,?)",
                         (d["id"], "on"))


def soldout_ids():
    return {r["dish_id"] for r in q("SELECT dish_id FROM dish_status WHERE status='off'")}


def set_dish_status(dish_id, status):
    with tx() as conn:
        conn.execute("INSERT INTO dish_status(dish_id,status) VALUES(?,?)"
                     " ON CONFLICT(dish_id) DO UPDATE SET status=excluded.status",
                     (dish_id, status))
