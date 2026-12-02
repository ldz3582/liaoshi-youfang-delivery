# -*- coding: utf-8 -*-
"""订单服务：下单、商家出餐、骑手配送、状态流转与看板。

一条完整的校园外卖链路：
    学生按餐次下单（送到宿舍楼下）
      → 商家（食堂）接单 → 制作 → 出餐
      → 骑手接单 → 到店取餐 → 配送 → 送达楼下 → 完成。
状态机是单向的，非法流转一律拒绝，并把时间线写进订单，便于测试时逐条核对。
"""

import datetime
import hashlib
import json
import re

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


def _minutes_between(timeline, start, end):
    t = {e["status"]: e["t"] for e in timeline}
    if start not in t or end not in t:
        return None
    try:
        a = datetime.datetime.strptime(t[start], "%Y-%m-%d %H:%M:%S")
        b = datetime.datetime.strptime(t[end], "%Y-%m-%d %H:%M:%S")
        return (b - a).total_seconds() / 60
    except ValueError:
        return None


def active_for(plan_id, meal):
    return db.q1("SELECT * FROM orders WHERE plan_id=? AND meal=? AND status NOT IN ('done','cancelled')",
                 (plan_id, meal))


def create(user, plan, meal, note="", building="", room="", phone_tail=""):
    """按方案中的某一餐下单。一个食堂一张订单；必须填写配送楼栋与房间号。"""
    m = (plan.get("meals") or {}).get(meal)
    if not m or not m.get("available") or not m.get("dishes"):
        return None, "这一餐还没有可用方案，请先生成方案"
    if active_for(plan["id"], meal):
        return None, "这一餐已经有进行中的订单，请勿重复下单"

    building = (building or "").strip()
    room = (room or "").strip()
    if building not in config.DORM_BUILDINGS:
        return None, "请选择配送宿舍楼（学苑1–5号楼 / 紫藤1–6号楼）"
    if not re.fullmatch(r"\d{1,5}", room):
        return None, "请填写房间号，例如 412"

    items = [{"id": d["id"], "name": d["name"], "window": d["window"],
              "price": d["price"], "kcal": d["kcal"], "protein": d["protein"]}
             for d in m["dishes"]]
    amount = round(sum(i["price"] for i in items), 1)
    shop = db.q1("SELECT * FROM shops WHERE canteen=?", (plan["canteen"],))
    if not shop:
        return None, "该食堂暂未开通在线接单"

    phone = (phone_tail or user.get("phone_tail") or "").strip()
    if phone and not re.fullmatch(r"\d{1,4}", phone):
        return None, "手机号后四位需为 1–4 位数字"
    oid = _next_id()
    fee = round(float(config.DELIVERY_FEE), 1)
    address = f"{building} {room}室"
    timeline = [{"t": _now(), "status": "pending", "text": "下单成功（模拟支付），等待商家接单", "by": "student"}]
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO orders(id,user_id,plan_id,canteen,shop_id,meal,items,amount,delivery_fee,note,"
            "building,room,address,phone_tail,pickup_code,status,created_at,updated_at,timeline)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (oid, user["id"], plan["id"], plan["canteen"], shop["id"], meal, _dumps(items),
             amount, fee, (note or "")[:80], building, room, address, phone,
             _pickup_code(oid), "pending", _now(), _now(), _dumps(timeline)))
        # 记住常用配送楼栋（体质问卷的宿舍题也是这 11 栋）
        conn.execute("UPDATE users SET dorm=? WHERE id=?", (building, user["id"]))
        prof = conn.execute("SELECT answers FROM profiles WHERE user_id=?", (user["id"],)).fetchone()
        if prof:
            try:
                ans = json.loads(prof["answers"])
            except (TypeError, ValueError):
                ans = None
            if isinstance(ans, dict) and ans.get("dorm") != building:
                ans["dorm"] = building
                conn.execute("UPDATE profiles SET answers=? WHERE user_id=?",
                             (_dumps(ans), user["id"]))
    return get(oid), ""


def get(order_id):
    row = db.q1("SELECT * FROM orders WHERE id=?", (order_id,))
    return _row(row) if row else None


