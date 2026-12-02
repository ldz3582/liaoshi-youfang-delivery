# -*- coding: utf-8 -*-
"""AI 能力层：把大模型接到业务上，但永远保留规则兜底。

四个落地场景：
    1. 一句话点餐：自然语言 → 结构化约束（失败则用引擎 parser）
    2. 营养师点评：方案 → 人话点评（失败则用规则摘要）
    3. 健身教练问答：结合档案与计划回答（失败则关键词兜底）
    4. 体质报告解读：把数字翻译成人话（失败则模板）

所有返回值都带 source 字段（llm / rule），前端会如实展示，
不把规则结果伪装成大模型输出。
"""

import json
import re

from engine.core.core import ALL_INGREDIENTS
from engine.core.parser import parse_requirement

from . import llm

MEALS = ["早餐", "午餐", "晚餐"]
GOALS = ["减脂", "增肌", "控糖", "均衡"]
CANTEENS = ["楠苑", "雅苑", "湖苑"]
_SPICY = {"不辣": 0, "微辣": 1, "中辣": 2, "不限": 3}

_cache = {}


def _extract_json(text):
    if not text:
        return None
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return None


def _plan_totals(plan):
    kcal = protein = price = 0
    passed = total = 0
    dishes = []
    for meal in MEALS:
        m = (plan.get("meals") or {}).get(meal) or {}
        if not m.get("available"):
            continue
        kcal += m.get("kcal") or 0
        protein += m.get("protein") or 0
        price += m.get("price") or 0
        passed += m.get("checks_passed") or 0
        total += m.get("checks_total") or 0
        dishes.append(f"{meal}：" + "、".join(d["name"] for d in m.get("dishes") or []))
    return {"kcal": round(kcal), "protein": round(protein, 1), "price": round(price, 1),
            "passed": passed, "total": total, "dishes": dishes}


# ---------------------------------------------------------------- 一句话点餐
def parse_request(text, profile):
    fallback = _rule_parse(text, profile)
    if not llm.available():
        return fallback
    messages = [
        {"role": "system", "content": (
            "你是校园点餐助手的意图解析器。把学生的一句话解析为 JSON，只输出 JSON，不要解释。\n"
            "字段：meal（早餐/午餐/晚餐）、goal（减脂/增肌/控糖/均衡）、budget（数字，元）、"
            "canteen（楠苑/雅苑/湖苑，未提则空字符串）、max_spicy（0不辣/1微辣/2中辣/3不限）、"
            "avoid（食材数组，只能从给定清单选）、"
            "cheat（true 表示这一餐是放纵餐/想吃炸鸡汉堡奶茶等）、craving（想吃的关键词数组，可为空）、"
            "reply（一句不超过 30 字的中文确认）。\n"
            "没提到的字段用 null，不要臆造。食材清单：" + "、".join(ALL_INGREDIENTS)
        )},
        {"role": "user", "content": f"学生原话：{text}"},
    ]
    out, err = llm.chat(messages, temperature=0, max_tokens=300)
    data = _extract_json(out) if out else None
    if not data:
        fallback["error"] = err or "模型未返回可用 JSON"
        return fallback
    merged = _merge_parsed(data, profile)
    # 模型漏掉的辣度偏好，用规则解析兜底（确定性规则优先级更低，但不能丢）
    merged["spicy_want"] = bool(merged.get("spicy_want")) or bool(fallback.get("spicy_want"))
    merged["cheat"] = bool(merged.get("cheat")) or bool(fallback.get("cheat"))
    merged["craving"] = list(merged.get("craving") or fallback.get("craving") or [])
    merged["source"] = "llm"
    merged["raw"] = text
    if not merged.get("reply"):
        merged["reply"] = "已按你的描述调整约束"
    return merged


