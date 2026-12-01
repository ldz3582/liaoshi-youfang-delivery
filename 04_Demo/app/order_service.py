# -*- coding: utf-8 -*-
"""订单服务：下单、状态流转、商家看板。

订单是「方案 → 交易」的落点：
    学生按餐次下单 → 商家（食堂）接单 → 制作 → 待取餐 → 完成。
状态机是单向的，非法流转一律拒绝，并把时间线写进订单，便于测试时逐条核对。
"""

import datetime
import hashlib
import json
import random

from . import config, db, plan_service


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _dumps(obj):
    return json.dumps(obj, ensure_ascii=False)


def _loads(s):
    return json.loads(s) if s else []


def _pickup_code(order_id):
    n = int(hashlib.md5(order_id.encode("utf-8")).hexdigest(), 16) % 9000 + 1000
    return str(n)


def _next_id():
    day = datetime.date.today().strftime("%Y%m%d")
    prefix = f"LS{day}"
    rows = db.q("SELECT id FROM orders WHERE id LIKE ?", (prefix + "%",))
    used = set()
    for r in rows:
        try:
            used.add(int(r["id"][len(prefix):]))
        except ValueError:
            pass
    n = 1
    while n in used:
        n += 1
    return f"{prefix}{n:03d}"


def active_for(plan_id, meal):
    return db.q1("SELECT * FROM orders WHERE plan_id=? AND meal=? AND status NOT IN ('done','cancelled')",
                 (plan_id, meal))


def create(user, plan, meal, note="", pickup_window="午餐"):
    """按方案中的某一餐下单。一个食堂一张订单，便于单一商家接单。"""
    m = (plan.get("meals") or {}).get(meal)
    if not m or not m.get("available") or not m.get("dishes"):
        return None, "这一餐还没有可用方案，请先生成方案"
    if active_for(plan["id"], meal):
        return None, "这一餐已经有进行中的订单，请勿重复下单"
    items = [{"id": d["id"], "name": d["name"], "window": d["window"],
              "price": d["price"], "kcal": d["kcal"], "protein": d["protein"]}
             for d in m["dishes"]]
    amount = round(sum(i["price"] for i in items), 1)
    shop = db.q1("SELECT * FROM shops WHERE canteen=?", (plan["canteen"],))
    if not shop:
        return None, "该食堂暂未开通在线接单"
    oid = _next_id()
    timeline = [{"t": _now(), "status": "pending", "text": "下单成功（模拟支付），等待商家接单", "by": "student"}]
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO orders(id,user_id,plan_id,canteen,shop_id,meal,items,amount,note,pickup_code,status,"
            "created_at,updated_at,timeline) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (oid, user["id"], plan["id"], plan["canteen"], shop["id"], meal, _dumps(items),
             amount, (note or "")[:80], _pickup_code(oid), "pending", _now(), _now(), _dumps(timeline)))
    return get(oid), ""


def get(order_id):
    row = db.q1("SELECT * FROM orders WHERE id=?", (order_id,))
    return _row(row) if row else None


def _row(row):
    return {
        "id": row["id"], "user_id": row["user_id"], "plan_id": row["plan_id"],
        "canteen": row["canteen"], "shop_id": row["shop_id"], "meal": row["meal"],
        "items": _loads(row["items"]), "amount": row["amount"], "note": row["note"],
        "pickup_code": row["pickup_code"], "status": row["status"],
        "status_label": config.ORDER_LABEL.get(row["status"], row["status"]),
        "created_at": row["created_at"], "updated_at": row["updated_at"],
        "timeline": _loads(row["timeline"]),
    }


def for_user(user_id):
    return [_row(r) for r in db.q("SELECT * FROM orders WHERE user_id=? ORDER BY created_at DESC, rowid DESC",
                                  (user_id,))]


def for_shop(shop_id, status=None):
    if status:
        rows = db.q("SELECT * FROM orders WHERE shop_id=? AND status=? ORDER BY created_at ASC",
                    (shop_id, status))
    else:
        rows = db.q("SELECT * FROM orders WHERE shop_id=? ORDER BY created_at DESC, rowid DESC",
                    (shop_id,))
    return [_row(r) for r in rows]


