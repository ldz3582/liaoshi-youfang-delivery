# -*- coding: utf-8 -*-
"""账号与会话：注册、登录、Cookie 会话。"""

import datetime
import re

from . import config, db
from .security import hash_password, new_token, verify_password


def _user(row):
    if not row:
        return None
    return {"id": row["id"], "sid": row["sid"], "name": row["name"], "role": row["role"],
            "dorm": row["dorm"], "phone_tail": row["phone_tail"], "shop_id": row["shop_id"],
            "created_at": row["created_at"]}


def register(sid, name, password, dorm="", phone_tail=""):
    sid, name = (sid or "").strip(), (name or "").strip()
    if not sid or not name or not password:
        return None, "学号、姓名、密码都要填"
    if not (sid.isdigit() and 6 <= len(sid) <= 16):
        return None, "学号需为 6–16 位数字"
    if len(password) < 6:
        return None, "密码至少 6 位"
    if dorm and dorm not in config.DORM_BUILDINGS:
        return None, "宿舍楼请从学苑1–5号楼 / 紫藤1–6号楼中选择"
    if phone_tail and not re.fullmatch(r"\d{1,4}", phone_tail):
        return None, "手机号后四位需为 1–4 位数字"
    if db.q1("SELECT 1 FROM users WHERE sid=?", (sid,)):
        return None, "该学号已注册，请直接登录"
    h, salt = hash_password(password)
    with db.tx() as conn:
        cur = conn.execute(
            "INSERT INTO users(sid,name,role,password_hash,salt,dorm,phone_tail,created_at)"
            " VALUES(?,?,?,?,?,?,?,datetime('now','localtime'))",
            (sid, name, "student", h, salt, dorm, phone_tail))
        uid = cur.lastrowid
    return _user(db.q1("SELECT * FROM users WHERE id=?", (uid,))), ""


def login(sid, password):
    row = db.q1("SELECT * FROM users WHERE sid=?", ((sid or "").strip(),))
    if not row or not verify_password(password or "", row["password_hash"], row["salt"]):
        return None, "学号或密码不正确"
    return _user(row), ""


def create_session(user_id):
    token = new_token()
    now = datetime.datetime.now()
    expires = now + datetime.timedelta(days=config.SESSION_DAYS)
    with db.tx() as conn:
        conn.execute("INSERT INTO sessions(token,user_id,created_at,expires_at) VALUES(?,?,?,?)",
                     (token, user_id, now.strftime("%Y-%m-%d %H:%M:%S"),
                      expires.strftime("%Y-%m-%d %H:%M:%S")))
    return token


def user_for_token(token):
    if not token:
        return None
    row = db.q1("SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id"
                " WHERE s.token=? AND s.expires_at > datetime('now','localtime')", (token,))
    return _user(row)


def drop_session(token):
    if token:
        with db.tx() as conn:
            conn.execute("DELETE FROM sessions WHERE token=?", (token,))


def profile_for(user_id):
    import json
    row = db.q1("SELECT * FROM profiles WHERE user_id=?", (user_id,))
    if not row:
        return None
    return {"answers": json.loads(row["answers"]), "result": json.loads(row["result"]),
            "updated_at": row["updated_at"]}


def save_profile(user_id, answers, result):
    import json
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO profiles(user_id,answers,result,updated_at) VALUES(?,?,?,datetime('now','localtime'))"
            " ON CONFLICT(user_id) DO UPDATE SET answers=excluded.answers,"
            " result=excluded.result, updated_at=excluded.updated_at",
            (user_id, json.dumps(answers, ensure_ascii=False), json.dumps(result, ensure_ascii=False)))
