# -*- coding: utf-8 -*-
"""方案服务：把体质档案翻译成约束 → 调三 Agent → 序列化三餐方案。

这里刻意不绕过 Agent：每一餐都真实走「检索 → 搭配 → 评析」链路，
并把 trace 存进方案，前端可以展开看 AI 为什么这样配。
"""

import datetime
import uuid

from engine.agents.agents import Orchestrator
from engine.core.core import Constraints, DishKB, Plan

from . import config, db, fitness
from .constitution import taste_to_spicy

GOAL_PHRASE = {"减脂": "想减脂", "增肌": "想增肌", "控糖": "要控糖", "均衡": ""}
MEALS = ["早餐", "午餐", "晚餐"]
BREAKFAST_BAD_MAINS = {"牛肉", "羊肉", "猪肉", "鸡肉", "鸭肉", "鱼", "虾", "排骨", "混合"}


def load_kb(include_soldout=False):
    kb = DishKB.load(config.DISHES_JSON)
    if not include_soldout:
        off = db.soldout_ids()
        if off:
            kept = [d for d in kb.dishes if d.id not in off]
            kb = DishKB(kept)
            kb.meta = getattr(kb, "meta", {}) or {}
    return kb


def _kb_for_meal(kb, meal, used):
    """早餐只留主食/汤/蛋奶豆；且全天不重复已经选过的菜。"""
    dishes = [d for d in kb.dishes if d.id not in used]
    if meal == "早餐":
        dishes = [d for d in dishes
                  if not (d.kind == "荤" and d.main in BREAKFAST_BAD_MAINS)
                  and not (d.kind == "半荤" and d.main in BREAKFAST_BAD_MAINS)]
    sub = DishKB(dishes)
    sub.meta = getattr(kb, "meta", {}) or {}
    return sub


MEAL_ORDER = {"早餐": 0, "午餐": 1, "晚餐": 2}


def dishes_mentioned(text):
    """把用户原话里出现的菜名认出来（"想吃香辣鸡腿堡" → ["香辣鸡腿堡"]）。

    规则词表不可能穷举所有菜名，直接拿菜单做最长匹配最稳。
    """
    if not text:
        return []
    kb = load_kb(include_soldout=True)
    hits = {d.name for d in kb.dishes if d.name and d.name in text}
    return sorted(hits, key=len, reverse=True)[:3]


def requirement_text(profile, meal):
    parts = [f"{profile.get('canteen', '楠苑')}{meal}", f"预算{profile.get('budget', 12):g}元"]
    cheat_meal = profile.get("_cheat_meal") or ""
    if cheat_meal == meal:
        parts.append("放纵餐")
        crave = list(profile.get("_craving") or [])
        if crave:
            parts.append("想吃" + "、".join(crave))
    elif cheat_meal and MEAL_ORDER.get(meal, 0) > MEAL_ORDER.get(cheat_meal, 0):
        parts.append("清淡一点")
    goal = GOAL_PHRASE.get(profile.get("goal"), "")
    if goal:
        parts.append(goal)
    spicy = int(profile.get("_spicy", taste_to_spicy(profile.get("taste"))))
    if spicy == 0:
        parts.append("不要辣")
    elif spicy == 2:
        parts.append("中辣封顶")
    if profile.get("_spicy_want"):
        parts.append("想吃辣的")
    avoid = list(dict.fromkeys((profile.get("avoid") or []) + (profile.get("_avoid_extra") or [])))
    if avoid:
        parts.append("、".join(f"不吃{a}" for a in avoid))
    return "，".join(parts)


def _constraints_from_request(req):
    c = Constraints(meal=req["meal"], goal=req["goal"], budget=req["budget"],
                    canteen=req["canteen"], max_spicy=req["max_spicy"],
                    avoid=list(req.get("avoid") or []))
    return c


def _dish(d):
    return {
        "id": d.id, "name": d.name, "canteen": d.canteen, "window": d.window,
        "kind": d.kind, "price": d.price, "kcal": d.kcal, "protein": d.protein,
        "veg": d.veg, "spicy": d.spicy, "fried": d.is_fried,
        "main": d.main, "allergens": list(d.allergens),
        "spicy_label": ["不辣", "微辣", "中辣", "重辣"][min(d.spicy, 3)],
    }