def _row(row):
    keys = row.keys()
    fee = round(float(row["delivery_fee"]), 1) if "delivery_fee" in keys and row["delivery_fee"] is not None else 0.0
    building = row["building"] if "building" in keys else ""
    room = row["room"] if "room" in keys else ""
    address = row["address"] if "address" in keys else ""
    if not address and building:
        address = f"{building} {room}室" if room else building
    return {
        "id": row["id"], "user_id": row["user_id"], "plan_id": row["plan_id"],
        "canteen": row["canteen"], "shop_id": row["shop_id"], "meal": row["meal"],
        "items": _loads(row["items"]), "amount": row["amount"], "delivery_fee": fee,
        "total": round(row["amount"] + fee, 1), "note": row["note"],
        "building": building, "room": room, "address": address,
        "phone_tail": row["phone_tail"] if "phone_tail" in keys else "",
        "pickup_code": row["pickup_code"], "status": row["status"],
        "status_label": config.ORDER_LABEL.get(row["status"], row["status"]),
        "rider_id": row["rider_id"] if "rider_id" in keys else None,
        "rider_name": (row["rider_name"] if "rider_name" in keys else "") or "",
        "rider_phone": (row["rider_phone"] if "rider_phone" in keys else "") or "",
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


def for_rider(rider_id):
    """骑手工作台三组数据：可抢单、我的配送中、我的历史。"""
    available = [_row(r) for r in db.q(
        "SELECT * FROM orders WHERE status='ready' AND (rider_id IS NULL OR rider_id=0)"
        " ORDER BY created_at ASC")]
    active = [_row(r) for r in db.q(
        "SELECT * FROM orders WHERE rider_id=? AND status IN ('rider_taken','picked')"
        " ORDER BY updated_at ASC", (rider_id,))]
    done = [_row(r) for r in db.q(
        "SELECT * FROM orders WHERE rider_id=? AND status='done'"
        " ORDER BY updated_at DESC LIMIT 50", (rider_id,))]
    return {"available": available, "active": active, "done": done}


def advance(order_id, actor, action="next"):
    """actor 为当前登录用户；学生只能取消，商家只能推进/取消自己食堂的单。

    出餐（ready）之后订单交给骑手，商家端不能再推进。
    """
    row = db.q1("SELECT * FROM orders WHERE id=?", (order_id,))
    if not row:
        return None, "订单不存在"
    order = _row(row)
    if order["status"] in ("done", "cancelled"):
        return None, f"订单已是「{order['status_label']}」，不能继续操作"

    if actor["role"] == "rider":
        return None, "骑手请使用骑手端的接单 / 取餐 / 送达操作"
    if actor["role"] == "merchant":
        if actor.get("shop_id") != order["shop_id"]:
            return None, "无权操作其他食堂的订单"
    elif actor["role"] == "student":
        if actor["id"] != order["user_id"]:
            return None, "无权操作他人的订单"
    else:
        return None, "无权操作订单"

    if action == "cancel":
        if actor["role"] == "student":
            if order["status"] != "pending":
                return None, "商家已接单，不能直接取消，请联系食堂"
        else:
            if order["status"] not in ("pending", "accepted", "cooking"):
                return None, "餐品已出餐并交给骑手，不能取消"
        new_status = "cancelled"
        text = "学生取消订单" if actor["role"] == "student" else "商家取消订单"
    elif action == "next":
        if actor["role"] != "merchant":
            return None, "只有商家可以推进订单"
        if order["status"] not in config.ORDER_FLOW:
            if order["status"] == "ready":
                return None, "已出餐，正在等待骑手接单"
            return None, "当前状态由骑手推进，商家不能操作"
        new_status, _, text = config.ORDER_FLOW[order["status"]]
    else:
        return None, "未知操作"

    timeline = order["timeline"]
    timeline.append({"t": _now(), "status": new_status, "text": text, "by": actor["role"]})
    with db.tx() as conn:
        conn.execute("UPDATE orders SET status=?, updated_at=?, timeline=? WHERE id=?",
                     (new_status, _now(), _dumps(timeline), order_id))
    return get(order_id), ""


def _claim(order_id, rider, expect):
    row = db.q1("SELECT * FROM orders WHERE id=?", (order_id,))
    if not row:
        return None, "订单不存在"
    o = _row(row)
    if o["status"] != expect:
        return None, f"订单当前是「{o['status_label']}」，不能执行该操作"
    if o["rider_id"] not in (None, 0) and o["rider_id"] != rider["id"]:
        return None, "该订单已被其他骑手接单"
    return o, ""


def rider_accept(order_id, rider):
    """骑手抢单：只接受「已出餐、还没有骑手」的订单，用条件更新防并发抢单。"""
    row = db.q1("SELECT * FROM orders WHERE id=?", (order_id,))
    if not row:
        return None, "订单不存在"
    o = _row(row)
    if o["rider_id"] not in (None, 0):
        if o["rider_id"] == rider["id"]:
            return None, "你已经接过这笔订单"
        return None, "该订单已被其他骑手接单"
    if o["status"] != "ready":
        return None, f"订单当前是「{o['status_label']}」，暂时不能接单"
    timeline = o["timeline"]
    timeline.append({"t": _now(), "status": "rider_taken",
                     "text": f"骑手已接单，正在赶往{o['canteen']}取餐", "by": "rider"})
    with db.tx() as conn:
        cur = conn.execute(
            "UPDATE orders SET status='rider_taken', rider_id=?, rider_name=?, rider_phone=?,"
            " updated_at=?, timeline=? WHERE id=? AND status='ready' AND (rider_id IS NULL OR rider_id=0)",
            (rider["id"], rider["name"], rider.get("phone_tail") or "", _now(), _dumps(timeline), order_id))
        if cur.rowcount != 1:
            return None, "手慢了，该订单已被其他骑手接走"
    return get(order_id), ""


def rider_pickup(order_id, rider):
    o, msg = _claim(order_id, rider, "rider_taken")
    if not o:
        return None, msg
    timeline = o["timeline"]
    timeline.append({"t": _now(), "status": "picked",
                     "text": f"骑手已取餐，正在配送至{o['address']}", "by": "rider"})
    with db.tx() as conn:
        cur = conn.execute(
            "UPDATE orders SET status='picked', updated_at=?, timeline=? WHERE id=?"
            " AND status='rider_taken' AND rider_id=?",
            (_now(), _dumps(timeline), order_id, rider["id"]))
        if cur.rowcount != 1:
            return None, "订单状态已变化，请刷新后重试"
    return get(order_id), ""


def rider_deliver(order_id, rider):
    o, msg = _claim(order_id, rider, "picked")
    if not o:
        return None, msg
    timeline = o["timeline"]
    timeline.append({"t": _now(), "status": "done",
                     "text": f"已送达{o['address']}楼下，请凭取餐码取餐", "by": "rider"})
    with db.tx() as conn:
        cur = conn.execute(
            "UPDATE orders SET status='done', updated_at=?, timeline=? WHERE id=?"
            " AND status='picked' AND rider_id=?",
            (_now(), _dumps(timeline), order_id, rider["id"]))
        if cur.rowcount != 1:
            return None, "订单状态已变化，请刷新后重试"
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

    # 平均出餐时长：accepted → ready；平均配送时长：picked → done
    prepare = [m for m in (_minutes_between(o["timeline"], "accepted", "ready") for o in orders) if m is not None]
    deliver = [m for m in (_minutes_between(o["timeline"], "picked", "done") for o in orders) if m is not None]

    return {
        "total": len(orders), "today": len(today_orders),
        "gmv": gmv, "today_gmv": round(sum(o["amount"] for o in today_orders if o["status"] == "done"), 1),
        "pending": sum(1 for o in orders if o["status"] == "pending"),
        "waiting_rider": sum(1 for o in orders if o["status"] == "ready"),
        "delivering": sum(1 for o in orders if o["status"] in ("rider_taken", "picked")),
        "by_status": by_status,
        "top_dishes": [{"name": n, "count": c, "amount": round(dish_amount.get(n, 0), 1)} for n, c in top],
        "avg_prepare_min": round(sum(prepare) / len(prepare), 1) if prepare else None,
        "avg_deliver_min": round(sum(deliver) / len(deliver), 1) if deliver else None,
        "done": len(done),
        "cancel_rate": round(sum(1 for o in orders if o["status"] == "cancelled") / len(orders) * 100, 1) if orders else 0,
    }


def rider_stats(rider_id):
    orders = [_row(r) for r in db.q("SELECT * FROM orders WHERE rider_id=?", (rider_id,))]
    today = datetime.date.today().isoformat()
    done = [o for o in orders if o["status"] == "done"]
    today_done = [o for o in done if o["updated_at"][:10] == today]
    active = [o for o in orders if o["status"] in ("rider_taken", "picked")]
    available = db.q1("SELECT COUNT(*) AS c FROM orders WHERE status='ready'"
                      " AND (rider_id IS NULL OR rider_id=0)")["c"]
    durations = [m for m in (_minutes_between(o["timeline"], "picked", "done") for o in done) if m is not None]
    return {
        "available": available,
        "active": len(active),
        "today_done": len(today_done),
        "total_done": len(done),
        "today_income": round(sum(o["delivery_fee"] for o in today_done), 1),
        "total_income": round(sum(o["delivery_fee"] for o in done), 1),
        "avg_deliver_min": round(sum(durations) / len(durations), 1) if durations else None,
    }
