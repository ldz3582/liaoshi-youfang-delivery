# -*- coding: utf-8 -*-
"""健身计划：动作库 + 四周周期生成 + 打卡报告。

完整版包含：
- 按目标（减脂/增肌/控糖/均衡）与水平（新手/进阶）生成 4 周周期；
- 每周渐进超负荷（组数/次数/时长），第 4 周减载；
- 每个动作有要领、常见错误、替代动作；
- BMI ≥ 28 自动把高冲击动作替换为低冲击动作；
- 打卡记录 → 完成率、训练量、连续天数与周建议。
"""

import copy
import datetime
import json

from . import config

LIB = json.loads(config.EXERCISES_JSON.read_text(encoding="utf-8"))
EXERCISES = {e["id"]: e for e in LIB["exercises"]}

# 训练日模板：周一~周日；每个 block 为 (动作 id, 基础组数/组数, 基础次数或分钟)
TEMPLATES = {
    "减脂": [
        ("周一", "全身力量", "力量", 40, [("squat", 3, 12), ("pushup", 3, 10), ("band_row", 3, 12), ("plank", 3, 30)]),
        ("周二", "有氧耐力", "有氧", 35, [("jog", 1, 25)]),
        ("周三", "主动恢复", "灵活", 20, [("cat_cow", 2, 10), ("hip_flexor", 2, 30), ("stretch", 1, 10)]),
        ("周四", "下肢 + 核心", "力量", 40, [("lunge", 3, 12), ("glute_bridge", 3, 15), ("wall_sit", 3, 30), ("deadbug", 3, 10)]),
        ("周五", "有氧间歇", "有氧", 35, [("bike", 1, 30)]),
        ("周六", "球类 / 长有氧", "运动", 50, [("badminton", 1, 45)]),
        ("周日", "完全休息", "休息", 0, []),
    ],
    "增肌": [
        ("周一", "胸 + 三头", "力量", 50, [("db_bench", 4, 10), ("incline_pushup", 3, 12), ("db_fly", 3, 12), ("plank", 3, 40)]),
        ("周二", "背 + 二头", "力量", 50, [("lat_pulldown", 4, 10), ("db_row", 3, 12), ("band_row", 3, 15), ("y_raise", 3, 12)]),
        ("周三", "休息", "休息", 0, []),
        ("周四", "腿 + 臀", "力量", 55, [("squat", 4, 10), ("db_deadlift", 4, 8), ("bulgarian", 3, 10), ("calf_raise", 3, 15)]),
        ("周五", "肩 + 核心", "力量", 45, [("db_press", 4, 10), ("lateral_raise", 3, 15), ("face_pull", 3, 15), ("side_plank", 3, 30)]),
        ("周六", "轻有氧", "有氧", 25, [("walk", 1, 20)]),
        ("周日", "完全休息", "休息", 0, []),
    ],
    "控糖": [
        ("周一", "餐后快走 + 抗阻", "力量", 35, [("walk", 1, 15), ("wall_sit", 3, 30), ("glute_bridge", 3, 15), ("band_row", 3, 12)]),
        ("周二", "餐后快走", "有氧", 25, [("walk", 1, 20)]),
        ("周三", "餐后快走 + 核心", "力量", 30, [("walk", 1, 15), ("deadbug", 3, 10), ("plank", 3, 30)]),
        ("周四", "餐后快走", "有氧", 25, [("walk", 1, 20)]),
        ("周五", "餐后快走 + 抗阻", "力量", 35, [("walk", 1, 15), ("squat", 3, 12), ("pushup", 3, 10), ("calf_raise", 3, 15)]),
        ("周六", "周末有氧", "有氧", 40, [("bike", 1, 35)]),
        ("周日", "休息 / 拉伸", "灵活", 15, [("stretch", 1, 10)]),
    ],
    "均衡": [
        ("周一", "有氧", "有氧", 30, [("walk", 1, 30)]),
        ("周二", "全身力量", "力量", 35, [("squat", 3, 12), ("pushup", 3, 10), ("band_row", 3, 12), ("plank", 3, 30)]),
        ("周三", "休息 / 拉伸", "灵活", 15, [("stretch", 1, 10)]),
        ("周四", "有氧", "有氧", 35, [("bike", 1, 30)]),
        ("周五", "全身力量", "力量", 35, [("lunge", 3, 10), ("glute_bridge", 3, 15), ("db_press", 3, 10), ("deadbug", 3, 10)]),
        ("周六", "户外活动", "运动", 60, [("badminton", 1, 45)]),
        ("周日", "完全休息", "休息", 0, []),
    ],
}