def advance(order_id, actor, action="next"):
    """actor 为当前登录用户；学生只能取消，商家只能推进/取消自己食堂的单。"""
    row = db.q1("SELECT * FROM orders WHERE id=?", (order_id,))
    if not row:
        return None, "订单不存在"
    order = _row(row)
    if order["status"] in ("done", "cancelled"):
        return None, f"订单已是「{order['status_label']}」，不能继续操作"

    if actor["role"] == "merchant":
        if actor.get("shop_id") != order["shop_id"]:
            return None, "无权操作其他食堂的订单"
    elif actor["id"] != order["user_id"]:
        return None, "无权操作他人的订单"

    if action == "cancel":
        if actor["role"] == "student" and order["status"] != "pending":
            return None, "商家已接单，不能直接取消，请联系食堂"
        if actor["role"] not in ("student", "merchant"):
            return None, "无权取消订单"
        new_status = "cancelled"
        text = "学生取消订单" if actor["role"] == "student" else "商家取消订单"
    elif action == "next":
        if actor["role"] != "merchant":
            return None, "只有商家可以推进订单"
        if order["status"] not in config.ORDER_FLOW:
            return None, "当前状态不能推进"
        new_status, _, text = config.ORDER_FLOW[order["status"]]
    else:
        return None, "未知操作"

    timeline = order["timeline"]
    timeline.append({"t": _now(), "status": new_status, "text": text, "by": actor["role"]})
    with db.tx() as conn:
        conn.execute("UPDATE orders SET status=?, updated_at=?, timeline=? WHERE id=?",
                     (new_status, _now(), _dumps(timeline), order_id))
    return get(order_id), ""


def stats(shop_id=None):
    where, args = ("WHERE shop_id=?", (shop_id,)) if shop_id else ("", ())
    rows = db.q(f"SELECT * FROM orders {where}", args)
    orders = [_row(r) for r in rows]
    today = datetime.date.today().isoformat()
    today_orders = [o for o in orders if o["created_at"][:10] == today]
    done = [o for o in orders if o["status"] == "done"]
    gmv = round(sum(o["amount"] for o in done), 1)
    by_status = {}
    for o in orders:
        by_status[o["status_label"]] = by_status.get(o["status_label"], 0) + 1

    dish_count, dish_amount = {}, {}
    for o in done:
        for i in o["items"]:
            dish_count[i["name"]] = dish_count.get(i["name"], 0) + 1
            dish_amount[i["name"]] = dish_amount.get(i["name"], 0) + i["price"]
    top = sorted(dish_count.items(), key=lambda x: (-x[1], x[0]))[:5]

    # 平均出餐时长：accepted → ready
    durations = []
    for o in orders:
        t = {e["status"]: e["t"] for e in o["timeline"]}
        if "accepted" in t and "ready" in t:
            try:
                a = datetime.datetime.strptime(t["accepted"], "%Y-%m-%d %H:%M:%S")
                r = datetime.datetime.strptime(t["ready"], "%Y-%m-%d %H:%M:%S")
                durations.append((r - a).total_seconds() / 60)
            except ValueError:
                pass
    avg_prepare = round(sum(durations) / len(durations), 1) if durations else None

    return {
        "total": len(orders), "today": len(today_orders),
        "gmv": gmv, "today_gmv": round(sum(o["amount"] for o in today_orders if o["status"] == "done"), 1),
        "pending": sum(1 for o in orders if o["status"] == "pending"),
        "by_status": by_status,
        "top_dishes": [{"name": n, "count": c, "amount": round(dish_amount.get(n, 0), 1)} for n, c in top],
        "avg_prepare_min": avg_prepare,
        "done": len(done),
        "cancel_rate": round(sum(1 for o in orders if o["status"] == "cancelled") / len(orders) * 100, 1) if orders else 0,
    }
