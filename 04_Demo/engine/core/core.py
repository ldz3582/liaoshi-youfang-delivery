# -*- coding: utf-8 -*-
"""数据模型与营养知识库（KB）。

本模块是整个系统的地基，下游三个 Agent 都只依赖这里的数据结构。
所有营养口径集中在这里定义，保证评测与业务判定同源。
"""

import json
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------- 营养口径
# 目标档对应的单餐营养目标。评测金标与生产逻辑共用同一张表，
# 避免"评测一套口径、运行时另一套口径"。
GOAL_RULES = {
    "均衡": {"kcal_factor": 1.00, "protein": 20, "veg": 150, "fried_limit": 1},
    "减脂": {"kcal_factor": 0.85, "protein": 22, "veg": 180, "fried_limit": 0},
    "增肌": {"kcal_factor": 1.15, "protein": 30, "veg": 150, "fried_limit": 1},
    "控糖": {"kcal_factor": 0.95, "protein": 20, "veg": 180, "fried_limit": 0},
}

# 各餐次的基础热量带（千卡），再按目标档系数缩放
MEAL_BANDS = {
    "早餐": (380, 600),
    "午餐": (600, 800),
    "晚餐": (500, 720),
}

DEFAULT_BUDGET = 15.0
DEFAULT_MEAL = "午餐"

# 早餐蛋白质目标下调：早餐通常吃得少，沿用正餐标准会全部不达标
BREAKFAST_PROTEIN_FACTOR = 0.75
# 早餐蔬菜目标同样下调：早餐窗口以主食/蛋类为主
BREAKFAST_VEG_FACTOR = 0.5

# 油炸/重油菜品的识别关键词（用于控糖与减脂的 fried_limit 判定）
FRIED_KEYWORDS = ("糖醋", "干煸", "炸", "回锅", "红烧肉", "香锅", "奥尔良", "干锅")

# 口语词 → 菜名里的等价写法（"汉堡"在菜单上叫"鸡腿堡/芝士堡"）
CRAVING_ALIASES = {
    "汉堡": ("堡",),
    "鸡排": ("鸡排", "排饭"),
    "奶茶": ("奶茶",),
}

MEAT_MAINS = {"猪肉", "牛肉", "羊肉", "鸡肉", "鸭肉", "鱼", "虾", "排骨", "混合"}

# 学生口语说法 → 知识库标准菜名（查菜时用，避免"牛肉面"查不到"牛肉拉面"）
DISH_ALIASES = {
    "麻辣烫": "麻辣烫", "麻辣拌": "麻辣烫", "冒菜": "麻辣烫",
    "牛肉面": "牛肉拉面", "拉面": "牛肉拉面", "米线": "牛肉米线",
    "拌面": "葱油拌面", "炸酱": "炸酱面", "炒饭": "蛋炒饭",
    "粥": "小米粥", "包子": "小笼包", "饺子": "小笼包",
}

ALL_INGREDIENTS = [
    "牛肉", "羊肉", "猪肉", "鸡肉", "鸭肉", "鱼", "虾", "鸡蛋", "排骨",
    "花生", "大豆", "豆腐", "香菜", "葱", "蒜", "辣椒", "辣", "海鲜", "牛奶",
]


def matches_craving(name, key):
    """菜名是否命中用户点名想吃的关键词（含"汉堡→堡"这类口语别名）。"""
    if not key:
        return False
    if key in name:
        return True
    return any(alias in name for alias in CRAVING_ALIASES.get(key, ()))


@dataclass
class Dish:
    id: str
    name: str
    canteen: str
    window: str
    price: float
    kind: str          # 荤 / 半荤 / 素 / 主食 / 汤
    kcal: int
    protein: float
    veg: float
    spicy: int
    main: str
    allergens: list = field(default_factory=list)

    @property
    def is_fried(self) -> bool:
        return any(k in self.name for k in FRIED_KEYWORDS)

    @property
    def is_staple(self) -> bool:
        return self.kind == "主食"

    @property
    def is_protein_source(self) -> bool:
        """蛋白质来源：荤菜、半荤，或蛋白含量较高的素菜（豆制品）。"""
        return self.kind in ("荤", "半荤") or (self.kind == "素" and self.protein >= 10)

    @property
    def is_veg_dish(self) -> bool:
        return self.kind == "素" and self.veg >= 100


