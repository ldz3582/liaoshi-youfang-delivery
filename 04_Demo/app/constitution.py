# -*- coding: utf-8 -*-
"""体质检测：问卷定义 + 规则评估。

设计原则（与评测口径一致）：
1. 全部规则确定性计算，同一份答案永远得到同一个结果；
2. 只做生活方式与身体成分评估，不做医学诊断，结论页必须带免责声明；
3. 评估结果直接驱动方案生成（热量、蛋白、辣度、忌口、预算、食堂）。
"""

import datetime

from . import config

QUESTIONS = [
    {"id": "sex", "q": "你的性别", "type": "single", "options": ["男", "女"],
     "hint": "用于计算基础代谢"},
    {"id": "height", "q": "身高（cm）", "type": "number", "min": 140, "max": 210,
     "hint": "例如 175", "unit": "cm"},
    {"id": "weight", "q": "体重（kg）", "type": "number", "min": 35, "max": 150,
     "hint": "例如 68", "unit": "kg"},
    {"id": "age", "q": "年龄", "type": "number", "min": 15, "max": 45,
     "hint": "例如 20", "unit": "岁"},
    {"id": "activity", "q": "日常活动量（不含专门运动）", "type": "single",
     "options": ["几乎不动（久坐）", "轻度（偶尔走动）", "中等（经常走动）", "高强度（体力活）"]},
    {"id": "exercise", "q": "每周专门运动次数", "type": "single",
     "options": ["0 次", "1–2 次", "3–4 次", "5 次以上"]},
    {"id": "regular", "q": "三餐规律吗", "type": "single",
     "options": ["很规律", "一般", "经常不规律", "经常不吃早餐"]},
    {"id": "sleep", "q": "睡眠情况", "type": "single",
     "options": ["规律且睡够 7 小时", "一般，偶尔熬夜", "经常熬夜（0 点后）", "入睡困难/易醒"]},
    {"id": "temperature", "q": "你平时更接近哪种体感", "type": "single",
     "options": ["怕冷，手脚容易凉", "怕热，容易出汗", "口干、容易上火", "都还好"]},
    {"id": "energy", "q": "白天精神状态", "type": "single",
     "options": ["精力充沛", "下午容易困", "经常乏力", "一般"]},
    {"id": "goal", "q": "你最主要的目标", "type": "single",
     "options": ["减脂（降体重降体脂）", "增肌（长肌肉）", "控糖（血糖偏高/易困）", "保持现状"]},
    {"id": "taste", "q": "口味偏好", "type": "single",
     "options": ["清淡", "正常", "重口", "无辣不欢"]},
    {"id": "avoid", "q": "忌口（可多选，没有就不选）", "type": "multi",
     "options": ["牛肉", "羊肉", "猪肉", "鱼", "虾", "鸡蛋", "大豆", "花生", "香菜", "牛奶"]},
    {"id": "budget", "q": "每餐预算（元）", "type": "number", "min": 5, "max": 50,
     "hint": "例如 12", "unit": "元"},
    {"id": "canteen", "q": "最常去的食堂", "type": "single", "options": ["楠苑", "雅苑", "湖苑"]},
    {"id": "dorm", "q": "你的宿舍楼（外卖送到楼下）", "type": "single",
     "options": config.DORM_BUILDINGS,
     "hint": "学苑1–5号楼 / 紫藤1–6号楼，下单时再填房间号"},
    {"id": "phone_tail", "q": "手机号后四位（取餐核对用）", "type": "text",
     "hint": "例如 8899"},
]

ACTIVITY_FACTOR = {"几乎不动（久坐）": 1.2, "轻度（偶尔走动）": 1.375,
                   "中等（经常走动）": 1.55, "高强度（体力活）": 1.725}