def _rule_parse(text, profile):
    c = parse_requirement(text or "")
    avoid = [a for a in c.avoid if a in ALL_INGREDIENTS]
    return {
        "meal": c.meal if c.meal in MEALS else "午餐",
        "goal": c.goal if c.goal in GOALS else (profile.get("goal") or "均衡"),
        "budget": float(c.budget or profile.get("budget") or 12),
        "canteen": c.canteen if c.canteen in CANTEENS else (profile.get("canteen") or "楠苑"),
        "max_spicy": int(c.max_spicy),
        "spicy_want": bool(c.spicy_want),
        "avoid": avoid,
        "cheat": bool(c.cheat),
        "light": bool(c.light),
        "craving": list(c.craving),
        "reply": (("记住了，你想吃「" + "、".join(c.craving) + "」") if c.craving
                  else ("已按「想吃辣」调整辣度" if c.spicy_want
                        else ("这一餐按放纵餐处理" if c.cheat else
                              ("这一餐按清淡处理" if c.light else
                               ("规则解析完成" if text else "未识别到描述，按档案默认值"))))),
        "source": "rule",
        "raw": text or "",
    }


def _merge_parsed(data, profile):
    def pick(v, default):
        return default if v in (None, "", "null") else v

    meal = pick(data.get("meal"), "午餐")
    goal = pick(data.get("goal"), profile.get("goal") or "均衡")
    canteen = pick(data.get("canteen"), profile.get("canteen") or "楠苑")
    try:
        budget = float(pick(data.get("budget"), profile.get("budget") or 12))
    except (TypeError, ValueError):
        budget = float(profile.get("budget") or 12)
    try:
        spicy = int(pick(data.get("max_spicy"), profile.get("spicy_max", 3)))
    except (TypeError, ValueError):
        spicy = 3
    avoid = data.get("avoid") or []
    if isinstance(avoid, str):
        avoid = [avoid]
    avoid = [a for a in avoid if a in ALL_INGREDIENTS]
    if meal not in MEALS:
        meal = "午餐"
    if goal not in GOALS:
        goal = "均衡"
    if canteen not in CANTEENS:
        canteen = "楠苑"
    craving = data.get("craving") or []
    if isinstance(craving, str):
        craving = [craving]
    return {"meal": meal, "goal": goal, "budget": max(5.0, min(50.0, budget)),
            "canteen": canteen, "max_spicy": max(0, min(3, spicy)), "avoid": avoid,
            "spicy_want": bool(data.get("spicy_want")),
            "cheat": bool(data.get("cheat")), "light": bool(data.get("light")),
            "craving": [str(x)[:20] for x in craving][:5],
            "reply": str(data.get("reply") or "")[:40]}


# ---------------------------------------------------------------- 营养师点评
_ASCII_LETTER = re.compile(r"[A-Za-z]")


def _mostly_english(text):
    """判断一段输出是不是模型的英文思考过程（不是给用户看的正文）。

    推理模型在 max_tokens 被思考过程吃光时，content 为空、只剩 reasoning_content，
    直接把 reasoning 当答案展示，就会出现满屏英文自我讨论。
    """
    if not text:
        return False
    letters = len(_ASCII_LETTER.findall(text))
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    return letters > 40 and letters > cjk * 2