WEEK_THEME = {1: "适应期 · 建立动作模式", 2: "加量期 · 次数 +2", 3: "强化期 · 组数 +1",
              4: "减载期 · 容量降 20%，测试动作质量"}

# BMI ≥ 28 时高冲击动作的替代（保护膝踝）
LOW_IMPACT_MAP = {"jog": "walk", "rope": "elliptical", "jumping_jack": "stairs",
                  "burpee": "jumping_jack", "badminton": "walk", "basketball": "badminton"}

SESSIONS_PER_WEEK = 5


def _week_params(week, level):
    """返回 (组数增量, 次数增量, 时长系数, RPE)。"""
    base_sets = 0 if level == "新手" else 1
    if week == 1:
        return base_sets, 0, 1.0, 6 if level == "新手" else 7
    if week == 2:
        return base_sets, 2, 1.1, 6 if level == "新手" else 7
    if week == 3:
        return base_sets + 1, 2, 1.2, 7 if level == "新手" else 8
    return max(0, base_sets - 1), 0, 0.8, 5 if level == "新手" else 6


def _fmt_amount(ex, sets, amount, week, week_mult):
    unit = ex.get("unit", "reps")
    if unit == "min":
        minutes = max(5, round(amount * week_mult / 5) * 5)
        return f"{minutes} 分钟", minutes
    if unit == "sec":
        return f"{max(15, round(amount * week_mult / 5) * 5)} 秒", 0
    reps = max(5, amount + {1: 0, 2: 2, 3: 2, 4: -2}[week])
    return f"{reps} 次", 0


def _block(ex_id, sets, amount, week, level, bmi):
    ex = EXERCISES[ex_id]
    set_inc, _, mult, rpe = _week_params(week, level)
    total_sets = max(1, sets + set_inc)
    if ex["part"] in ("有氧", "灵活", "运动"):
        total_sets = 1
    target = ex_id
    swapped = None
    if bmi >= 28 and ex.get("impact") == "high" and ex_id in LOW_IMPACT_MAP:
        target = LOW_IMPACT_MAP[ex_id]
        swapped = EXERCISES[target]["name"]
        ex = EXERCISES[target]
        total_sets = 1 if ex["part"] in ("有氧", "灵活", "运动") else total_sets
    amount_txt, minutes = _fmt_amount(ex, total_sets, amount, week, mult)
    return {
        "id": ex["id"], "name": ex["name"], "part": ex["part"], "equip": ex["equip"],
        "sets": total_sets, "amount": amount_txt, "rest": 60 if ex["part"] not in ("有氧", "灵活") else 0,
        "rpe": rpe, "mode": ex["mode"], "minutes": minutes,
        "cues": ex["cues"], "mistakes": ex["mistakes"], "alt": ex["alt"],
        "swapped_from": swapped,
    }


def _kcal(minutes, met, weight):
    return round(met * weight * (minutes / 60))