EXERCISE_BONUS = {"0 次": 0.0, "1–2 次": 0.03, "3–4 次": 0.06, "5 次以上": 0.09}
EXERCISE_SCORE = {"0 次": 3, "1–2 次": 10, "3–4 次": 18, "5 次以上": 25}
REGULAR_SCORE = {"很规律": 20, "一般": 12, "经常不规律": 5, "经常不吃早餐": 3}
SLEEP_SCORE = {"规律且睡够 7 小时": 20, "一般，偶尔熬夜": 12, "经常熬夜（0 点后）": 4, "入睡困难/易醒": 5}
ACTIVITY_SCORE = {"几乎不动（久坐）": 5, "轻度（偶尔走动）": 10, "中等（经常走动）": 15, "高强度（体力活）": 20}
GOAL_MAP = {"减脂（降体重降体脂）": "减脂", "增肌（长肌肉）": "增肌",
            "控糖（血糖偏高/易困）": "控糖", "保持现状": "均衡"}
PROTEIN_PER_KG = {"减脂": 1.6, "增肌": 1.8, "控糖": 1.2, "均衡": 1.2}

CANTEEN_ORDER = ["楠苑", "雅苑", "湖苑"]


def bmi_level(bmi):
    if bmi < 18.5:
        return "偏瘦"
    if bmi < 24:
        return "正常"
    if bmi < 28:
        return "偏重"
    return "肥胖"


def taste_to_spicy(taste):
    return {"清淡": 0, "正常": 2, "重口": 3, "无辣不欢": 3}.get(taste, 2)


def _constitution(answers, bmi):
    """生活方式倾向，不是中医诊断；仅用于给方案加一点个性化解释。"""
    temp = answers.get("temperature", "都还好")
    energy = answers.get("energy", "一般")
    sleep = answers.get("sleep", "一般，偶尔熬夜")
    if temp == "怕冷，手脚容易凉" or (energy == "经常乏力" and sleep in ("经常熬夜（0 点后）", "入睡困难/易醒")):
        return ("偏虚寒", "容易手脚凉、精神不足，方案会提高蛋白与铁含量，训练以中低强度有氧为主。",
                ["早餐保证一份蛋白（鸡蛋/豆浆），别只吃碳水", "训练前充分热身，避免空腹做高强度间歇", "晚上泡脚 10 分钟，尽量在 23:30 前入睡"])
    if temp in ("怕热，容易出汗", "口干、容易上火"):
        return ("偏湿热", "容易口干、出汗多，方案会多配绿叶菜与清淡汤品，减少油炸和重辣。",
                ["每天饮水 1500–2000 ml，少喝含糖饮料", "晚餐清淡，蔬菜占一半以上", "训练避开正午高温时段，注意补电解质"])
    if energy == "下午容易困" and bmi >= 24:
        return ("偏痰湿", "体重偏高且容易困倦，方案会控制主食总量、增加蔬菜与餐后活动。",
                ["主食换一半杂粮，先吃菜再吃饭", "每餐后快走 10–15 分钟", "每周至少 3 次 30 分钟以上有氧"])
    return ("平和", "各项指标较均衡，保持现有节奏即可，方案以稳定和可持续为主。",
            ["保持每周 3 次运动", "三餐定时，蔬菜每天不少于 300 g", "每 3 个月复测一次体质"])


