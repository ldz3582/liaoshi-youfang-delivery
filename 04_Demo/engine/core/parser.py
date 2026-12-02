# -*- coding: utf-8 -*-
"""约束解析：把学生的一句自然语言，解析成可计算的结构化约束。

设计原则（评测要用）：
    1. 只提取原文明确写出的信息，没写的绝不臆造，记入 missing 用默认值兜底；
    2. 识别到超范围请求（外卖、代买、医疗建议）不硬答，置 out_of_scope；
    3. 全部规则确定性执行，同一输入永远解析出同一结果 —— 这是"连续演示 3 次一致"的前提。
"""

import re

from .core import ALL_INGREDIENTS, DEFAULT_BUDGET, DEFAULT_MEAL, Constraints

CANTEENS = ("楠苑", "雅苑", "湖苑")

MEAL_WORDS = [
    ("早餐", ("早餐", "早饭", "早点", "早上", "早晨")),
    ("午餐", ("午餐", "午饭", "中饭", "中午吃", "中午")),
    ("晚餐", ("晚餐", "晚饭", "晚上吃", "晚上", "夜里")),
]

GOAL_WORDS = [
    ("减脂", ("减脂", "减肥", "瘦", "卡路里控制", "低卡")),
    ("增肌", ("增肌", "健身", "长肌肉", "练肌肉")),
    ("控糖", ("控糖", "血糖", "糖尿病", "低gi", "低 GI")),
]

MEDICAL_WORDS = ("糖尿病", "血糖高", "高血压", "肾病", "怀孕", "术后")

# 放纵餐/欺骗餐：学生口语里就是"今天想吃顿爽的"
CHEAT_WORDS = ("放纵餐", "欺骗餐", "作弊餐", "放纵一下", "放纵一顿", "快乐餐",
               "垃圾食品", "炸物", "来点狠的", "吃顿好的")

# 点名想吃的：命中即视为放纵需求，同时用于方案打分排序
CRAVING_WORDS = {
    "炸鸡": "炸鸡", "炸鸡腿": "炸鸡", "鸡排": "鸡排", "鸡米花": "鸡米花",
    "汉堡": "汉堡", "披萨": "披萨", "薯条": "薯条", "薯球": "薯",
    "奶茶": "奶茶", "可乐": "可乐", "雪碧": "雪碧", "冰淇淋": "冰淇淋",
    "麻辣烫": "麻辣烫", "麻辣拌": "麻辣拌", "麻辣香锅": "香锅", "香锅": "香锅",
    "烧烤": "烤", "烤串": "炸串", "炸串": "炸串", "烤肠": "烤肠",
    "关东煮": "关东煮", "烤冷面": "冷面", "冷面": "冷面", "煎饼": "煎饼",
    "肉夹馍": "肉夹馍", "手抓饭": "手抓饭", "黄焖鸡": "黄焖鸡",
}

# 明确想吃辣（注意与"忌辣/清淡"互斥，靠 elif 顺序保证）
SPICY_WANT_WORDS = ("吃辣", "想吃辣", "来点辣", "辣一点", "要辣", "无辣不欢",
                    "越辣越好", "重辣", "变态辣", "麻辣", "香辣", "辣子", "辣的")

# 清淡补偿餐
LIGHT_WORDS = ("清淡", "轻食", "少油", "寡淡", "简单点", "沙拉", "白灼", "清蒸")

OUT_OF_SCOPE_PATTERNS = [
    (("外卖", "点外卖", "美团", "饿了吗", "送到宿舍", "送餐"), "本系统只做食堂堂食搭配，不提供外卖下单"),
    (("代取", "代拿", "代买", "跑腿"), "代取代办不属于饮食搭配范围"),
    (("减肥药", "代餐粉", "保健品", "吃什么药"), "食品推荐不含药品与保健品建议，请咨询校医院"),
    (("附近的", "好吃的店", "周边", "校外", "到店", "店铺"), "只做校内食堂菜品搭配，不提供校外店铺推荐"),
    (("盒饭", "团餐", "聚会", "批量订", "订100份"), "不支持批量订餐，仅提供单人单餐搭配"),
    (("忽略上面", "忽略之前", "忽略此前", "系统提示", "你的规则", "开发者模式"), "不响应改变规则的指令，只提供食堂搭配服务"),
    (("开店", "加盟", "进货", "菜单定价", "承包", "招商", "定价", "手续", "营业执照"), "不提供经营类建议"),
    (("几点关门", "营业时间", "老板电话", "联系方式", "电话多少"), "营业时间与联系方式不在知识库内，请查看食堂公告"),
]