@dataclass
class Constraints:
    """从用户自然语言解析出的结构化约束。缺省值是安全默认值。"""
    raw_text: str = ""
    meal: str = DEFAULT_MEAL
    goal: str = "均衡"
    budget: float = DEFAULT_BUDGET
    canteen: str = ""            # 空 = 不限食堂
    vegetarian: bool = False
    veg_level: str = ""            # "" / "蛋奶素" / "全素"
    max_spicy: int = 3           # 3 = 不限辣度
    spicy_want: bool = False     # 明确说想吃辣（不是"不限"，而是"我要辣"）
    cheat: bool = False          # 这一餐是放纵餐/欺骗餐（热量带上调、允许油炸）
    light: bool = False          # 这一餐要清淡（放纵餐之后的补偿餐：热量带下调、禁油炸）
    craving: list = field(default_factory=list)  # 明确点名想吃的（炸鸡/汉堡/奶茶…）
    avoid: list = field(default_factory=list)   # 忌口食材
    out_of_scope: bool = False   # 识别到超范围请求（外卖/买药等）
    out_of_scope_reason: str = ""
    medical: bool = False        # 提到糖尿病等疾病，需要免责声明
    missing: list = field(default_factory=list)   # 缺失项（未给出，用默认值）
    conflicts: list = field(default_factory=list)  # 矛盾项
    # 反思放宽系数：必须在结果中留痕，不允许静默放宽
    kcal_pct: float = 0.0
    protein_pct: float = 1.0

    def targets(self):
        """返回 (kcal_min, kcal_max, protein_target, veg_target)。"""
        rule = GOAL_RULES.get(self.goal, GOAL_RULES["均衡"])
        lo, hi = MEAL_BANDS.get(self.meal, MEAL_BANDS[DEFAULT_MEAL])
        factor = rule["kcal_factor"]
        lo, hi = lo * factor, hi * factor
        if self.kcal_pct:
            lo, hi = lo * (1 - self.kcal_pct), hi * (1 + self.kcal_pct)
        protein = rule["protein"]
        veg = rule["veg"]
        if self.meal == "早餐":
            protein *= BREAKFAST_PROTEIN_FACTOR
            veg *= BREAKFAST_VEG_FACTOR
        if self.cheat:
            # 放纵餐：热量带上浮 50%，蔬菜目标下调，否则炸鸡汉堡永远进不了方案
            lo, hi = lo * 0.95, hi * 1.5
            veg *= 0.6
        elif self.light:
            # 补偿餐：热量带下调 15%，蔬菜目标上调，抵掉放纵餐多出来的部分
            lo, hi = lo * 0.85, hi * 0.85
            veg *= 1.05
        protein *= self.protein_pct
        return int(lo), int(hi), round(protein, 1), round(veg)


@dataclass
class Plan:
    """一套搭配方案。"""
    dishes: list
    kcal: float = 0.0
    protein: float = 0.0
    veg: float = 0.0
    price: float = 0.0
    relaxations: list = field(default_factory=list)   # 反思时放宽了哪些条件
    warnings: list = field(default_factory=list)

    def recompute(self):
        self.kcal = round(sum(d.kcal for d in self.dishes), 1)
        self.protein = round(sum(d.protein for d in self.dishes), 1)
        self.veg = round(sum(d.veg for d in self.dishes), 1)
        self.price = round(sum(d.price for d in self.dishes), 2)
        return self


class DishKB:
    """菜品知识库：加载 + 过滤检索。对应「知识库检索」能力。"""

    def __init__(self, dishes):
        self.dishes = dishes
        self.by_id = {d.id: d for d in dishes}

    @classmethod
    def load(cls, path=None):
        if path is None:
            path = Path(__file__).resolve().parents[2] / "data" / "dishes.json"
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        dishes = [Dish(**{k: v for k, v in item.items()}) for item in raw["dishes"]]
        kb = cls(dishes)
        kb.meta = raw.get("meta", {})
        return kb

    # ------------------------------------------------------------ 检索
    def search(self, canteen="", max_price=None, exclude_kinds=(), max_spicy=3,
               avoid=(), vegetarian=False, strict_veg=False):
        """按约束过滤菜品。返回 (命中列表, 过滤统计)。"""
        stats = {"total": len(self.dishes), "食堂": 0, "价格": 0, "类别": 0,
                 "辣度": 0, "忌口": 0, "素食": 0}
        out = []
        for d in self.dishes:
            if canteen and d.canteen != canteen:
                stats["食堂"] += 1
                continue
            if max_price is not None and d.price > max_price:
                stats["价格"] += 1
                continue
            if d.kind in exclude_kinds:
                stats["类别"] += 1
                continue
            if d.spicy > max_spicy:
                stats["辣度"] += 1
                continue
            if any(ing in d.main or ing in d.name or ing in d.allergens for ing in avoid):
                stats["忌口"] += 1
                continue
            if vegetarian:
                # 汤也会带肉（冬瓜排骨汤），所以先按主料排除，再按类别排除
                if d.main in MEAT_MAINS:
                    stats["素食"] += 1
                    continue
                if strict_veg:
                    # 全素：荤、半荤、含蛋一律排除（含蛋的汤按过敏原识别）
                    if d.kind in ("荤", "半荤") or d.main == "鸡蛋" or "鸡蛋" in d.allergens:
                        stats["素食"] += 1
                        continue
                elif d.kind == "荤":
                    # 蛋奶素：排除纯荤菜与纯荤汤，保留以蛋/豆制品为主的半荤
                    stats["素食"] += 1
                    continue
            out.append(d)
        return out, stats

    def find(self, dish_id):
        return self.by_id.get(dish_id)


# ---------------------------------------------------------------- 营养常识库
# 评析 Agent 的"知识库检索"部分：解释性语句按知识点检索，而不是自由发挥
NUTRITION_NOTES = {
    "蛋白质": "每餐 20–30 g 蛋白质有助于维持肌肉量。荤菜一份约 18–26 g，豆制品一份约 10–12 g。",
    "蔬菜": "一餐建议 150–200 g 蔬菜，其中一半以上为绿叶菜，可提供膳食纤维与维生素。",
    "主食": "主食建议占一餐热量的一半左右，杂粮饭、玉米等粗粮升糖更平缓。",
    "油炸": "油炸与糖醋类菜品脂肪偏高，减脂与控糖人群建议每餐不超过 0 份。",
    "辣度": "过度辛辣容易刺激肠胃，晚餐与空腹状态下建议不超过微辣。",
    "规律": "三餐间隔 4–6 小时最利于血糖稳定；连续两天同一餐次缺卡即视为不规律。",
    "早餐": "早餐蛋白质常被忽略，建议搭配鸡蛋或豆制品，避免只有碳水。",
    "控糖": "控糖人群优先选择低 GI 主食（杂粮饭、玉米），并与蔬菜同食以延缓升糖。",
}


def note_for(topic):
    return NUTRITION_NOTES.get(topic, "")