def _budget_note(plan, c):
    """预算没用足时说清原因，而不是假装这就是"预算内最好"。"""
    if getattr(c, "cheat", False):
        return ""            # 放纵餐本来就不追求用满预算，别再劝人加菜
    rate = plan.price / max(c.budget, 1e-6)
    if rate >= 0.7:
        return ""
    return (f"预算 {c.budget:g} 元只用到 {plan.price:.1f} 元（利用率 {rate:.0%}）："
            f"本食堂在「{c.goal}」目标下的热量带上限内，可选组合已经到价位天花板。"
            "想花满可以把预算挪给另一餐，或加一份小菜/水果")


def _plan_payload(plan, c, orch):
    lo, hi, p_target, v_target = c.targets()
    checks = orch.critic.check_plan(plan, c)
    warnings = list(plan.warnings)
    note = _budget_note(plan, c)
    if note:
        warnings.append(note)
    return {
        "dishes": [_dish(d) for d in plan.dishes],
        "kcal": round(plan.kcal), "protein": round(plan.protein, 1),
        "veg": round(plan.veg), "price": round(plan.price, 1),
        "checks": checks,
        "checks_passed": sum(1 for x in checks if x["结论"] == "达标"),
        "checks_total": len(checks),
        "warnings": warnings,
        "relaxations": list(plan.relaxations),
        "targets": {"kcal_lo": lo, "kcal_hi": hi, "protein": p_target, "veg": v_target},
    }


def build_meal(kb, profile, meal):
    text = requirement_text(profile, meal)
    orch = Orchestrator(kb)
    # 把上层解析出的结构化约束直接注入，别指望自然语言往返不丢信息
    cheat_meal = profile.get("_cheat_meal") or ""
    extra = {
        "craving": list(profile.get("_craving") or []) if cheat_meal == meal else [],
        "cheat": bool(cheat_meal) and cheat_meal == meal,
        "spicy_want": bool(profile.get("_spicy_want")),
    }
    res = orch.plan_meal(text, extra=extra)
    req = {"meal": meal, "goal": profile.get("goal", "均衡"),
           "budget": float(profile.get("budget") or 12),
           "canteen": profile.get("canteen", "楠苑"),
           "max_spicy": taste_to_spicy(profile.get("taste")),
           "avoid": list(profile.get("avoid") or [])}
    if res.get("plan") is None:
        return {
            "available": False, "hint": res.get("hint") or "当前约束下凑不出合格方案",
            "request": req, "text": text, "dishes": [], "trace": res.get("trace", []),
            "alternatives": [], "option_index": 0,
            "checks": [], "checks_passed": 0, "checks_total": 0,
            "targets": {}, "warnings": [], "relaxations": [],
            "kcal": 0, "protein": 0, "veg": 0, "price": 0,
        }
    c = res["constraints"]
    payload = _plan_payload(res["plan"], c, orch)
    payload.update({
        "available": True, "hint": "", "request": req, "text": text,
        "trace": res.get("trace", []), "option_index": 0,
        "alternatives": [[_dish(d) for d in p.dishes] for p in res.get("alternatives", [])],
    })
    return payload


def _underused(meal, budget, floor=0.7):
    """预算是否明显没花到位（默认低于七成）。"""
    return bool(budget) and meal["price"] / budget < floor


def _prefer_full(full, meal, used):
    """全量候选（允许与前面几餐撞菜）是否值得替换。

    三条同时满足才换：
    1. 预算用得更足；
    2. 营养达标数不下降；
    3. 最多只和前面重样 1 个菜——否则会出现"三餐都吃清蒸鲈鱼"这种离谱结果。
    """
    if full["price"] <= meal["price"]:
        return False
    if full["checks_passed"] < meal["checks_passed"]:
        return False
    reused = sum(1 for d in full["dishes"] if d["id"] in used)
    return reused <= 1