def build_program(profile, weight=65.0):
    """生成 4 周训练计划。profile 为体质评估结果。"""
    goal = profile.get("goal", "均衡")
    level = profile.get("fitness_level", "新手")
    bmi = float(profile.get("bmi") or 22)
    tpl = TEMPLATES.get(goal, TEMPLATES["均衡"])

    weeks = []
    for week in range(1, 5):
        days = []
        for idx, (label, title, typ, minutes, blocks) in enumerate(tpl, start=1):
            if typ == "休息":
                days.append({"day": idx, "label": label, "title": title, "type": typ,
                             "minutes": 0, "intensity": "—", "blocks": [],
                             "warmup": [], "cooldown": [], "kcal": 0, "note": "睡够 7 小时，比多练一天更重要"})
                continue
            week_mult = _week_params(week, level)[2]
            items = [_block(eid, sets, amount, week, level, bmi) for eid, sets, amount in blocks]
            train_min = sum(i["minutes"] for i in items) if any(i["minutes"] for i in items) else round(minutes * week_mult)
            warm = [{"name": "动态热身", "minutes": 5, "detail": "关节环绕 + 原地小步跑，微微出汗"}]
            cool = [{"name": "静态拉伸", "minutes": 5, "detail": "练到的部位各拉伸 20–30 秒"}]
            met = 6.0 if typ == "力量" else (5.5 if typ == "有氧" else 4.5)
            days.append({
                "day": idx, "label": label, "title": title, "type": typ,
                "minutes": train_min + 10,
                "intensity": f"RPE {_week_params(week, level)[3]}",
                "blocks": items, "warmup": warm, "cooldown": cool,
                "kcal": _kcal(train_min + 10, met, weight),
                "note": "动作质量优先于重量；任一动作出现疼痛立即停止。",
            })
        weeks.append({"week": week, "theme": WEEK_THEME[week], "days": days})

    guidance = {
        "减脂": ["力量训练日不要空腹，练后 1 小时内补充蛋白", "有氧日保持能说短句的强度，别一上来就冲刺",
                 "每周体重下降 0.3–0.8 kg 是合理区间，掉太快先加主食"],
        "增肌": ["每个动作最后 2 次要有吃力感，但动作不变形", "每天蛋白按体重 1.6–1.8 g/kg 分配，别集中在一餐",
                 "同一肌群两次训练间隔至少 48 小时"],
        "控糖": ["餐后 10–20 分钟快走比空腹猛练更有效", "抗阻训练能提高胰岛素敏感性，别只做有氧",
                 "不要空腹做高强度有氧，随身带一颗糖以防低血糖"],
        "均衡": ["能坚持比练得狠重要，先保证每周 3 次", "有氧与力量交替安排，避免连续两天练同一部位",
                 "睡眠不足时主动降一档强度"],
    }[goal]

    safety = ["训练前用 5 分钟让心率慢慢上来，不要直接上大重量",
              "出现胸闷、头晕、关节刺痛立即停止并就医",
              "BMI ≥ 28 或膝踝旧伤者，优先选择快走、椭圆机、单车等低冲击项目"]
    if bmi >= 28:
        safety.append(f"你的 BMI 为 {bmi}，已自动把跑步/跳绳/球类等高冲击动作替换为低冲击版本")
    if profile.get("constitution") == "偏虚寒":
        safety.append("偏虚寒体质：训练前充分热身，避免清晨空腹户外跑")

    return {
        "goal": goal, "level": level, "weeks": weeks,
        "sessions_per_week": sum(1 for d in weeks[0]["days"] if d["type"] != "休息"),
        "guidance": guidance, "safety": safety,
        "disclaimer": "计划为通用教学方案，不替代医生或康复师处方；有伤病请先评估。",
    }


def total_sessions(program):
    return sum(1 for w in program["weeks"] for d in w["days"] if d["type"] != "休息")


def report(program, checkins):
    """checkins: [{"week","day","rpe","note","done_at"}]"""
    total = total_sessions(program)
    done = len({(c["week"], c["day"]) for c in checkins})
    pct = round(done / total * 100) if total else 0
    minutes = 0
    kcal = 0
    rpes = []
    for w in program["weeks"]:
        for d in w["days"]:
            if any(c["week"] == w["week"] and c["day"] == d["day"] for c in checkins):
                minutes += d["minutes"]
                kcal += d["kcal"]
    rpes = [c["rpe"] for c in checkins if c.get("rpe")]
    avg_rpe = round(sum(rpes) / len(rpes), 1) if rpes else None

    # 连续打卡天数（按 done_at 的日期）
    dates = sorted({str(c["done_at"])[:10] for c in checkins})
    streak = 0
    if dates:
        cursor = datetime.date.today()
        dset = {datetime.date.fromisoformat(d) for d in dates}
        while cursor.isoformat() in {d.isoformat() for d in dset}:
            streak += 1
            cursor -= datetime.timedelta(days=1)
        # 今天没打卡也允许从昨天开始算
        if streak == 0:
            cursor = datetime.date.today() - datetime.timedelta(days=1)
            while cursor.isoformat() in {d.isoformat() for d in dset}:
                streak += 1
                cursor -= datetime.timedelta(days=1)

    advice = []
    if done == 0:
        advice.append("还没有打卡记录：先从本周第一个训练日开始，完成一节就算启动")
    elif pct < 40:
        advice.append(f"完成率 {pct}%，先把目标降到每周 2 次，连续两周再往上加")
    elif pct < 75:
        advice.append(f"完成率 {pct}%，已经形成节奏，试着把漏掉的那一天固定到课表空档")
    else:
        advice.append(f"完成率 {pct}%，执行得很好；下周可以只加 1 组，不要一次加太多")
    if avg_rpe and avg_rpe >= 8.5:
        advice.append("主观强度偏高（RPE ≥ 8.5），下周减载 20%，睡眠和蛋白先补上")
    if avg_rpe and avg_rpe <= 5:
        advice.append("主观强度偏低（RPE ≤ 5），每个动作最后 2 次应该明显吃力")
    if minutes >= 150:
        advice.append(f"累计训练 {minutes} 分钟，达到每周 150 分钟的活动量推荐")
    else:
        advice.append(f"累计训练 {minutes} 分钟，距离每周 150 分钟还差 {max(0, 150 - minutes)} 分钟")

    return {"total": total, "done": done, "pct": pct, "minutes": minutes,
            "kcal": kcal, "avg_rpe": avg_rpe, "streak": streak, "advice": advice}