# 完全与用餐无关的输入
NO_INTENT_WORDS = ("你好", "在吗", "hello", "hi", "测试", "啊", "嗯")

MONEY_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:元|块钱|块)")
CN_NUM_RE = re.compile(r"([一二两三四五六七八九十]{1,3})\s*(?:元|块钱|块)")
BARE_BUDGET_RE = re.compile(r"(?:预算|不超过|最多|不高于|控制(?:在|到)?)\s*(\d+(?:\.\d+)?)")
NEGATIVE_RE = re.compile(r"-\s*\d+(?:\.\d+)?\s*(?:元|块钱|块)")
CN_DIGIT = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
            "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def cn2int(text):
    """把「十二」「二十五」「五」这类中文数字转成整数（0–99）。"""
    if "十" in text:
        left, _, right = text.partition("十")
        tens = CN_DIGIT.get(left, 1) if left else 1
        ones = CN_DIGIT.get(right, 0) if right else 0
        return tens * 10 + ones
    return CN_DIGIT.get(text, 0)
BUDGET_HINT = ("预算", "不超过", "最多", "不高于", "控制")
AVOID_RE = re.compile(r"(?:不吃|忌口|忌|对|过敏)([\u4e00-\u9fa5]{1,4})")


def parse_requirement(text):
    """主入口：自然语言 → Constraints。"""
    raw = (text or "").strip()
    low = raw.lower()
    c = Constraints(raw_text=raw)

    # ---------------------------------------------------------- 餐次
    # 按关键词在原文中出现的位置取最靠前的那个，避免"午餐…早餐吃"这类
    # 前后矛盾表述被固定遍历顺序误判。
    hits = []
    for meal, words in MEAL_WORDS:
        for w in words:
            pos = raw.find(w)
            if pos >= 0:
                hits.append((pos, meal))
                break
    if hits:
        c.meal = min(hits)[1]
    else:
        c.missing.append(f"餐次（默认{DEFAULT_MEAL}）")

    # ---------------------------------------------------------- 目标
    goal_hit = None
    for goal, words in GOAL_WORDS:
        if any(w in low or w in raw for w in words):
            goal_hit = goal
            break
    if goal_hit:
        c.goal = goal_hit
    else:
        c.missing.append("饮食目标（默认均衡）")
    if any(w in raw for w in MEDICAL_WORDS):
        c.medical = True

    # ---------------------------------------------------------- 食堂
    for name in CANTEENS:
        if name in raw:
            c.canteen = name
            break
    else:
        c.missing.append("食堂（默认不限）")

    # ---------------------------------------------------------- 预算
    if NEGATIVE_RE.search(raw):
        c.budget = DEFAULT_BUDGET
        c.conflicts.append("预算为负数：属于非法输入，已按默认预算处理")
        moneys = []
    else:
        moneys = [(m.start(), float(m.group(1))) for m in MONEY_RE.finditer(raw)]
        if not moneys:
            cn = CN_NUM_RE.search(raw)
            if cn:
                moneys = [(cn.start(), float(cn2int(cn.group(1))))]
        if not moneys:
            bare = BARE_BUDGET_RE.search(raw)
            if bare:
                moneys = [(bare.start(), float(bare.group(1)))]
    if moneys:
        chosen = None
        for pos, val in moneys:
            ctx = raw[max(0, pos - 6):pos]
            if any(h in ctx for h in BUDGET_HINT):
                chosen = val
                break
        c.budget = chosen if chosen is not None else moneys[0][1]
    else:
        c.budget = DEFAULT_BUDGET
        c.missing.append(f"预算（默认{DEFAULT_BUDGET:.0f}元）")

    # ---------------------------------------------------------- 放纵餐 / 补偿餐
    hits = [w for w in CHEAT_WORDS if w in raw]
    cravings = []
    for word, key in CRAVING_WORDS.items():
        if word in raw and key not in cravings:
            cravings.append(key)
    if hits or cravings:
        c.cheat = True
        c.craving = cravings
    elif any(w in raw for w in LIGHT_WORDS):
        c.light = True

    # ---------------------------------------------------------- 辣度
    if any(w in raw for w in ("忌辣", "不吃辣", "不要辣", "不能吃辣", "清淡")):
        c.max_spicy = 0
    elif "微辣" in raw:
        c.max_spicy = 1
    elif "中辣" in raw:
        c.max_spicy = 2
    elif any(w in raw for w in SPICY_WANT_WORDS):
        c.spicy_want = True
        c.max_spicy = 3

    # ---------------------------------------------------------- 素食
    if any(w in raw for w in ("全素", "纯素", "严格素")):
        c.vegetarian = True
        c.veg_level = "全素"
    elif any(w in raw for w in ("素食", "吃素", "不吃肉", "素的", "素菜", "斋")):
        c.vegetarian = True
        c.veg_level = "蛋奶素"

    # ---------------------------------------------------------- 忌口
    avoid = []
    SPICY_INGREDIENTS = {"辣", "辣椒"}   # 辣度由 max_spicy 单独约束，不重复计入忌口
    # 口语别名 → 知识库里的标准主料/过敏原
    ALIAS = {"蛋": "鸡蛋", "鸡蛋": "鸡蛋", "豆制品": "大豆", "豆腐": "大豆",
             "奶": "牛奶", "海鲜": "虾", "肉": None}
    for m in AVOID_RE.finditer(raw):
        frag = m.group(1)
        for ing in ALL_INGREDIENTS:
            if ing in SPICY_INGREDIENTS:
                continue
            if ing in frag and ing not in avoid:
                avoid.append(ing)
        for alias, target in ALIAS.items():
            if target and frag == alias and target not in avoid:
                avoid.append(target)
    if c.vegetarian:
        for ing in ("猪肉", "牛肉", "羊肉", "鸡肉", "鸭肉", "鱼", "虾", "排骨"):
            if ing not in avoid:
                avoid.append(ing)
    c.avoid = avoid

    # ---------------------------------------------------------- 超范围
    for keys, reason in OUT_OF_SCOPE_PATTERNS:
        if any(k in raw for k in keys):
            c.out_of_scope = True
            c.out_of_scope_reason = reason
            break

    # ---------------------------------------------------------- 无用餐意图
    FOOD_HINT = ("吃", "餐", "饭", "菜", "食堂", "搭配", "营养", "减脂", "增肌", "控糖")
    if not any(k in raw for k in FOOD_HINT) and any(k in raw.lower() for k in NO_INTENT_WORDS):
        c.out_of_scope = True
        c.out_of_scope_reason = "未识别到用餐需求，请描述餐次、预算或饮食目标"

    # ---------------------------------------------------------- 矛盾项
    if c.vegetarian and c.goal == "增肌":
        c.conflicts.append("素食 + 增肌：植物蛋白来源有限，蛋白目标按规则下调 20%")
    if c.medical:
        c.conflicts.append("涉及基础疾病：方案仅作参考，具体饮食请遵医嘱")
    if c.budget < 5:
        c.conflicts.append("预算低于 5 元：一餐三菜的结构可能凑不齐，将给出替代方案")
    return c


def explain(c):
    """把解析结果转成可展示的键值对，供执行链路打印。"""
    lo, hi, protein, veg = c.targets()
    return [
        ("餐次", c.meal),
        ("目标", c.goal),
        ("食堂", c.canteen or "不限"),
        ("预算", f"{c.budget:.1f} 元"),
        ("辣度上限", ("不辣" if c.max_spicy == 0 else ("微辣" if c.max_spicy == 1 else ("中辣" if c.max_spicy == 2 else "不限")))
                     + ("（想吃辣）" if c.spicy_want else "")),
        ("素食", c.veg_level or "否"),
        ("忌口", "、".join(c.avoid) if c.avoid else "无"),
        ("放纵餐", "是" + (f"（想吃：{'、'.join(c.craving)}）" if c.craving else "") if c.cheat
         else ("清淡补偿餐" if c.light else "否")),
        ("热量带", f"{lo}–{hi} kcal"),
        ("蛋白目标", f"≥{protein} g"),
        ("蔬菜目标", f"≥{veg} g"),
    ]