def _cheat_makeup(program, cheat_meal, meal_payload):
    """放纵餐补偿：按超出热量配一段有氧，写进训练计划首日，界面无需改动即可展示。"""
    kcal = float(meal_payload.get("kcal") or 0)
    targets = meal_payload.get("targets") or {}
    base = float(targets.get("kcal_lo") or 0)
    extra = max(0.0, kcal - base)
    minutes = 20 if extra < 250 else (30 if extra < 450 else 40)
    block = {"name": "放纵餐补偿有氧", "minutes": minutes,
             "detail": f"{cheat_meal}多摄入约 {extra:.0f} kcal，慢跑/单车/跳绳 {minutes} 分钟抵消"}
    weeks = program.get("weeks") or []
    if weeks:
        days = weeks[0].get("days") or []
        day = next((d for d in days if d.get("type") != "休息"), None)
        if day is not None:
            day["blocks"] = list(day.get("blocks") or []) + [block]
            day["minutes"] = int(day.get("minutes") or 0) + minutes
            day["kcal"] = int(day.get("kcal") or 0) + int(minutes * 7.5)
            day["note"] = (day.get("note") or "") + f" 今天有{cheat_meal}放纵餐，额外加 {minutes} 分钟有氧。"
    return {"meal": cheat_meal, "extra_kcal": round(extra), "minutes": minutes,
            "detail": block["detail"]}


def generate(user_id, profile):
    kb = load_kb()
    meals = {}
    used = set()
    budget = float(profile.get("budget") or 12)
    for meal in MEALS:
        # 先在全天不重复的前提下求解；无解再退回全量候选，避免为了花样牺牲营养目标
        m = build_meal(_kb_for_meal(kb, meal, used), profile, meal)
        if not m["available"]:
            m = build_meal(kb, profile, meal)
        elif _underused(m, budget):
            # 有解但预算没花到七成：多半是"全天不重复"把贵菜提前用掉了。
            # 再按全量候选求一次，谁把预算用得更足就用谁（营养达标数不能变差）。
            full = build_meal(kb, profile, meal)
            if full["available"] and _prefer_full(full, m, used):
                full["warnings"] = list(full.get("warnings") or []) + [
                    f"不重复候选只用掉 {m['price'] / budget:.0%} 预算，"
                    f"已放开「全天不重复」补到 {full['price']:.1f} 元"
                    f"（{full['price'] / budget:.0%}）"
                ]
                m = full
        if m["available"]:
            used.update(d["id"] for d in m["dishes"])
        meals[meal] = m

    program = fitness.build_program(profile, float(profile.get("_weight") or 65))
    cheat_meal = profile.get("_cheat_meal") or ""
    cheat_makeup = {}
    if cheat_meal:
        cheat_makeup = _cheat_makeup(program, cheat_meal, meals.get(cheat_meal) or {})
    today = datetime.date.today().isoformat()
    plan_id = f"P{today.replace('-', '')}{user_id:04d}{uuid.uuid4().hex[:6].upper()}"

    summary = []
    for meal in MEALS:
        m = meals[meal]
        if m["available"]:
            summary.append({
                "meal": meal, "ok": True,
                "dishes": [d["name"] for d in m["dishes"]],
                "kcal": m["kcal"], "protein": m["protein"], "price": m["price"],
                "checks": f"{m['checks_passed']}/{m['checks_total']}",
            })
        else:
            summary.append({"meal": meal, "ok": False, "hint": m["hint"]})

    plan = {
        "cheat": {"meal": cheat_meal, "craving": list(profile.get("_craving") or []),
                  "makeup": cheat_makeup} if cheat_meal else None,
        "id": plan_id, "user_id": user_id, "date": today,
        "canteen": profile.get("canteen", "楠苑"), "goal": profile.get("goal", "均衡"),
        "meals": meals, "fitness": program, "trace": summary,
        "created_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "profile": {k: v for k, v in profile.items() if not k.startswith("_")},
    }
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO plans(id,user_id,date,canteen,goal,meals,fitness,trace,created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (plan_id, user_id, today, plan["canteen"], plan["goal"],
             _dumps(meals), _dumps(program), _dumps(summary), plan["created_at"]),
        )
    return plan


def _dumps(obj):
    import json
    return json.dumps(obj, ensure_ascii=False)