# ---------------------------------------------------------------- 今日训练联动
CARDIO_PARTS = ("有氧", "灵活", "运动")


def locate_today(program, start_date=None, today=None):
    """按今天日期在 4 周计划里定位 (week, day)。day 用 ISO 星期（1=周一）。"""
    today = today or datetime.date.today()
    if isinstance(start_date, str):
        try:
            start_date = datetime.date.fromisoformat(start_date[:10])
        except ValueError:
            start_date = today
    start_date = start_date or today
    week = min(4, max(1, (today - start_date).days // 7 + 1))
    return week, today.isoweekday()


def session_of(program, week, day):
    for w in (program or {}).get("weeks") or []:
        if w.get("week") != week:
            continue
        for d in w.get("days") or []:
            if d.get("day") == day:
                return d
    return None


def eating_advice(delta_kcal):
    """按"今天吃了多少 vs 目标"给出训练调整建议。返回 (mode, 说明)。"""
    delta = round(delta_kcal or 0)
    if delta >= 150:
        return "up", f"今天比目标多吃 {delta} kcal，训练加量：主项 +1 组，再加 15 分钟有氧"
    if delta <= -200:
        return "down", f"今天比目标少吃 {-delta} kcal，训练减量：主项 -1 组，去掉有氧，别练空"
    return "same", f"今天摄入与目标差 {delta:+d} kcal，按原计划训练即可"


def mode_reason(mode, delta_kcal):
    """当前模式给用户看的说明（手动加减量要写明是在干什么）。"""
    delta = round(delta_kcal or 0)
    if mode == "up":
        return f"手动加量：主项 +1 组、追加 15 分钟有氧（今天比目标 {delta:+d} kcal）"
    if mode == "down":
        return f"手动减量：主项 -1 组、去掉有氧，保状态（今天比目标 {delta:+d} kcal）"
    return eating_advice(delta)[1]


def adjust_session(session, mode, weight=65.0):
    """按 mode 调整今日训练：auto 已由调用方折算成 up/down/same。"""
    if not session or session.get("type") == "休息":
        return session
    out = copy.deepcopy(session)
    blocks = out.get("blocks") or []
    if mode == "up":
        for b in blocks:
            if b.get("part") not in CARDIO_PARTS:
                b["sets"] = min(6, int(b.get("sets") or 1) + 1)
        if not any(b.get("part") == "有氧" for b in blocks):
            blocks.append({"name": "加量有氧（快走/单车）", "part": "有氧", "sets": 1,
                           "amount": "15 分钟", "minutes": 15, "rest": 0,
                           "cues": "能说短句的强度，别冲心率", "alt": "跳绳 / 椭圆机"})
        out["note"] = (out.get("note") or "") + " 今天按饮食加量：主项 +1 组、加 15 分钟有氧。"
    elif mode == "down":
        for b in blocks:
            if b.get("part") not in CARDIO_PARTS:
                b["sets"] = max(1, int(b.get("sets") or 1) - 1)
        kept = [b for b in blocks if b.get("part") not in ("有氧",)]
        if len(kept) != len(blocks):
            out["blocks"] = kept
            blocks = kept
        out["note"] = (out.get("note") or "") + " 今天按饮食减量：主项 -1 组、去掉有氧，状态优先。"
    out["blocks"] = blocks
    # 力量动作的 minutes 可能是 0（按次数计时），所以按原时长做相对增减，别重算
    base_min = int(session.get("minutes") or 0)
    if mode == "up":
        out["minutes"] = base_min + 15
    elif mode == "down":
        out["minutes"] = max(10, base_min - 10)
    else:
        out["minutes"] = base_min
    met = 6.0 if out.get("type") == "力量" else (5.5 if out.get("type") == "有氧" else 4.5)
    out["kcal"] = _kcal(out["minutes"], met, weight)
    out["adjust"] = mode
    return out