def assess(answers):
    sex = answers.get("sex", "男")
    h = float(answers.get("height") or 170)
    w = float(answers.get("weight") or 65)
    age = float(answers.get("age") or 20)
    act = answers.get("activity", "轻度（偶尔走动）")
    ex = answers.get("exercise", "1–2 次")
    goal = GOAL_MAP.get(answers.get("goal", "保持现状"), "均衡")
    bmi = round(w / ((h / 100) ** 2), 1)

    bmr = 10 * w + 6.25 * h - 5 * age + (5 if sex == "男" else -161)
    tdee = bmr * ACTIVITY_FACTOR.get(act, 1.375) * (1 + EXERCISE_BONUS.get(ex, 0))

    delta = {"减脂": -400, "增肌": +300, "控糖": -200, "均衡": 0}[goal]
    kcal = max(1200, round((tdee + delta) / 10) * 10)
    protein = round(w * PROTEIN_PER_KG[goal])

    warnings, tips = [], []
    if bmi < 18.5:
        warnings.append(f"BMI {bmi} 偏低，不建议继续减脂，目标已自动调整为均衡")
        goal = "均衡"
        kcal = max(1200, round(tdee / 10) * 10)
        protein = round(w * 1.2)
        tips.append("先把体重升到正常区间：每天加一次加餐（牛奶 + 坚果或酸奶 + 面包）")
    elif bmi >= 28:
        warnings.append(f"BMI {bmi} 偏高，减脂同时建议咨询校医院或营养门诊")
        tips.append("减脂速度控制在每周 0.5 kg 左右，不要极端节食")
    if answers.get("regular") in ("经常不规律", "经常不吃早餐"):
        warnings.append("三餐不规律是体重反复的主要原因，先把用餐时间固定下来比算热量更重要")
        tips.append("把早餐固定下来：哪怕只是一个鸡蛋 + 一袋牛奶，也比不吃强")
    if answers.get("sleep") in ("经常熬夜（0 点后）", "入睡困难/易醒"):
        tips.append("睡眠不足会抬高饥饿素，减脂期尤其容易暴食；先保证 7 小时")

    # 体质分：身体成分 + 运动 + 三餐 + 睡眠 + 日常活动，满分 100
    bmi_score = 25 if 18.5 <= bmi < 24 else (15 if bmi < 28 else 6)
    raw_score = (bmi_score + EXERCISE_SCORE.get(ex, 10) + REGULAR_SCORE.get(answers.get("regular"), 12)
                 + SLEEP_SCORE.get(answers.get("sleep"), 12) + ACTIVITY_SCORE.get(act, 10))
    score = max(0, min(100, raw_score))
    level = "优秀" if score >= 85 else ("良好" if score >= 70 else ("及格" if score >= 55 else "待改善"))

    tag, tag_desc, tag_tips = _constitution(answers, bmi)
    tips.extend(tag_tips)

    meals = {"早餐": round(kcal * 0.3 / 10) * 10,
             "午餐": round(kcal * 0.4 / 10) * 10,
             "晚餐": round(kcal * 0.3 / 10) * 10}
    fitness_level = "新手" if ex in ("0 次", "1–2 次") or age >= 35 else "进阶"

    return {
        "goal": goal,
        "bmi": bmi,
        "bmi_level": bmi_level(bmi),
        "bmr": round(bmr),
        "tdee": round(tdee),
        "kcal_target": kcal,
        "protein_target": protein,
        "meals": meals,
        "score": score,
        "score_level": level,
        "constitution": tag,
        "constitution_desc": tag_desc,
        "fitness_level": fitness_level,
        "warnings": warnings,
        "tips": tips[:5],
        "spicy_max": taste_to_spicy(answers.get("taste")),
        "budget": float(answers.get("budget") or 12),
        "canteen": answers.get("canteen", "楠苑"),
        "avoid": list(answers.get("avoid") or []),
        "assessed_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "disclaimer": "本检测基于身高体重与生活方式问卷，仅用于饮食与运动建议，不构成医学诊断。",
    }


def validate(answers):
    """返回 (ok, message)。前端也会校验，这里是服务端兜底。"""
    if not isinstance(answers, dict):
        return False, "答案格式不正确"
    for q in QUESTIONS:
        if q["type"] == "multi":
            continue
        v = answers.get(q["id"])
        if v in (None, ""):
            return False, f"请回答：{q['q']}"
    try:
        h, w = float(answers["height"]), float(answers["weight"])
        age = float(answers["age"])
        budget = float(answers["budget"])
    except (TypeError, ValueError):
        return False, "身高、体重、年龄、预算必须是数字"
    if not (140 <= h <= 210):
        return False, "身高需在 140–210 cm 之间"
    if not (35 <= w <= 150):
        return False, "体重需在 35–150 kg 之间"
    if not (15 <= age <= 45):
        return False, "年龄需在 15–45 岁之间"
    if not (5 <= budget <= 50):
        return False, "每餐预算需在 5–50 元之间"
    for q in QUESTIONS:
        if q["type"] == "single" and answers.get(q["id"]) not in q["options"]:
            return False, f"「{q['q']}」的选项不合法"
    avoid = answers.get("avoid") or []
    if not isinstance(avoid, list):
        return False, "忌口必须是列表"
    return True, ""