def plan_review(plan, profile, force=False):
    sig = "|".join(f"{m}:" + ",".join(d["id"] for d in ((plan.get("meals") or {}).get(m) or {}).get("dishes") or [])
                   for m in MEALS)
    key = (plan.get("id") or "x") + ":" + sig
    if not force and key in _cache:
        return _cache[key]
    fallback = _rule_review(plan)
    if not llm.available():
        _cache[key] = fallback
        return fallback
    t = _plan_totals(plan)
    payload = {
        "体质档案": {k: profile.get(k) for k in ("goal", "bmi", "kcal_target", "protein_target",
                                                "constitution", "budget", "avoid", "canteen")},
        "三餐": t["dishes"],
        "合计": {"热量": t["kcal"], "蛋白": t["protein"], "花费": t["price"],
                 "自检": f"{t['passed']}/{t['total']}"},
    }
    messages = [
        {"role": "system", "content": (
            "你是聊城大学校园营养师。根据给定数据写 120–180 字中文点评：先肯定最突出的优点，"
            "再指出 1 个最需要调整的点，最后给 1 条今天就能执行的建议。"
            "只能引用给定数值，禁止编造；不做疾病诊断；不要用 Markdown 标题。"
            "直接输出最终点评正文（中文），不要输出思考过程、英文分析或自我讨论。"
        )},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]
    text, err = llm.chat(messages, temperature=0.3, max_tokens=1200)
    if _mostly_english(text):
        # 思考过程占了全部额度：加足 token 再要一次，仍不行就回退规则点评
        text, err = llm.chat(messages, temperature=0, max_tokens=2000)
        if _mostly_english(text):
            text, err = None, "模型只输出了思考过程，未给出中文点评"
    if not text:
        fallback["error"] = err
        _cache[key] = fallback
        return fallback
    out = {"text": text.strip(), "source": "llm", "model": llm.load().get("model")}
    _cache[key] = out
    return out


def _rule_review(plan):
    t = _plan_totals(plan)
    if not t["dishes"]:
        return {"text": "还没有生成可用方案，先完成体质检测后再生成。", "source": "rule"}
    warnings = [w for m in MEALS for w in ((plan.get("meals") or {}).get(m) or {}).get("warnings") or []]
    profile = plan.get("profile") or {}
    kt = float(profile.get("kcal_target") or 0)
    pt = float(profile.get("protein_target") or 0)
    gaps = []
    if kt and t["kcal"] < kt * 0.95:
        gaps.append(f"热量还差约 {round(kt - t['kcal'])} kcal")
    if pt and t["protein"] < pt * 0.95:
        gaps.append(f"蛋白还差约 {round(pt - t['protein'])} g")
    gap_txt = "；".join(gaps) if gaps else "热量与蛋白基本覆盖每日目标"
    tail = ("；提示：" + warnings[0]) if warnings else "；建议按点吃，别跳过早餐。"
    text = (f"今天三餐合计约 {t['kcal']} kcal、蛋白 {t['protein']} g、花费 {t['price']} 元，"
            f"方案自检 {t['passed']}/{t['total']} 项达标。"
            f"优点：每餐都有蔬菜，三餐结构完整。{gap_txt}。"
            f"建议加餐无糖酸奶 200 g + 水煮蛋 1 个（约 180 kcal、13 g 蛋白），"
            f"把差额补在下午，不要靠夜宵{tail}")
    return {"text": text, "source": "rule"}


# ---------------------------------------------------------------- 健身教练
def coach(question, profile, plan=None):
    q = (question or "").strip()
    fallback = _rule_coach(q, profile, plan)
    if not llm.available():
        return fallback
    program = (plan or {}).get("fitness") or {}
    ctx = {
        "档案": {k: profile.get(k) for k in ("goal", "bmi", "fitness_level", "constitution",
                                            "kcal_target", "protein_target")},
        "本周主题": (program.get("weeks") or [{}])[0].get("theme") if program.get("weeks") else "",
        "每周训练次数": program.get("sessions_per_week"),
        "安全问题": program.get("safety", [])[:2],
    }
    messages = [
        {"role": "system", "content": (
            "你是校园健身教练，回答要具体、可执行，150 字以内。结合学生档案与训练计划，"
            "给 1 个动作调整建议和 1 个饮食配合建议。涉及疼痛、伤病、慢性病时明确建议就医，"
            "不要给出医疗诊断，不要承诺效果。"
        )},
        {"role": "user", "content": f"学生问：{q}\n背景：{json.dumps(ctx, ensure_ascii=False)}"},
    ]
    text, err = llm.chat(messages, max_tokens=400)
    if not text:
        fallback["error"] = err
        return fallback
    return {"text": text.strip(), "source": "llm", "model": llm.load().get("model")}