def get_plan(plan_id, user_id=None):
    import json
    row = db.q1("SELECT * FROM plans WHERE id=?", (plan_id,))
    if not row:
        return None
    if user_id is not None and row["user_id"] != user_id:
        return None
    return {
        "id": row["id"], "user_id": row["user_id"], "date": row["date"],
        "canteen": row["canteen"], "goal": row["goal"],
        "meals": json.loads(row["meals"]), "fitness": json.loads(row["fitness"]),
        "trace": json.loads(row["trace"]), "created_at": row["created_at"],
    }


def latest_plan(user_id):
    import json
    row = db.q1("SELECT * FROM plans WHERE user_id=? ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (user_id,))
    if not row:
        return None
    return {
        "id": row["id"], "user_id": row["user_id"], "date": row["date"],
        "canteen": row["canteen"], "goal": row["goal"],
        "meals": json.loads(row["meals"]), "fitness": json.loads(row["fitness"]),
        "trace": json.loads(row["trace"]), "created_at": row["created_at"],
    }


def rotate_meal(plan_id, user_id, meal):
    """在「主方案 + 备选」之间轮换，不改动数据库里的其它餐次。"""
    import json
    row = db.q1("SELECT * FROM plans WHERE id=? AND user_id=?", (plan_id, user_id))
    if not row:
        return None, "方案不存在"
    meals = json.loads(row["meals"])
    m = meals.get(meal)
    if not m or not m.get("available"):
        return None, "这一餐没有可轮换的方案"
    pool = [m["dishes"]] + [alt for alt in m.get("alternatives") or []]
    if len(pool) < 2:
        return None, "这一餐只有一个可行方案（再换会破坏营养目标）"
    idx = (int(m.get("option_index") or 0) + 1) % len(pool)
    c = _constraints_from_request(m["request"])
    plan = Plan(dishes=[_dish_to_obj(d) for d in pool[idx]]).recompute()
    orch = Orchestrator(load_kb())
    payload = _plan_payload(plan, c, orch)
    payload.update({
        "available": True, "hint": "", "request": m["request"], "text": m.get("text", ""),
        "trace": m.get("trace", []), "alternatives": m.get("alternatives", []),
        "option_index": idx, "warnings": list(plan.warnings),
        "relaxations": list(plan.relaxations),
    })
    meals[meal] = payload
    with db.tx() as conn:
        conn.execute("UPDATE plans SET meals=? WHERE id=?", (_dumps(meals), plan_id))
    return payload, ""


def _dish_to_obj(d):
    from engine.core.core import Dish
    return Dish(id=d["id"], name=d["name"], canteen=d["canteen"], window=d["window"],
                price=d["price"], kind=d["kind"], kcal=d["kcal"], protein=d["protein"],
                veg=d["veg"], spicy=d["spicy"], main=d.get("main", ""),
                allergens=d.get("allergens") or [])


def update_items(plan_id, user_id, meal, dish_ids):
    """自定义调整：保留用户选中的菜（用于「这份不要」「加一份」）。"""
    import json
    row = db.q1("SELECT * FROM plans WHERE id=? AND user_id=?", (plan_id, user_id))
    if not row:
        return None, "方案不存在"
    meals = json.loads(row["meals"])
    m = meals.get(meal)
    if not m or not m.get("available"):
        return None, "这一餐没有方案"
    if not dish_ids:
        return None, "至少保留一道菜"
    kb = load_kb()
    picked = [kb.find(i) for i in dish_ids]
    if any(d is None for d in picked):
        return None, "菜品不存在或已售罄"
    c = _constraints_from_request(m["request"])
    plan = Plan(dishes=picked).recompute()
    orch = Orchestrator(kb)
    payload = _plan_payload(plan, c, orch)
    payload.update({
        "available": True, "hint": "", "request": m["request"], "text": m.get("text", ""),
        "trace": m.get("trace", []), "alternatives": m.get("alternatives", []),
        "option_index": m.get("option_index", 0),
    })
    meals[meal] = payload
    with db.tx() as conn:
        conn.execute("UPDATE plans SET meals=? WHERE id=?", (_dumps(meals), plan_id))
    return payload, ""