def _rule_coach(q, profile, plan=None):
    level = profile.get("fitness_level", "新手")
    goal = profile.get("goal", "均衡")
    protein = profile.get("protein_target")
    if any(k in q for k in ("膝", "关节", "疼", "伤")):
        text = ("先停掉跑跳类动作，改成快走、椭圆机或单车，训练前热身 5 分钟。"
                "如果上下楼也疼，先去校医院或康复科评估，不要硬练。"
                f"你的目标蛋白是每天 {protein} g，恢复期也别把蛋白降下来。")
    elif any(k in q for k in ("蛋白", "吃", "饮食")):
        text = (f"按你的体重和目标，每天蛋白目标约 {protein} g，分 3–4 餐吃比一顿猛补更有效。"
                "每餐一个掌心大小的肉/鱼/蛋/豆制品，训练后 1 小时内补一份。"
                "主食不用戒，减脂期把一半换成杂粮即可。")
    elif any(k in q for k in ("减脂", "平台", "体重")):
        text = ("体重卡住先别继续加有氧：检查睡眠是否少于 7 小时、蛋白是否吃够、"
                "有没有漏记零食。先把每周 3 次力量稳住，再谈加量。"
                "每周掉 0.3–0.8 kg 是合理区间。")
    elif any(k in q for k in ("增肌", "练大", "力量")):
        text = (f"你现在是{level}水平，先把深蹲、俯卧撑、划船三个动作做标准，"
                "每个动作 3 组、每组留 2 次余力。每周同一肌群练 2 次，"
                f"每天蛋白 {protein} g，睡够 7 小时比多练一组更重要。")
    elif any(k in q for k in ("熬夜", "睡", "累", "困")):
        text = ("睡眠不足会抬高饥饿素、降低训练表现，先保证 7 小时。"
                "熬夜后的第二天把训练强度降到 RPE 6，别做高强度间歇。"
                "下午容易困可以先饭后走 10 分钟，比一杯奶茶管用。")
    else:
        text = (f"你的目标是{goal}，当前按{level}计划执行：每周 "
                f"{(plan or {}).get('fitness', {}).get('sessions_per_week', 3)} 次训练，"
                "先保证动作标准与出勤率，再谈加重量。有具体动作或饮食问题可以直接问我。")
    return {"text": text, "source": "rule"}


# ---------------------------------------------------------------- 报告解读
def profile_reading(profile):
    fallback = _rule_reading(profile)
    if not llm.available():
        return fallback
    messages = [
        {"role": "system", "content": (
            "你是校园健康顾问。用 100–150 字向学生解释这份体质检测结果："
            "先说明整体水平，再解释最需要注意的 1 个指标，最后给 1 条本周可执行建议。"
            "语气平实，不做医学诊断，不制造焦虑。"
        )},
        {"role": "user", "content": json.dumps(
            {k: profile.get(k) for k in ("bmi", "bmi_level", "score", "score_level", "goal",
                                        "constitution", "warnings", "tips", "kcal_target",
                                        "protein_target")}, ensure_ascii=False)},
    ]
    text, err = llm.chat(messages, max_tokens=360)
    if not text:
        fallback["error"] = err
        return fallback
    return {"text": text.strip(), "source": "llm", "model": llm.load().get("model")}


def _rule_reading(profile):
    tips = profile.get("tips") or []
    text = (f"你的体质分 {profile.get('score')}（{profile.get('score_level')}），"
            f"BMI {profile.get('bmi')}（{profile.get('bmi_level')}），属于{profile.get('constitution')}倾向。"
            f"当前目标是{profile.get('goal')}，每天热量目标约 {profile.get('kcal_target')} kcal、"
            f"蛋白 {profile.get('protein_target')} g。"
            + (f"最值得先做的一件事：{tips[0]}" if tips else "保持现有节奏即可。"))
    return {"text": text, "source": "rule"}


def status():
    cfg = llm.public()
    return {"available": cfg["available"], "model": cfg["model"], "base_url": cfg["base_url"],
            "enabled": cfg["enabled"], "api_key_set": cfg["api_key_set"]}
